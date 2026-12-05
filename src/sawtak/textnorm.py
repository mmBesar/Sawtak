# SPDX-License-Identifier: AGPL-3.0-or-later
"""Arabic-aware text comparison: normalize, score (WER/CER), and show word differences.

Two transcripts that differ only in diacritics, punctuation, or the spelling of
alef / ya / ta-marbuta are NOT counted as different, so the numbers reflect real
word errors and not writing-style noise.

The special characters are built from their Unicode numbers (not typed in) so the
source stays readable: invisible marks cannot hide in this file.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections.abc import Sequence


def _span(first: int, last: int) -> str:
    """All characters from Unicode number `first` to `last`."""
    return "".join(chr(code) for code in range(first, last + 1))


# Diacritics (harakat) 064B-065F, small marks 0610-061A, 0670, 06D6-06ED, and tatweel 0640.
_MARKS = re.compile(
    "["
    + re.escape(
        _span(0x0610, 0x061A) + _span(0x064B, 0x065F) + chr(0x0670) + _span(0x06D6, 0x06ED)
        + chr(0x0640)
    )
    + "]"
)  # fmt: skip
# Alef with hamza above (0623), hamza below (0625), madda (0622) and wasla (0671).
_ALEF_FORMS = re.compile("[" + "".join(chr(c) for c in (0x0623, 0x0625, 0x0622, 0x0671)) + "]")
_ALEF = chr(0x0627)
_ALEF_MAQSURA, _YA = chr(0x0649), chr(0x064A)
_TA_MARBUTA, _HA = chr(0x0629), chr(0x0647)
# Arabic-Indic digits (0660-0669) and Persian digits (06F0-06F9) -> ASCII digits.
_DIGITS = str.maketrans(_span(0x0660, 0x0669) + _span(0x06F0, 0x06F9), "0123456789" * 2)
_PUNCT = re.compile(r"[^\w\s]")  # anything that is not a letter, digit or space


def normalize(text: str) -> str:
    """Reduce a transcript to its comparable core."""
    t = unicodedata.normalize("NFKC", text)
    t = _MARKS.sub("", t)
    t = _ALEF_FORMS.sub(_ALEF, t)
    t = t.replace(_ALEF_MAQSURA, _YA)
    t = t.replace(_TA_MARBUTA, _HA)
    t = t.translate(_DIGITS)
    t = _PUNCT.sub(" ", t.lower())
    return " ".join(t.split())


def words(text: str) -> list[str]:
    return normalize(text).split()


def edit_distance(a: Sequence, b: Sequence) -> int:
    """Minimum number of insertions, deletions and substitutions to turn a into b."""
    if len(a) < len(b):  # the distance is symmetric; keep the inner loop short
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate against a reference (0.0 = perfect)."""
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return edit_distance(ref, hyp) / len(ref)


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate against a reference (spaces count as characters)."""
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return edit_distance(ref, hyp) / len(ref)


def difference(a: str, b: str) -> float:
    """How different two transcripts are, with neither one treated as the truth."""
    wa, wb = words(a), words(b)
    longest = max(len(wa), len(wb))
    return edit_distance(wa, wb) / longest if longest else 0.0


def diff_markup(a: str, b: str) -> str:
    """The shared text, with every disagreement shown as [[ a <> b ]]."""
    wa, wb = words(a), words(b)
    parts: list[str] = []
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if op == "equal":
            parts.append(" ".join(wa[a0:a1]))
        else:
            left = " ".join(wa[a0:a1]) or "-"
            right = " ".join(wb[b0:b1]) or "-"
            parts.append(f"[[ {left} <> {right} ]]")
    return " ".join(parts)
