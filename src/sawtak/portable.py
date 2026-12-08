# SPDX-License-Identifier: AGPL-3.0-or-later
"""`sawtak setup`, `start`, `stop`, `status` and the systemd service for the portable folder."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from . import config as config_mod
from . import modelscan
from . import translate as translate_mod
from .asrbench import _walk, runs_on_this_machine
from .errors import SawtakError

SYSTEM_LIB_DIRS = ("/lib/", "/usr/lib/", "/lib64/", "/usr/lib64/")
LAUNCHER = """\
#!/bin/sh
# Sawtak launcher: runs the copy of the app in this folder with this folder's config.
ROOT="$(cd "$(dirname "$0")" && pwd)"
export SAWTAK_CONFIG="$ROOT/sawtak.toml"
export PYTHONPATH="$ROOT/app${PYTHONPATH:+:$PYTHONPATH}"
exec "${SAWTAK_PYTHON:-python3}" -m sawtak "$@"
"""


# ---- engines ---------------------------------------------------------------------------------
def _env_for(binary: Path) -> dict[str, str]:
    here = str(Path(binary).resolve().parent)
    return {**os.environ, "LD_LIBRARY_PATH": here + ":" + os.environ.get("LD_LIBRARY_PATH", "")}


def probe(binary: Path, flag: str) -> str:
    """ "" if the program starts on this machine, else its own first error line."""
    try:
        out = subprocess.run(  # noqa: S603
            [str(binary), flag], capture_output=True, text=True, timeout=30,
            env=_env_for(binary), cwd=Path(binary).resolve().parent, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if out.returncode == 0:
        return ""
    lines = (out.stderr or out.stdout).strip().splitlines()
    return lines[0] if lines else f"exit code {out.returncode}"


def find_working(
    names: list[str],
    roots: list[Path],
    flag: str,
    explicit: str = "",
    exclude: Path | None = None,
    rank: Callable[[Path], int] | None = None,
) -> tuple[Path | None, list[str]]:
    """The first program called one of `names` that really starts here, and why others did not."""
    candidates: list[Path] = [Path(explicit)] if explicit else []
    for name in names:
        if on_path := shutil.which(name):
            candidates.append(Path(on_path))
    found = [
        folder / name
        for folder, files in _walk(roots, 6)
        for name in names
        if name in files and os.access(folder / name, os.X_OK)
    ]
    candidates += sorted(found)  # same order on every machine, whatever the disk returns first
    failures, seen, working = [], set(), []
    for path in candidates:
        if path in seen or not path.is_file() or not runs_on_this_machine(path):
            continue
        if exclude and exclude in path.resolve().parents:
            continue  # never use an earlier copy inside the app folder as the source
        seen.add(path)
        why = probe(path, flag)
        if why:
            failures.append(f"{path}: {why}")
        elif rank is None:
            return path, failures
        else:
            working.append(path)
    if working:
        return max(working, key=rank), failures  # the newest build wins; ties keep the order
    return None, failures


def _libraries(binary: Path, with_vulkan: bool) -> list[Path]:
    """Every library the program needs that is not part of the system: next to it, or from ldd."""
    wanted: dict[str, Path] = {}
    for folder in (binary.parent, binary.parent.parent / "lib", binary.parent.parent / "lib64"):
        if folder.is_dir():
            for f in folder.iterdir():
                if re.match(r"lib.*\.so(\..*)?$", f.name):
                    wanted[f.name] = f
    try:
        out = subprocess.run(["ldd", str(binary)], capture_output=True, text=True,  # noqa: S603, S607
                             timeout=30, check=False, env=_env_for(binary)).stdout  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    for m in re.finditer(r"^\s*(\S+) => (/\S+)", out, re.M):
        if not m.group(2).startswith(SYSTEM_LIB_DIRS):
            wanted.setdefault(m.group(1), Path(m.group(2)))
    # every library the program is linked against is copied (a build links Vulkan directly and
    # will not start without it); `--device none` keeps the GPU unused at run time anyway
    return list(wanted.values())


def install_engine(binary: Path, target: Path, with_vulkan: bool = False) -> Path:
    """Copy the program and its libraries into `target`; returns the copied program."""
    target.mkdir(parents=True, exist_ok=True)
    if binary.parent.resolve() == target.resolve():
        return binary  # already in place
    for lib in _libraries(binary, with_vulkan):
        dest = target / lib.name
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        if lib.is_symlink() and not os.path.isabs(os.readlink(lib)):
            dest.symlink_to(os.readlink(lib))  # keep libfoo.so -> libfoo.so.1 as links
        else:
            shutil.copy2(lib, dest)
    dest = target / binary.name
    shutil.copy2(binary, dest)
    return dest


# ---- models: your own copy inside the folder ------------------------------------------------
def adopt_model(source: Path, models_dir: Path, say: Callable[[str], None] = print) -> Path:
    """Put one model (a file, or a folder like a voice model) into models/<kind>/.

    On the same disk a hard link is used: instant, and no second copy of 6 GB. Across disks it
    is a real copy. The original is never changed or removed.
    """
    source = Path(source).expanduser().resolve()
    if not source.exists():
        raise SawtakError(f"{source}: no such file. Check the name with: ls {source.parent}")
    if source.is_dir():
        kind = "tts"
    else:
        info = modelscan.classify(source)
        if info is None:
            raise SawtakError(f"{source.name}: not a model Sawtak can use (Whisper .bin or GGUF)")
        kind = {"speech": "speech", "vad": "vad", "llm": "llm"}.get(info.role, "other")
    target = models_dir / kind / source.name
    if target.exists():
        say(f"Model {kind}/{source.name}: already there")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, copy_function=_link_or_copy)
    else:
        _link_or_copy(str(source), str(target))
    say(f"Model {kind}/{source.name}: added ({_size(target)})")
    return target


def _link_or_copy(src: str, dst: str) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _size(path: Path) -> str:
    n = sum(
        f.stat().st_size for f in ([path] if path.is_file() else path.rglob("*")) if f.is_file()
    )
    return f"{n / 2**30:.1f} GiB" if n >= 2**30 else f"{n / 2**20:.0f} MiB"


# ---- setup -----------------------------------------------------------------------------------
def setup(
    root: Path,
    search: list[Path],
    models: list[Path] | None = None,
    data: Path | None = None,
    whisper: str = "",
    llama: str = "",
    with_vulkan: bool = False,
    import_data: Path | None = None,
    force: bool = False,
    model_files: list[Path] | None = None,
    say: Callable[[str], None] = print,
) -> config_mod.Config:
    root = Path(root).expanduser().resolve()
    for sub in ("engines", "run", "app"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    data = Path(data).expanduser().resolve() if data else root / "data"
    data.mkdir(parents=True, exist_ok=True)
    say(f"Folder: {root}")

    # 1. the program itself
    app = root / "app" / "sawtak"
    shutil.copytree(Path(__file__).parent, app, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))  # fmt: skip
    launcher = root / "sawtak"
    launcher.write_text(LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)
    say("App: copied into app/, launcher: ./sawtak")

    # 2. the engines (copies that are tested to start on THIS machine)
    paths = {}
    for key, names, flag, given in (
        ("whisper", ["whisper-cli", "whisper-cpp"], "--help", whisper),
        ("llama", ["llama-server"], "--version", llama),
    ):
        found, failures = find_working(
            names,
            search,
            flag,
            given,
            exclude=root,
            rank=translate_mod.build_of if key == "llama" else None,
        )
        for f in failures:
            say(f"  skipped (does not start here): {f}")
        if not found:
            say(f"Engine {key}: NOT FOUND. Use --search DIR or --{key} PATH, then run setup again.")
            continue
        copy = install_engine(found, root / "engines" / key, with_vulkan)
        why = probe(copy, flag)
        if why:
            say(f"Engine {key}: copy at {copy} does not start ({why}); using the original instead")
            paths[key] = str(found)
        else:
            paths[key] = os.path.relpath(copy, root)
            say(f"Engine {key}: {found}  ->  {paths[key]}  (tested: starts)")

    # 3. the models: your own copies inside models/ (hard-linked when possible), plus any
    #    folders you point at (those stay where they are)
    (root / "models").mkdir(exist_ok=True)
    for model in model_files or []:
        try:
            adopt_model(model, root / "models", say)
        except SawtakError as exc:  # one wrong path must not stop the whole setup
            say(f"WARNING: {exc}")
    if models:
        extra = [Path(m).expanduser().resolve() for m in models]
    elif model_files:
        extra = []
    else:
        found_models = modelscan.scan(search) if search else []
        extra = sorted({Path(m.path).parent for m in found_models})
        extra = [d for d in extra if not str(d).startswith(str(root))]
    model_dirs = ["models", *[str(d) for d in extra]]
    say(f"Models: models/ inside the folder, plus {len(extra)} other folder(s)")

    # 4. your personal data
    if import_data and any(Path(import_data).expanduser().glob("*")) and not any(data.glob("*")):
        shutil.copytree(Path(import_data).expanduser(), data, dirs_exist_ok=True)
        say(f"Data: copied your existing jobs and settings from {import_data}")

    # 5. the config file
    cfg_path = root / config_mod.NAME
    if cfg_path.exists() and not force:
        say(f"Config: kept your existing {config_mod.NAME} (use --force to rewrite it)")
    else:
        rel_data = os.path.relpath(data, root) if str(data).startswith(str(root)) else str(data)
        cfg_path.write_text(
            config_mod.render(rel_data, model_dirs,
                              paths.get("whisper", ""), paths.get("llama", "")),
            encoding="utf-8",
        )  # fmt: skip
        say(f"Config: written to {cfg_path}")
    return config_mod.load(cfg_path)


# ---- start / stop / status -------------------------------------------------------------------
def _runfile(cfg: config_mod.Config) -> Path:
    return cfg.run / "sawtak.json"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
    except (OSError, ProcessLookupError):
        return False
    return b"sawtak" in cmd or not Path("/proc").is_dir()


def running(cfg: config_mod.Config) -> dict | None:
    try:
        info = json.loads(_runfile(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return info if _alive(int(info.get("pid", 0))) else None


def lan_address() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent
            return s.getsockname()[0]
    except OSError:
        return "localhost"


def start(cfg: config_mod.Config, say: Callable[[str], None] = print) -> dict:
    from .server import free_port

    if info := running(cfg):
        say(f"Already running: http://{lan_address()}:{info['port']}  (pid {info['pid']})")
        return info
    cfg.run.mkdir(parents=True, exist_ok=True)
    cfg.data.mkdir(parents=True, exist_ok=True)
    port = free_port(cfg.host, cfg.port)
    log = (cfg.data / "sawtak.log").open("ab")
    env = {**os.environ, "SAWTAK_CONFIG": str(cfg.path)}
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "sawtak", "serve", "--host", cfg.host, "--port", str(port)],
        stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        start_new_session=True, cwd=cfg.root, env=env,
    )  # fmt: skip
    deadline = time.time() + 20
    while time.time() < deadline:
        if proc.poll() is not None:
            tail = (cfg.data / "sawtak.log").read_text(errors="replace").strip().splitlines()[-6:]
            raise SawtakError("Sawtak stopped at start:\n" + "\n".join(tail))
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=2):  # noqa: S310
                break
        except OSError:
            time.sleep(0.3)
    else:
        raise SawtakError(f"Sawtak did not answer on port {port} (see {cfg.data / 'sawtak.log'})")
    info = {"pid": proc.pid, "port": port, "host": cfg.host, "started": time.time()}
    _runfile(cfg).write_text(json.dumps(info), encoding="utf-8")
    say(f"Started: http://{lan_address()}:{port}  (pid {proc.pid})")
    return info


def stop(cfg: config_mod.Config, say: Callable[[str], None] = print) -> bool:
    info = running(cfg)
    if not info:
        _runfile(cfg).unlink(missing_ok=True)
        say("Not running.")
        return False
    pid = int(info["pid"])
    os.kill(pid, signal.SIGTERM)
    for _ in range(100):
        if not _alive(pid):
            break
        time.sleep(0.1)
    else:
        os.kill(pid, signal.SIGKILL)
    _runfile(cfg).unlink(missing_ok=True)
    say("Stopped.")
    return True


def status(cfg: config_mod.Config, say: Callable[[str], None] = print) -> None:
    info = running(cfg)
    if info:
        up = int(time.time() - info.get("started", time.time()))
        url = f"http://{lan_address()}:{info['port']}"
        say(f"Running: {url}  (pid {info['pid']}, up {up // 60} min)")
    else:
        say("Not running.  Start it with: ./sawtak start")
    say(f"Config:  {cfg.path}")
    say(f"Data:    {cfg.data}")
    for name, path in (("whisper", cfg.whisper), ("llama", cfg.llama)):
        mark = "ok" if path and path.is_file() else "MISSING"
        say(f"Engine {name}: {path or '(not set)'}  [{mark}]")
    for m in cfg.models:
        say(f"Models:  {m}  [{'ok' if m.is_dir() else 'MISSING'}]")


# ---- start at boot (systemd, per user: no root needed) ---------------------------------------
def unit_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "systemd" / "user" / "sawtak.service"


def unit_text(cfg: config_mod.Config) -> str:
    python = shutil.which("python3") or sys.executable
    return f"""\
