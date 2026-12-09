# SPDX-License-Identifier: AGPL-3.0-or-later
"""The channel's vocabulary: technical names the speech engine should spell correctly.

Whisper can be given a short starting text. Written in the style of the channel (an Arabic
sentence with the names in Latin letters) it spells Btrfs, EXT4, systemd, KeePassXC ... correctly
from the start, for every video, instead of Sawtak fixing them afterwards.

Two lists are used: the built-in one (`vocabulary.default.txt`, grows with updates) and YOUR list
(`vocabulary.txt` in your data folder). Words you correct in the editor are added to yours
automatically. One name per line, # starts a comment; your names come first.
"""

from __future__ import annotations

import re
from pathlib import Path

DEFAULT = Path(__file__).with_name("vocabulary.default.txt")
LIMIT = 560  # characters: Whisper reads about 220 tokens of starting text
INTRO = "حلقة أخبار لينكس والتقنية: صدر الإصدار 6.8 يوم 14 أكتوبر. "
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9+._-]*[A-Za-z0-9+]|[A-Za-z]")


def _names(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def load(home: Path) -> list[str]:
    mine = home / "vocabulary.txt"
    own = _names(mine.read_text(encoding="utf-8")) if mine.is_file() else []
    seen, out = set(), []
    for name in [*own, *_names(DEFAULT.read_text(encoding="utf-8"))]:
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def prompt(home: Path, limit: int = LIMIT) -> str:
    """The starting text for Whisper (empty if there are no names)."""
    out, size = [], len(INTRO)
    for name in load(home):
        if size + len(name) + 2 > limit:
            break
        out.append(name)
        size += len(name) + 2
    return INTRO + ", ".join(out) + "." if out else ""


def learn(home: Path, text: str) -> list[str]:
    """Add the Latin names in `text` to your list; returns the ones that were new."""
    known = {n.lower() for n in load(home)}
    new = []
    for name in _NAME.findall(text):
        if len(name) > 1 and name.lower() not in known:
            known.add(name.lower())
            new.append(name)
    if new:
        home.mkdir(parents=True, exist_ok=True)
        with (home / "vocabulary.txt").open("a", encoding="utf-8") as fh:
            fh.write("\n".join(new) + "\n")
    return new
