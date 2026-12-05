# SPDX-License-Identifier: AGPL-3.0-or-later
"""Errors we show to the user as ONE clean line (no Python traceback)."""


class SawtakError(Exception):
    """Base class: anything the user should read as a plain message."""


class ModelNotInstalled(SawtakError):
    """A stage asked for a model that is not in the local store."""


class OfflineError(SawtakError):
    """Something tried to use the network while the network lock is on."""
