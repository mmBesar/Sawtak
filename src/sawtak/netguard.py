# SPDX-License-Identifier: AGPL-3.0-or-later
"""The network lock.

Your internet is limited, so only ONE thing in Sawtak may download models:
`sawtak models fetch`. Every other command (and every pipeline stage) runs with
the lock on, so a library that quietly tries to download something fails loudly
instead of eating your data plan.
"""

from __future__ import annotations

import os

# Environment switches understood by Sawtak and by the libraries we use.
_FLAGS = ("SAWTAK_OFFLINE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE")


_was_locked_at_start: bool | None = None


def is_locked() -> bool:
    """True if any of the switches asks for offline mode right now."""
    return any(os.environ.get(flag) == "1" for flag in _FLAGS)


def lock_network() -> None:
    """Turn the lock on for this process (remembering how the environment was before)."""
    global _was_locked_at_start
    if _was_locked_at_start is None:
        _was_locked_at_start = is_locked()
    for flag in _FLAGS:
        os.environ[flag] = "1"


def was_locked_at_start() -> bool:
    """Was the lock already on in the user's environment, before Sawtak set it?

    This is what `doctor` and `models status` report; otherwise they would always
    say ON, because Sawtak locks the network for every command that does not download.
    """
    return is_locked() if _was_locked_at_start is None else _was_locked_at_start
