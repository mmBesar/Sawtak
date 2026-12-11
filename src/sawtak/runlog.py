# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run history: what every finished stage took, with which settings and models, and what came out.

Every time a stage finishes (transcribe, translate, dub) one line is added to `runs.jsonl` in
your data folder. Comparing a run with the one before it for the same stage shows what you
changed (a setting, a model, the hardware) and how it moved the time and the result. Nothing
here is sent anywhere, and no file names or texts are stored, only numbers and model names.
"""

from __future__ import annotations

import dataclasses
import json
import os
import platform
import time
from pathlib import Path

from . import settings as settings_mod

# The settings that can change a stage's speed or output.
KEYS = {
    "transcribe": ("threads", "max_chars", "whisper_prompt"),
    "translate": ("threads", "llm_args"),
    "dub": ("threads", "tts_dtype", "tts_batch", "tts_temperature", "dub_join", "dub_max_speed"),
}


def machine() -> dict:
    """A short description of this computer (for comparing runs between machines)."""
    cpu = ""
    try:
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.lower().startswith(("model name", "hardware", "model\t")):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    ram = 0.0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal"):
                ram = round(int(line.split()[1]) / 1024 / 1024, 1)
                break
    except (OSError, ValueError):
        pass
    return {"cpu": cpu or platform.processor() or platform.machine(), "cores": os.cpu_count() or 0,
            "ram_gb": ram, "os": platform.system() + " " + platform.release()}  # fmt: skip


def record(
    home: Path,
    stage: str,
    job_id: str,
    seconds: float,
    audio_seconds: float,
    settings: settings_mod.Settings,
    models: dict[str, str],
    result: dict,
    bench: bool = False,
) -> None:
    """Add one line to the history. Never raises: a full disk must not fail a finished stage."""
    try:
        everything = dataclasses.asdict(settings)
        entry = {
            "time": round(time.time()), "stage": stage, "job": job_id, "bench": bench,
            "seconds": round(seconds, 1), "audio_seconds": round(audio_seconds, 1),
            "settings": {k: everything[k] for k in KEYS.get(stage, ())},
            "models": {k: Path(v).name for k, v in models.items() if v},
            "result": result, "machine": machine(),
        }  # fmt: skip
        home.mkdir(parents=True, exist_ok=True)
        with (home / "runs.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except (OSError, TypeError, KeyError):
        pass


def load(home: Path) -> list[dict]:
    path = home / "runs.jsonl"
    out = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return out


def _flat(run: dict) -> dict:
    flat = {f"setting {k}": v for k, v in run.get("settings", {}).items()}
    flat.update({f"model {k}": v for k, v in run.get("models", {}).items()})
    machine_ = run.get("machine") or {}
    flat.update({"machine": f"{machine_.get('cpu', '')} x{machine_.get('cores', '')}".strip()})
    return flat


def changes(before: dict, after: dict) -> list[str]:
    """What differs between two runs of a stage: settings, models, machine."""
    a, b = _flat(before), _flat(after)
    return [f"{k}: {a.get(k, '-')} -> {b.get(k, '-')}" for k in b if a.get(k) != b.get(k)]


def annotate(runs: list[dict]) -> list[dict]:
    """Each run with `speed` (seconds of work per second of audio), `changed` (what is different
    from the run before it for the same stage) and `delta` (the change in time, percent)."""
    last: dict[str, dict] = {}
    out = []
    for run in runs:
        prev = last.get(run["stage"])
        audio = run.get("audio_seconds") or 0
        item = {**run, "speed": round(run["seconds"] / audio, 2) if audio else None,
                "changed": changes(prev, run) if prev else [], "delta": None}  # fmt: skip
        if prev and prev.get("audio_seconds") and audio:
            before = prev["seconds"] / prev["audio_seconds"]
            now = run["seconds"] / audio
            item["delta"] = round(100 * (now - before) / before) if before else None
        out.append(item)
        last[run["stage"]] = run
    return out


def _clock(seconds: float) -> str:
    seconds = round(seconds)
    h, m, s = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def report(runs: list[dict], stage: str = "", last: int = 0) -> str:
    """The history as readable text, newest last."""
    rows = [r for r in annotate(runs) if not stage or r["stage"] == stage]
    rows = rows[-last:] if last else rows
    if not rows:
        return (
            "No runs recorded yet. Finish a stage (or run: sawtak bench FILE) and they appear here."
        )
    lines = []
    for r in rows:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["time"]))
        speed = f"{r['speed']}x" if r["speed"] is not None else "-"
        delta = f" ({r['delta']:+d}%)" if r["delta"] is not None else ""
        tag = " [bench]" if r.get("bench") else ""
        took, audio = _clock(r["seconds"]), _clock(r["audio_seconds"])
        lines.append(f"{when}  {r['stage']:<10} {took:>8} for {audio} of audio  "
                     f"speed {speed}{delta}{tag}")  # fmt: skip
        stats = ", ".join(f"{k} {v}" for k, v in r.get("result", {}).items())
        if stats:
            lines.append(f"    result: {stats}")
        for c in r["changed"]:
            lines.append(f"    changed {c}")
    return "\n".join(lines)
