# SPDX-License-Identifier: AGPL-3.0-or-later
"""`sawtak doctor`: look at the machine and say what it can (and cannot) do.

Everything here is read-only and offline. `--json` prints the same facts as data,
so you can save the report from the Orange Pi and send it to be compared.
"""

from __future__ import annotations

import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from . import netguard

GIB = 1024**3

# ARM core ids (as shown in /proc/cpuinfo) -> core names. Only the common ones.
ARM_PARTS = {
    "0xd05": "Cortex-A55",
    "0xd0b": "Cortex-A76",
    "0xd46": "Cortex-A510",
    "0xd47": "Cortex-A710",
    "0xd49": "Neoverse-N2",
    "0xd4d": "Cortex-A715",
    "0xd80": "Cortex-A520",
    "0xd81": "Cortex-A720",
    "0xd82": "Cortex-X4",
}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _run(cmd: list[str], timeout: int = 15) -> str:
    """Run a command and return its output, or '' if it is missing or fails."""
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return out.stdout + out.stderr
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_cpu(cpuinfo: str, cores: int | None) -> dict:
    """Model name (x86) or core types (ARM) from /proc/cpuinfo text."""
    names: Counter[str] = Counter()
    parts: Counter[str] = Counter()
    for line in cpuinfo.splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "model name" and value:
            names[value] += 1
        elif key == "cpu part" and value:
            parts[ARM_PARTS.get(value.lower(), f"ARM part {value}")] += 1
    return {
        "cores": cores,
        "model": names.most_common(1)[0][0] if names else None,
        "arm_cores": dict(parts),
    }


def parse_meminfo(meminfo: str) -> dict:
    """RAM figures in bytes from /proc/meminfo text."""
    values: dict[str, int] = {}
    for line in meminfo.splitlines():
        key, _, rest = line.partition(":")
        fields = rest.split()
        if fields and fields[0].isdigit():
            values[key] = int(fields[0]) * 1024  # the file is in kB
    return {
        "total": values.get("MemTotal", 0),
        "available": values.get("MemAvailable", 0),
        "swap_total": values.get("SwapTotal", 0),
    }


def parse_swaps(swaps: str) -> list[str]:
    """Names of active swap devices (zram shows up here too)."""
    return [line.split()[0] for line in swaps.splitlines()[1:] if line.strip()]


def _disk(path: Path) -> dict:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    return {"path": str(path), "free": usage.free, "total": usage.total}


def _ffmpeg() -> dict:
    exe = shutil.which("ffmpeg")
    if not exe:
        return {"found": False}
    first = (_run([exe, "-hide_banner", "-version"]).splitlines() or [""])[0]
    encoders: set[str] = set()
    for line in _run([exe, "-hide_banner", "-encoders"]).splitlines():
        tokens = line.split()
        if len(tokens) >= 2 and len(tokens[0]) == 6 and line.startswith(" "):
            encoders.add(tokens[1])
    return {
        "found": True,
        "version": first,
        "has_aac": "aac" in encoders,
        "has_x264": "libx264" in encoders,
        "has_mp3": "libmp3lame" in encoders,
    }


def _accelerators() -> dict:
    """What could run models faster than the CPU. We only look; we do not use them yet."""
    info: dict = {"vulkan": None, "opencl": None, "nvidia": None, "render_nodes": []}
    if shutil.which("vulkaninfo"):
        text = _run(["vulkaninfo", "--summary"])
        info["vulkan"] = sorted(
            {
                ln.split("=", 1)[1].strip()
                for ln in text.splitlines()
                if ln.strip().startswith("deviceName") and "=" in ln
            }
        )
    if shutil.which("clinfo"):
        info["opencl"] = [ln.strip() for ln in _run(["clinfo", "-l"]).splitlines() if ln.strip()]
    if shutil.which("nvidia-smi"):
        info["nvidia"] = [ln for ln in _run(["nvidia-smi", "-L"]).splitlines() if ln.strip()]
    dri = Path("/dev/dri")
    if dri.is_dir():
        info["render_nodes"] = sorted(p.name for p in dri.glob("renderD*"))
    return info


