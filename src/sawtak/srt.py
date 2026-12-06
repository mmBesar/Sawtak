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


def parse(text: str) -> list[Cue]:
    """Read SRT text. Tolerates blank lines, missing numbers and Windows line ends."""
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        for i, line in enumerate(lines):
            if "-->" in line:
                left, right = line.split("-->", 1)
                body = " ".join(ln.strip() for ln in lines[i + 1 :])
                cues.append(Cue(parse_time(left), parse_time(right.split()[0]), body))
                break
    return cues


def format(cues: list[Cue]) -> str:  # noqa: A001 - mirrors parse()
    """Write SRT text. Numbers are always rewritten 1, 2, 3 ..."""
    out = []
    for n, c in enumerate(cues, 1):
        out.append(f"{n}\n{format_time(c.start)} --> {format_time(c.end)}\n{c.text.strip()}\n")
    return "\n".join(out)
