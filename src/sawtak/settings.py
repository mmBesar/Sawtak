# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings you can change from the web page (saved in <home>/settings.json)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Settings:
    threads: int = 8  # CPU threads for Whisper (the Orange Pi 6 has 12: 8 fast + 4 small)
    max_chars: int = 42  # longest subtitle, in characters; longer ones are split

    def clean(self) -> Settings:
        """Keep every value inside a sensible range."""
        cpus = os.cpu_count() or 4
        self.threads = min(max(int(self.threads), 1), cpus)
        self.max_chars = min(max(int(self.max_chars), 20), 120)
        return self


def load(home: Path) -> Settings:
    try:
        raw = json.loads((home / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    known = {k: v for k, v in raw.items() if k in Settings.__dataclass_fields__}
    try:
        return Settings(**known).clean()
    except (TypeError, ValueError):
        return Settings().clean()


def save(home: Path, data: dict) -> Settings:
    current = asdict(load(home))
    current.update({k: v for k, v in data.items() if k in Settings.__dataclass_fields__})
    new = Settings(**current).clean()
    home.mkdir(parents=True, exist_ok=True)
    (home / "settings.json").write_text(json.dumps(asdict(new), indent=1), encoding="utf-8")
    return new
