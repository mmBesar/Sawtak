# SPDX-License-Identifier: AGPL-3.0-or-later
"""The term dictionary: a plain text list of "wrong = right" lines.

Speech engines often misspell the English words in an Arabic sentence (Fedora written as
"فدورة", RPM as "ربي ام"). This file teaches Sawtak your spelling. It is applied after the
engine, and every change it makes is reported, so you can check it in the audit step.

File format (one rule per line, # starts a comment):

    فدورة = فيدورا
    عطر التحقق = عطل التحقق
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# Arabic one-letter prefixes that stick to a word (and, so, with, for, like).
_PREFIXES = "وفبلك"


@dataclass(frozen=True)
class Change:
    """One automatic replacement: what the engine wrote, and what we put instead."""

    before: str
    after: str


def parse_rules(text: str) -> list[tuple[str, str]]:
    """Read the dictionary text into (wrong, right) pairs. Bad lines are ignored."""
    rules: list[tuple[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        wrong, right = (part.strip() for part in line.split("=", 1))
        if wrong and right and wrong != right:
            rules.append((wrong, right))
    return rules


def merged(mine: str) -> list[tuple[str, str]]:
    """The built-in rules (new ones arrive with every update) overlaid by YOUR file: a rule of
    yours with the same "wrong" wins, and `word = word` switches a built-in rule off."""
    rules = {}
    for text in (default_text(), mine):
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                wrong, right = (part.strip() for part in line.split("=", 1))
                if wrong and right:
                    rules[wrong.lower()] = (wrong, right)
    return [(w, r) for w, r in rules.values() if w != r]


def default_text() -> str:
    return (Path(__file__).parent / "terms.default.txt").read_text(encoding="utf-8")


class Dictionary:
    """Compiled rules. Longest phrases win, so "دي انه" is tried before "انه"."""

    def __init__(self, rules: list[tuple[str, str]]):
        self.rules = sorted(rules, key=lambda r: -len(r[0]))
        self._compiled = []
        for wrong, right in self.rules:
            body = re.escape(wrong).replace(r"\ ", r"\s+")
            # A rule only matches whole words; an Arabic one may carry a one-letter prefix.
            pattern = rf"(?<!\w)(?P<pre>[{_PREFIXES}]?)(?P<hit>{body})(?!\w)"
            self._compiled.append((re.compile(pattern, re.IGNORECASE), wrong, right))

    @classmethod
    def from_text(cls, text: str) -> Dictionary:
        return cls(parse_rules(text))

    def apply(self, text: str) -> tuple[str, list[Change]]:
        """Return the fixed text and the list of changes made."""
        changes: list[Change] = []
        for pattern, _wrong, right in self._compiled:

            def swap(m: re.Match, right: str = right) -> str:
                changes.append(Change(m.group("hit"), right))
                return m.group("pre") + right

            text = pattern.sub(swap, text)
        return text, changes
