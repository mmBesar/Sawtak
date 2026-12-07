# SPDX-License-Identifier: AGPL-3.0-or-later
"""The portable setup: ONE config file (sawtak.toml) says where everything lives.

    Sawtak-portable/
        sawtak            launcher (run this)
        sawtak.toml       the config: paths to your models and your personal data
        app/              the program itself
        engines/          copies of whisper-cli and llama-server that work on this machine
        data/             your personal data (jobs, settings, dictionary, voice samples)
        run/              which process is running and on which port

Move the folder, change a path in sawtak.toml, reinstall the system: nothing else to fix.
Relative paths in the file are relative to the file itself.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .errors import SawtakError

NAME = "sawtak.toml"

TEMPLATE = """\
# Sawtak configuration. Edit freely; relative paths are relative to this file.

[paths]
# Folders that hold your models (Whisper .bin, GGUF language models, voice models).
# Sawtak only READS them; it never copies or downloads into them.
models = [{models}]
# Your personal data: jobs, subtitles, settings, your dictionary, voice samples.
# Keep it outside any git repository.
data = "{data}"

[engines]
# The programs Sawtak runs. Leave empty to look inside the engines/ folder.
whisper = "{whisper}"
llama = "{llama}"

[server]
host = "0.0.0.0"   # 127.0.0.1 = only this computer; 0.0.0.0 = your whole network
port = 8080        # if it is busy, the next free port is used
"""


@dataclass
class Config:
    path: Path
    root: Path
    data: Path
    models: list[Path] = field(default_factory=list)
    whisper: Path | None = None
    llama: Path | None = None
    host: str = "0.0.0.0"
    port: int = 8080

    @property
    def engines(self) -> Path:
        return self.root / "engines"

    @property
    def run(self) -> Path:
        return self.root / "run"


def find(explicit: str | None = None) -> Path | None:
    """--config, $SAWTAK_CONFIG, ./sawtak.toml, or the file next to the app/ folder we run from."""
    for candidate in (explicit, os.environ.get("SAWTAK_CONFIG")):
        if candidate:
            path = Path(candidate).expanduser()
            if not path.is_file():
                raise SawtakError(f"config file not found: {path}")
            return path
    here = Path(__file__).resolve()
    for path in (Path.cwd() / NAME, here.parents[2] / NAME):  # .../root/app/sawtak/config.py
        if path.is_file():
            return path
    return None


def load(path: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SawtakError(f"cannot read {path}: {exc}") from exc
    base = path.resolve().parent

    def where(value: str) -> Path:
        p = Path(value).expanduser()
        return p if p.is_absolute() else (base / p)

    paths, engines, server = raw.get("paths", {}), raw.get("engines", {}), raw.get("server", {})
    return Config(
        path=path.resolve(),
        root=base,
        data=where(paths.get("data", "data")),
        models=[where(m) for m in paths.get("models", [])],
        whisper=where(engines["whisper"]) if engines.get("whisper") else None,
        llama=where(engines["llama"]) if engines.get("llama") else None,
        host=str(server.get("host", "0.0.0.0")),
        port=int(server.get("port", 8080)),
    )


def render(data: str, models: list[str], whisper: str = "", llama: str = "") -> str:
    listed = ", ".join(f'"{m}"' for m in models)
    return TEMPLATE.format(models=listed, data=data, whisper=whisper, llama=llama)


def apply(cfg: Config) -> None:
    """Hand the config to the rest of Sawtak through the environment (options still win)."""
    os.environ.setdefault("SAWTAK_HOME", str(cfg.data))
    search = [str(p) for p in cfg.models] + ([str(cfg.engines)] if cfg.engines.is_dir() else [])
    old = os.environ.get("SAWTAK_SEARCH", "")
    os.environ["SAWTAK_SEARCH"] = os.pathsep.join([*search, *([old] if old else [])])
    if cfg.whisper:
        os.environ.setdefault("SAWTAK_WHISPER_CLI", str(cfg.whisper))
    if cfg.llama:
        os.environ.setdefault("SAWTAK_LLAMA_SERVER", str(cfg.llama))
