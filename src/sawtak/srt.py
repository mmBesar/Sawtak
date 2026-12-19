# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read and write SRT subtitle files (the format every video editor understands)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_TIME = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})")


@dataclass
class Cue:
    """One subtitle: it appears at `start`, disappears at `end` (seconds), shows `text`."""

    start: float
    end: float
    text: str


def parse_time(text: str) -> float:
    m = _TIME.fullmatch(text.strip())
    if not m:
        raise ValueError(f"bad time: {text!r}")
    h, mi, s, ms = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def format_time(seconds: float) -> str:
    ms = round(max(seconds, 0) * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


# YouTube's own caption format (.sbv): `0:00:01.500,0:00:04.000` then the text.
_SBV_TIME = re.compile(r"\s*(\d+:\d{2}:\d{2}\.\d+)\s*,\s*(\d+:\d{2}:\d{2}\.\d+)\s*")


def parse(text: str) -> list[Cue]:
    """Read SRT text (or YouTube's .sbv). Tolerates blank lines, missing numbers and Windows
    line ends."""
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        for i, line in enumerate(lines):
            if "-->" in line:
                left, right = line.split("-->", 1)
                body = " ".join(ln.strip() for ln in lines[i + 1 :])
                cues.append(Cue(parse_time(left), parse_time(right.split()[0]), body))
                break
            sbv = _SBV_TIME.fullmatch(line)
            if sbv:
                body = " ".join(ln.strip() for ln in lines[i + 1 :])
                cues.append(Cue(parse_time(sbv.group(1)), parse_time(sbv.group(2)), body))
                break
    return cues


def format(cues: list[Cue]) -> str:  # noqa: A001 - mirrors parse()
    """Write SRT text. Numbers are always rewritten 1, 2, 3 ..."""
    out = []
    for n, c in enumerate(cues, 1):
        out.append(f"{n}\n{format_time(c.start)} --> {format_time(c.end)}\n{c.text.strip()}\n")
    return "\n".join(out)


_MARKUP = re.compile(r"<[^>]*>|\{\\[^}]*\}")  # <i>..</i>, <font ..>, {\an8} and the like


def decode(raw: bytes) -> str:
    """Text of an SRT file from any editor: UTF-8 (with or without BOM), else Windows Arabic
    (cp1256, what older Arabic tools save), else Latin-1."""
    for encoding in ("utf-8-sig", "cp1256"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def clean_import(text: str) -> list[Cue]:
    """Subtitles from a file made elsewhere (a professional editor): styling tags are removed
    (they would be spoken by the dub), empty and broken-time lines are fixed or dropped, and the
    lines are put in time order. Raises ValueError when no subtitle can be read at all."""
    cues: list[Cue] = []
    for cue in parse(text):
        words = re.sub(r"\s+", " ", _MARKUP.sub("", cue.text)).strip()
        if not words:
            continue
        end = cue.end if cue.end > cue.start else cue.start + 0.5
        cues.append(Cue(cue.start, end, words))
    if not cues:
        raise ValueError("no subtitles found in this file")
    cues.sort(key=lambda c: c.start)
    return cues


def is_arabic(cues: list[Cue]) -> bool:
    """Is this subtitle file mostly Arabic (and not English or another Latin-script language)?"""
    arabic = latin = 0
    for cue in cues:
        for ch in cue.text:
            if "\u0600" <= ch <= "\u06ff" or "\u0750" <= ch <= "\u077f":
                arabic += 1
            elif ch.isascii() and ch.isalpha():
                latin += 1
    return arabic >= latin


def laid_out(text: str, max_chars: int, lines: int) -> str:
    """SRT text with every subtitle laid out on up to `lines` balanced lines (for downloads and
    video editors). What is stored keeps one text per subtitle, so editing stays simple."""
    from .subsplit import wrap

    cues = [Cue(c.start, c.end, wrap(c.text, max_chars, lines)) for c in parse(text)]
    return format(cues)
