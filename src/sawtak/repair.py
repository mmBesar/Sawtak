# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find speech that Whisper skipped, and listen to that stretch again.

Whisper sometimes gives a long subtitle with only a few words (it heard speech, wrote the first
sentence, and dropped the rest). Real speech is about 10-15 letters a second, so a subtitle of
five seconds or more with fewer than five letters a second almost certainly lost something.

For each such subtitle Sawtak cuts out that stretch and runs Whisper on it again, without the
starting text and the voice detector, then with steadier settings. A new text is accepted only
if it holds clearly more words and is not a repeating loop. Subtitles that cannot be repaired
stay as they are and are marked in red in the editor, so you know where to listen.
"""

from __future__ import annotations

from collections.abc import Callable

from .srt import Cue

SPARSE_SECONDS = 5.0  # shorter subtitles are never suspicious
SPARSE_CPS = 5.0  # letters per second below this = probably missing words
MAX_CPS = 22.0  # above this a new text is not believable
GAIN = 15  # a new text must have at least this many more letters
MAX_REPAIRS = 12  # at most this many stretches are listened to again per video
VARIANTS = ("plain", "steady")


def _chars(text: str) -> int:
    return len("".join(text.split()))


def sparse(cue: Cue) -> bool:
    """A long subtitle with very few words."""
    seconds = cue.end - cue.start
    return seconds >= SPARSE_SECONDS and _chars(cue.text) / seconds < SPARSE_CPS


def _loops(text: str) -> bool:
    words = text.split()
    return len(words) >= 6 and len(set(words)) / len(words) < 0.4


def _accept(cue: Cue, found: list[Cue]) -> bool:
    text = " ".join(c.text for c in found)
    n = _chars(text)
    seconds = max(cue.end - cue.start, 0.1)
    return n >= _chars(cue.text) + GAIN and n / seconds <= MAX_CPS and not _loops(text)


def _inside(cue: Cue, found: list[Cue]) -> list[Cue]:
    """Keep the new subtitles within the old one's time, so neighbours never overlap."""
    out = []
    for c in found:
        start, end = max(c.start, cue.start), min(c.end, cue.end)
        if end - start >= 0.2 and c.text.strip():
            out.append(Cue(start, end, c.text.strip()))
    return out


def repair(
    cues: list[Cue],
    retry: Callable[[float, float, str], list[Cue]],
    limit: int = MAX_REPAIRS,
    progress: Callable[[int, int], None] | None = None,
) -> tuple[list[Cue], int, int]:
    """Returns (new cues, how many were repaired, how many are still suspicious).

    `retry(start, end, variant)` listens to that stretch again and returns the cues it heard,
    with times in the video's own time.
    """
    todo = [i for i, c in enumerate(cues) if sparse(c)]
    chosen = set(todo[:limit])
    out: list[Cue] = []
    fixed = left = done = 0
    for i, cue in enumerate(cues):
        if i not in chosen:
            out.append(cue)
            left += i in todo  # suspicious, but over the limit
            continue
        replaced = None
        for variant in VARIANTS:
            found = _inside(cue, retry(cue.start, cue.end, variant))
            if found and _accept(cue, found):
                replaced = found
                break
        done += 1
        if progress:
            progress(done, len(chosen))
        if replaced:
            out += replaced
            fixed += 1
        else:
            out.append(cue)
            left += 1
    return out, fixed, left
