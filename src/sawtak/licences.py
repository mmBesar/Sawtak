# SPDX-License-Identifier: AGPL-3.0-or-later
"""The licence gate.

Your channel is monetized, so a model is only allowed if its licence clearly
permits commercial use. The allowlist is short ON PURPOSE. Anything unknown,
custom or non-commercial is blocked until a human reads it.

This is a safety net, not legal advice.
"""

from __future__ import annotations

from dataclasses import dataclass

# Licences we accept for commercial use.
ALLOWED = frozenset(
    {
        "Apache-2.0",
        "MIT",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MPL-2.0",
        "CC0-1.0",
        "CC-BY-4.0",
        "Unlicense",
    }
)

# Allowed, but you must credit the author (e.g. in the video description).
ATTRIBUTION = frozenset({"CC-BY-4.0"})

# Hugging Face writes licence tags in lowercase; map them to the proper SPDX name.
_CANONICAL = {name.lower(): name for name in ALLOWED}


@dataclass(frozen=True)
class Verdict:
    ok: bool
    spdx: str
    reason: str
    needs_attribution: bool = False


def normalize(licence: str | None) -> str:
    """Return the canonical SPDX name when we know it, else the cleaned text."""
    text = (licence or "").strip()
    return _CANONICAL.get(text.lower(), text)


def same(a: str | None, b: str | None) -> bool:
    """Do two licence strings mean the same licence?"""
    return normalize(a).lower() == normalize(b).lower()


def _looks_restricted(text: str) -> bool:
    """Spot non-commercial or custom licences from their name."""
    low = text.lower()
    markers = ("-nc", "nc-", "noncommercial", "non-commercial", "openrail", "llama", "gemma")
    return low in {"", "other", "unknown", "custom"} or any(m in low for m in markers)


def check(licence: str | None) -> Verdict:
    """Decide if a licence is safe for a monetized channel."""
    spdx = normalize(licence)
    if spdx in ALLOWED:
        return Verdict(True, spdx, "allowed", needs_attribution=spdx in ATTRIBUTION)
    if _looks_restricted(spdx):
        return Verdict(False, spdx or "(none)", "non-commercial, custom or unknown licence")
    return Verdict(False, spdx, "not on the allowlist; read it by hand before adding it")
