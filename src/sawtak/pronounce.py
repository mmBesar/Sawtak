# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a written word is SAID by the voice (Btrfs -> "Butter F S"); the subtitles stay as written.

Your own list is `pronunciation.txt` in your data folder (made from the built-in one on first use;
your lines win). Words not in the list that look like a name with a number (EXT4) or an
all-capital abbreviation (3 to 5 letters) are spelled out letter by letter.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

DEFAULT = Path(__file__).with_name("pronounce.default.txt")


_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
         "fifteen sixteen seventeen eighteen nineteen").split()  # fmt: skip
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def number_words(n: int) -> str:
    """0 to 999999 in English words; four-digit years the way people say them (2028 = twenty
    twenty eight)."""
    if 1100 <= n <= 2099 and not 2000 <= n <= 2009:
        a, b = divmod(n, 100)
        return number_words(a) + (
            " hundred" if b == 0 else (" oh " if b < 10 else " ") + number_words(b)
        )
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " hundred" + (" " + number_words(n % 100) if n % 100 else "")
    return (
        number_words(n // 1000) + " thousand" + (" " + number_words(n % 1000) if n % 1000 else "")
    )


def parse(text: str) -> dict[str, str]:
    pairs = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            written, said = line.split("=", 1)
            if written.strip() and said.strip():
                pairs[written.strip()] = said.strip()
    return pairs


def load(home: Path) -> dict[str, str]:
    mine = home / "pronunciation.txt"
    if not mine.is_file():
        home.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DEFAULT, mine)
    pairs = parse(DEFAULT.read_text(encoding="utf-8"))  # new built-in words arrive with updates
    pairs.update(parse(mine.read_text(encoding="utf-8")))
    return pairs


def spoken(text: str, pairs: dict[str, str]) -> str:
    """The text as the voice should read it."""
    for written in sorted(pairs, key=len, reverse=True):
        pattern = r"(?<![\w])" + re.escape(written) + r"(?![\w])"
        text = re.sub(pattern, lambda _m, w=written: pairs[w], text, flags=re.IGNORECASE)
    # a name made of joined words (OnlyOffice, GitHub, LibreOffice) is said as its parts; left
    # joined, the voice swallows the end of it ("OnlyOf")
    text = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text)
    text = re.sub(
        r"\b([A-Za-z]{2,5})(\d+)\b", lambda m: " ".join(m.group(1).upper()) + f" {m.group(2)}", text
    )
    text = re.sub(r"(?<![\w.,])\d{1,6}(?!\w|[.,]\d)", lambda m: number_words(int(m.group(0))), text)
    text = re.sub(r"\b([A-Z]{3,5})\b", lambda m: " ".join(m.group(1)), text)
    text = re.sub(r"\s*=\s*", " equals ", text)
    return " ".join(text.split())
