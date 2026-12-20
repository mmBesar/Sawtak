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
LEAD = 0.1  # a subtitle appears this much before its first word
MAX_WORD = 0.6  # the last word of a piece is not held longer than this
# Words a line should never END on (the sentence goes on): a line that ends on one of these
# reads as cut in the wrong place. Arabic first, then the small English ones used by `wrap`.
_WEAK_END = frozenset(
    "في من على علي إلى الى عن مع لكل كل أن ان إن لأن لان بأن حتى ثم أو او و ما لا لم لن قد عند "
    "بعد قبل بين خلال حول لكن بس علشان عشان اللي الي إللي هذا هذه ده دي دا ال "
    "a an the of to in on at for with by from and or but so that which who as if than into "
    "is are was were be our my your his her their this these those its".split()
)


def pauses(words: list[str], times: list[float]) -> list[float]:
    """Silence (seconds) before each word, from the start time of every word: the time between
    two starts minus what the word before needs to be said (the usual speed of this speaker)."""
    n = len(words)
    if n < 2 or len(times) != n:
        return [0.0] * n
    rates = sorted(
        (times[i] - times[i - 1]) / max(len(words[i - 1]), 1)
        for i in range(1, n)
        if times[i] > times[i - 1]
    )
    rate = rates[len(rates) // 2] if rates else 0.08
    return [0.0] + [
        max(0.0, (times[i] - times[i - 1]) - rate * len(words[i - 1])) for i in range(1, n)
    ]


def _best_cut(words: list[str], ideal: int, window: int, gaps: list[float] | None = None) -> int:
    """Index in `words` (1..len-1) where to cut: close to `ideal` characters, nicest place wins.

    Only cuts within `window` characters of the ideal are considered, so a nice-looking break
    can never make the pieces badly uneven. If none is that close, the closest one is used.
    A real pause (`gaps`, from the word times) is the best place of all; a line is never ended
    on a word that cannot end it (في، من، لكن ...) and never leaves one word alone.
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
        if gaps:
            score += window * min(gaps[i], 0.8) / 0.8  # where the speaker really stopped
        if words[i - 1].strip(_PUNCT).lower() in _WEAK_END:
            score -= window  # the sentence goes on: do not end the line here
        if (i == 1 or i == len(words) - 1) and len(words) > 3:
            score -= window / 2  # no piece of a single word
        candidates.append((abs(pos - ideal) <= window, score, i))
    inside = [c for c in candidates if c[0]] or candidates
    return max(inside, key=lambda c: c[1])[2]


def _ranges(words: list[str], parts: int, gaps: list[float] | None = None) -> list[tuple[int, int]]:
    """Cut the words into `parts` ranges of about equal length (start, end indexes)."""
    out: list[tuple[int, int]] = []
    lo = 0
    while parts > 1 and len(words) - lo > 1:
        rest = words[lo:]
        ideal = len(" ".join(rest)) // parts
        cut = _best_cut(rest, ideal, max(ideal // 3, 6), gaps[lo:] if gaps else None)
        out.append((lo, lo + cut))
        lo += cut
        parts -= 1
    out.append((lo, len(words)))
    return out


def _cut_into(words: list[str], parts: int, gaps: list[float] | None = None) -> list[str]:
    """Cut the words into `parts` pieces of about equal length."""
    return [" ".join(words[a:b]) for a, b in _ranges(words, parts, gaps)]


def split_ranges(
    words: list[str], max_chars: int, gaps: list[float] | None = None
) -> list[tuple[int, int]]:
    """Ranges of words, each at most about `max_chars` characters."""
    text_len = len(" ".join(words))
    if text_len <= max_chars or len(words) < 2:
        return [(0, len(words))]
    parts = math.ceil(text_len / max_chars)
    ranges = _ranges(words, parts, gaps)
    # If a piece is still too long, try one more piece (never more than one per word).
    while parts < len(words) and max(len(" ".join(words[a:b])) for a, b in ranges) > max_chars:
        parts += 1
        ranges = _ranges(words, parts, gaps)
    return ranges


def split_text(text: str, max_chars: int) -> list[str]:
    """Cut one text into pieces of at most about `max_chars` characters."""
    words = text.split()
    if len(text) <= max_chars or len(words) < 2:
        return [text.strip()]
    return [" ".join(words[a:b]) for a, b in split_ranges(words, max_chars)]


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


def split_cue(
    cue: Cue, max_chars: int, lines: int = 1, times: list[float] | None = None
) -> list[Cue]:
    """One subtitle in, one or more subtitles out, covering the same time span. A subtitle may
    hold up to `lines` lines of `max_chars` characters (they are laid out later, by `wrap`).

    With `times` (the start of every word, from Whisper) the cuts go where the speaker paused
    and every piece starts when its first word is said. Without them the time is shared in
    proportion to the length of the pieces."""
    words = cue.text.split()
    limit = max_chars * max(lines, 1)
    if times and len(times) == len(words) and len(cue.text) > limit and len(words) > 1:
        ranges = split_ranges(words, limit, pauses(words, times))
        out, start = [], cue.start
        for n, (a, b) in enumerate(ranges):
            last = n == len(ranges) - 1
            nxt = times[ranges[n + 1][0]] - LEAD if not last else cue.end
            end = cue.end if last else max(min(times[b - 1] + MAX_WORD, nxt), start + 0.1)
            out.append(Cue(round(start, 3), round(end, 3), " ".join(words[a:b])))
            start = max(nxt, end)
        return out
    pieces = split_text(cue.text, limit)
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
