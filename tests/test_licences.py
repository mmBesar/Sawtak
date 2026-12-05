# SPDX-License-Identifier: AGPL-3.0-or-later
"""The licence gate must be strict: anything unclear is blocked."""

import pytest

from sawtak import licences


@pytest.mark.parametrize("name", ["Apache-2.0", "apache-2.0", "MIT", "mit", "BSD-3-Clause"])
def test_allowed(name):
    assert licences.check(name).ok


@pytest.mark.parametrize(
    "name",
    [
        "cc-by-nc-4.0",
        "CC-BY-NC-SA-4.0",
        "other",
        "",
        None,
        "openrail",
        "llama3",
        "gemma",
        "GPL-3.0",
    ],
)
def test_blocked(name):
    verdict = licences.check(name)
    assert not verdict.ok
    assert verdict.reason


def test_cc_by_needs_credit():
    assert licences.check("cc-by-4.0").needs_attribution


def test_same_ignores_case():
    assert licences.same("apache-2.0", "Apache-2.0")
    assert not licences.same("mit", "apache-2.0")
