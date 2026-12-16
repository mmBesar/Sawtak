# SPDX-License-Identifier: AGPL-3.0-or-later
"""How loud the original sound is, every quarter second.

The editor uses this to show stretches that sound like speech but have no subtitle (Whisper
sometimes skips a spoken line without a word). It is measured once per job from the original
file with ffmpeg (fast) and kept in levels.json."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .errors import SawtakError

WINDOW = 0.25  # seconds per measurement
_LEVEL = re.compile(r"RMS_level=(-?inf|-?[\d.]+|nan)")


def measure(media: Path, window: float = WINDOW) -> list[float]:
    """Loudness (dB, about -120 for silence, 0 at full scale) of each `window` seconds."""
    n = int(16000 * window)
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000",
        "-af", f"asetnsamples=n={n}:p=0,astats=metadata=1:reset=1,"
               "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
        "-f", "null", "-",
    ]  # fmt: skip
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SawtakError(f"could not measure the sound: {exc}") from exc
    if done.returncode != 0:
        raise SawtakError(f"ffmpeg could not read this file: {done.stderr.strip()[-200:]}")
    levels = []
    for raw in _LEVEL.findall(done.stdout):
        try:
            value = float(raw)
        except ValueError:
            value = -120.0
        levels.append(-120.0 if value != value or value < -120 else round(min(value, 0.0), 1))
    return levels


def for_job(folder: Path, media: Path) -> dict:
    """The levels of this job's original file (measured once, then read from levels.json)."""
    cache = folder / "levels.json"
    stamp = [media.stat().st_size, int(media.stat().st_mtime)]
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("stamp") == stamp and data.get("db"):
            return data
    except (OSError, ValueError):
        pass
    data = {"window": WINDOW, "stamp": stamp, "db": measure(media)}
    cache.write_text(json.dumps(data), encoding="utf-8")
    return data
