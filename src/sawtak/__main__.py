# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lets you run `python -m sawtak` as well as the `sawtak` command."""

import sys

from .cli import main

sys.exit(main())
