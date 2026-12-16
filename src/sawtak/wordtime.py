# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exact subtitle timing from Whisper's per-word times (DTW).

Whisper's own sentence times are loose: a sentence starts where the one before it ended, so after
a jingle or a pause the words appear too early. The per-word times (cross-attention, "DTW") say
where each word really is. They are only right when Whisper's silence filter is OFF: with the
filter on, whisper.cpp gives the word times of the audio with the silence cut out."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import srt
from .srt import Cue

LOW_CONFIDENCE = 0.5  # a sentence whose words Whisper was this unsure of, on average, is marked
LEAD = 0.1  # a subtitle appears this much before the first word, so the eye is ready
MAX_WORD = 0.6  # the last word of a sentence is not held longer than this
MIN_WORD = 0.15

# model file name -> the name whisper.cpp wants after --dtw (the most specific first)
_PRESETS = [
    (r"large[-._]?v3[-._]?turbo", "large.v3.turbo"),
    (r"large[-._]?v3", "large.v3"),
    (r"large[-._]?v2", "large.v2"),
    (r"large[-._]?v1|large(?![-._]?v)", "large.v1"),
    (r"medium[-._]en", "medium.en"),
    (r"medium", "medium"),
    (r"small[-._]en", "small.en"),
    (r"small", "small"),
    (r"base[-._]en", "base.en"),
    (r"base", "base"),
    (r"tiny[-._]en", "tiny.en"),
    (r"tiny", "tiny"),
]


def preset_for(model_name: str) -> str | None:
    """The --dtw preset for a Whisper model file, or None when it is not a known size."""
    name = model_name.lower()
    for pattern, preset in _PRESETS:
        if re.search(pattern, name):
            return preset
    return None


def supports(whisper_bin: Path) -> bool:
    """Does this whisper-cli know --dtw (older builds do not)?"""
    try:
        out = subprocess.run(
            [str(whisper_bin), "-h"], capture_output=True, text=True, check=False, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "--dtw" in (out.stdout + out.stderr)


def cues_from_json(path: Path) -> list[Cue]:
    """Subtitles from whisper-cli's full JSON (-ojf): the start of a sentence is its first word,
    the end is its last word (never stretched over a pause). A sentence whose word times are
    missing or do not fit its own span keeps Whisper's sentence times."""
    data = json.loads(path.read_text(encoding="utf-8"))
    parts = []
    for seg in data.get("transcription", []):
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        a = seg["offsets"]["from"] / 1000
        b = seg["offsets"]["to"] / 1000
        times = [
            t["t_dtw"] / 100
            for t in seg.get("tokens", [])
            if not str(t.get("text", "")).startswith("[_") and t.get("t_dtw", -1) >= 0
        ]
        if times and not (a - 1.0 <= times[0] <= b + 0.5):
            times = []  # the word times do not fit this sentence: do not trust them
        parts.append((text, a, b, times))
    cues: list[Cue] = []
    for i, (text, a, b, times) in enumerate(parts):
        if not times:
            start, end = a, b
        else:
            start = max(0.0, times[0] - LEAD)
            end = max(min(b, times[-1] + MAX_WORD), times[-1] + MIN_WORD)
        later = next((p[3][0] - LEAD for p in parts[i + 1 :] if p[3]), None)
        if later is not None:
            end = min(end, max(later, start + 0.2))
        if cues:
            start = max(start, cues[-1].end) if cues[-1].end < end - 0.1 else start
        cues.append(Cue(round(start, 3), round(max(end, start + 0.1), 3), text))
    return cues


def confidences(path: Path) -> list[list[float]]:
    """[start, end, mean probability of the words] for each sentence of Whisper's JSON."""
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for seg in data.get("transcription", []):
        probs = [
            float(t["p"])
            for t in seg.get("tokens", [])
            if not str(t.get("text", "")).startswith("[_") and "p" in t
        ]
        if probs and str(seg.get("text", "")).strip():
            out.append([
                seg["offsets"]["from"] / 1000, seg["offsets"]["to"] / 1000,
                round(sum(probs) / len(probs), 3),
            ])  # fmt: skip
    return out


def weak_lines(folder: Path, cues: list[Cue]) -> dict[int, float]:
    """{subtitle number: confidence} for lines Whisper was unsure of and you have not touched.
    A line you edited (its text differs from the automatic one) is not marked any more."""
    try:
        sentences = json.loads((folder / "ar.conf.json").read_text(encoding="utf-8"))
        auto = {
            (round(c.start, 1), c.text)
            for c in srt.parse((folder / "ar.auto.srt").read_text(encoding="utf-8"))
        }
    except (OSError, ValueError):
        return {}
    weak = {}
    for n, cue in enumerate(cues, 1):
        if (round(cue.start, 1), cue.text) not in auto:
            continue
        mid = (cue.start + cue.end) / 2
        found = [p for a, b, p in sentences if a - 0.05 <= mid <= b + 0.05]
        if found and min(found) < LOW_CONFIDENCE:
            weak[n] = min(found)
    return weak