def _py_package(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def collect(models_root: Path, work_dir: Path, proc: Path = Path("/proc")) -> dict:
    """Gather all the facts into one dict."""
    os_release = _read(Path("/etc/os-release"))
    pretty = next(
        (
            ln.split("=", 1)[1].strip('"')
            for ln in os_release.splitlines()
            if ln.startswith("PRETTY_NAME=")
        ),
        platform.system(),
    )
    return {
        "system": {
            "os": pretty,
            "kernel": platform.release(),
            "arch": platform.machine(),
            "python": sys.version.split()[0],
        },
        "cpu": parse_cpu(_read(proc / "cpuinfo"), os.cpu_count()),
        "memory": {
            **parse_meminfo(_read(proc / "meminfo")),
            "swap_devices": parse_swaps(_read(proc / "swaps")),
        },
        "disk": {"models": _disk(models_root), "work": _disk(work_dir)},
        "ffmpeg": _ffmpeg(),
        "accelerators": _accelerators(),
        "python_packages": {n: _py_package(n) for n in ("torch", "huggingface_hub", "onnxruntime")},
        "network_lock": netguard.was_locked_at_start(),
    }


def advise(report: dict) -> list[tuple[str, str]]:
    """Plain-language findings: (level, text). Thresholds are rules of thumb."""
    notes: list[tuple[str, str]] = []
    mem = report["memory"]
    if mem["available"] and mem["available"] < 12 * GIB:
        notes.append(
            (
                "info",
                f"{mem['available'] / GIB:.1f} GiB of RAM is free right now. "
                "Sawtak loads ONE model "
                "at a time and frees it before loading the next, so this is workable.",
            )
        )
    if mem["swap_total"] == 0:
        notes.append(
            ("info", "No swap or zram is active. Fine for now; large models later may need it.")
        )
    for key, label in (("models", "model store"), ("work", "work folder")):
        free = report["disk"][key]["free"]
        if free < 40 * GIB:
            notes.append(
                (
                    "warn",
                    f"Only {free / GIB:.0f} GiB free for the {label} "
                    f"({report['disk'][key]['path']}). "
                    "Point SAWTAK_MODELS at a bigger disk (NVMe) before downloading models.",
                )
            )
    ff = report["ffmpeg"]
    if not ff["found"]:
        notes.append(("error", "ffmpeg is not installed. Every stage needs it."))
    elif not (ff["has_aac"] and ff["has_x264"]):
        notes.append(
            ("warn", "ffmpeg lacks the aac or libx264 encoder; the final video step needs both.")
        )
    acc = report["accelerators"]
    # "llvmpipe" is Vulkan running on the CPU, so it is not a real GPU.
    real_vulkan = [d for d in (acc["vulkan"] or []) if "llvmpipe" not in d.lower()]
    if real_vulkan:
        notes.append(
            (
                "info",
                "A Vulkan device is listed, but that does not prove AI compute works on it. "
                "We test that for real in the benchmark step before relying on it.",
            )
        )
    if not (real_vulkan or acc["opencl"] or acc["nvidia"]):
        notes.append(
            (
                "info",
                "No usable GPU/compute device was detected, so models run on the CPU. "
                "Expect a dub to be an overnight batch job, not real time.",
            )
        )
    if report["python_packages"]["huggingface_hub"] is None:
        notes.append(
            (
                "info",
                "Install the downloader on the machine that fetches models: "
                "pip install 'sawtak[hf]'",
            )
        )
    return notes


def _gib(n: int) -> str:
    return f"{n / GIB:.1f} GiB"


def render(report: dict) -> str:
    """The human-readable report."""
    s, c, m, d = report["system"], report["cpu"], report["memory"], report["disk"]
    lines = ["Sawtak doctor", "=============", ""]
    lines.append(f"System   : {s['os']}  (kernel {s['kernel']}, {s['arch']}, Python {s['python']})")
    cpu = c["model"] or ", ".join(f"{n}x {k}" for k, n in c["arm_cores"].items()) or "unknown"
    lines.append(f"CPU      : {cpu}  [{c['cores']} cores]")
    lines.append(f"RAM      : {_gib(m['total'])} total, {_gib(m['available'])} available")
    swap = ", ".join(m["swap_devices"]) or "none"
    lines.append(f"Swap     : {_gib(m['swap_total'])}  ({swap})")
    lines.append(f"Disk     : models {_gib(d['models']['free'])} free at {d['models']['path']}")
    lines.append(f"           work   {_gib(d['work']['free'])} free at {d['work']['path']}")
    ff = report["ffmpeg"]
    lines.append("ffmpeg   : " + (f"{ff['version']}" if ff["found"] else "NOT FOUND"))
    a = report["accelerators"]
    lines.append(f"Vulkan   : {', '.join(a['vulkan']) if a['vulkan'] else 'none found'}")
    lines.append(
        f"OpenCL   : {len(a['opencl'])} device line(s)" if a["opencl"] else "OpenCL   : none found"
    )
    lines.append(f"NVIDIA   : {', '.join(a['nvidia']) if a['nvidia'] else 'none found'}")
    lines.append(f"GPU nodes: {', '.join(a['render_nodes']) or 'none'}")
    pk = report["python_packages"]
    lines.append("Packages : " + ", ".join(f"{k} {v or '-'}" for k, v in pk.items()))
    lines.append(f"Net lock : {'ON' if report['network_lock'] else 'off'}")
    lines.append("")
    notes = advise(report)
    if notes:
        lines.append("Findings")
        lines.append("--------")
        lines.extend(f"[{lvl}] {text}" for lvl, text in notes)
    return "\n".join(lines)