[Unit]
Description=Sawtak (Arabic subtitles, English subtitles, English dub)
After=network-online.target

[Service]
Type=simple
WorkingDirectory={cfg.root}
Environment=SAWTAK_CONFIG={cfg.path}
Environment=PYTHONPATH={cfg.root / "app"}
ExecStart={python} -m sawtak serve
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""


def service_install(
    cfg: config_mod.Config, enable: bool, say: Callable[[str], None] = print
) -> Path:
    path = unit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(unit_text(cfg), encoding="utf-8")
    say(f"Service file written: {path}")
    steps = [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", "sawtak.service"],
        ["loginctl", "enable-linger", os.environ.get("USER", "")],
    ]
    if enable:
        for cmd in steps:
            r = subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603
            say(("ok:    " if r.returncode == 0 else "FAILED: ") + " ".join(cmd)
                + ("" if r.returncode == 0 else f"  ({r.stderr.strip()})"))  # fmt: skip
    else:
        say("To start it now and at every boot, run:")
        for cmd in steps:
            say("  " + " ".join(cmd))
    return path


def service_uninstall(say: Callable[[str], None] = print) -> None:
    subprocess.run(["systemctl", "--user", "disable", "--now", "sawtak.service"],  # noqa: S603, S607
                   capture_output=True, check=False)  # fmt: skip
    unit_path().unlink(missing_ok=True)
    say("Service removed.")
