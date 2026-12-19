# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cut long subtitles into short ones that are comfortable to read.

Whisper often gives one 9-second, 120-character subtitle. Viewers need about 40 characters at
a time. We split each long subtitle at word boundaries into equal-ish parts, preferring to cut
after punctuation or just before a joining word (و، لكن، بس ...), and share the time between the
parts in proportion to their length (there are no word timestamps to do better, and the
difference is small for such short pieces).
"""

from __future__ import annotations

import math

from .srt import Cue

# Words that usually start a new thought: a good place to break a line.
_JOINERS = {"لكن", "بس", "علشان", "عشان", "يعني", "بحيث", "بمعنى", "اللي", "ان", "إن", "او", "أو"}
_PUNCT = "،,.؟?!:؛;"
MIN_SECONDS = 0.6


def _best_cut(words: list[str], ideal: int, window: int) -> int:
    """Index in `words` (1..len-1) where to cut: close to `ideal` characters, nicest place wins.

    Only cuts within `window` characters of the ideal are considered, so a nice-looking break
    can never make the pieces badly uneven. If none is that close, the closest one is used.
    """
    candidates = []
    pos = 0
    for i in range(1, len(words)):
        pos += len(words[i - 1]) + 1
        score = -abs(pos - ideal)
        if words[i - 1][-1] in _PUNCT:
            score += window / 2  # right after a comma or full stop
        elif words[i] in _JOINERS or (words[i].startswith("و") and len(words[i]) > 3):
            score += window / 4  # just before a joining word
        candidates.append((abs(pos - ideal) <= window, score, i))
    inside = [c for c in candidates if c[0]] or candidates
    return max(inside, key=lambda c: c[1])[2]


def _cut_into(words: list[str], parts: int) -> list[str]:
    """Cut the words into `parts` pieces of about equal length."""
    pieces: list[str] = []
    while parts > 1 and len(words) > 1:
        ideal = len(" ".join(words)) // parts
        cut = _best_cut(words, ideal, max(ideal // 3, 6))
        pieces.append(" ".join(words[:cut]))
        words = words[cut:]
        parts -= 1
    pieces.append(" ".join(words))
    return pieces


def split_text(text: str, max_chars: int) -> list[str]:
    """Cut one text into pieces of at most about `max_chars` characters."""
    words = text.split()
    if len(text) <= max_chars or len(words) < 2:
        return [text.strip()]
    parts = math.ceil(len(text) / max_chars)
    pieces = _cut_into(words, parts)
    # If a piece is still too long, try one more piece (never more than one per word).
    while max(len(p) for p in pieces) > max_chars and parts < len(words):
        parts += 1
        pieces = _cut_into(words, parts)
    return pieces


def wrap(text: str, max_chars: int, lines: int = 2) -> str:
    """Lay one subtitle out on up to `lines` lines of about `max_chars` characters each, cutting
    where it reads best (after a comma or full stop, before a joining word) and keeping the
    lines about equally long. A text that fits on one line stays on one line. More lines than
    `lines` are used only when the text cannot fit otherwise."""
    flat = " ".join(text.split())
    words = flat.split()
    if lines < 2 or len(flat) <= max_chars or len(words) < 2:
        return flat
    count = max(min(lines, len(words)), math.ceil(len(flat) / max_chars))
    return "\n".join(_cut_into(words, min(count, len(words))))


def split_cue(cue: Cue, max_chars: int, lines: int = 1) -> list[Cue]:
    """One subtitle in, one or more subtitles out, covering the same time span. A subtitle may
    hold up to `lines` lines of `max_chars` characters (they are laid out later, by `wrap`)."""
    pieces = split_text(cue.text, max_chars * max(lines, 1))
    if len(pieces) == 1:
        return [Cue(cue.start, cue.end, pieces[0])]
    total = sum(len(p) for p in pieces) or 1
    span = max(cue.end - cue.start, MIN_SECONDS * len(pieces))
    out, t = [], cue.start
    for i, piece in enumerate(pieces):
        end = cue.start + span if i == len(pieces) - 1 else t + span * len(piece) / total
        out.append(Cue(round(t, 3), round(end, 3), piece))
        t = end
    return out
