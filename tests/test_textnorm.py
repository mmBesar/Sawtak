# SPDX-License-Identifier: AGPL-3.0-or-later
"""Arabic normalization and scoring: style differences must not count as errors."""

import pytest

from sawtak import textnorm


def test_diacritics_punctuation_and_spelling_variants_are_ignored():
    a = "مَرْحَباً بكم، في قناة لينكس!"
    b = "مرحبا بكم في قناه لينكس"
    assert textnorm.normalize(a) == textnorm.normalize(b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("أحمد", "احمد"),  # alef with hamza
        ("إلى", "الي"),  # alef with hamza below + alef maqsura
        ("الـــلغة", "اللغه"),  # tatweel + ta marbuta
        ("٢٠٢٦", "2026"),  # Arabic-Indic digits
        ("Docker", "docker"),  # Latin case
    ],
)
def test_normalize_variants(a, b):
    assert textnorm.normalize(a) == textnorm.normalize(b)


def test_real_differences_survive():
    assert textnorm.normalize("جديد") != textnorm.normalize("قديم")


def test_wer_counts_substitutions_deletions_insertions():
    assert textnorm.wer("a b c d", "a b c d") == 0
    assert textnorm.wer("a b c d", "a x c d") == 0.25
    assert textnorm.wer("a b c d", "a b c") == 0.25
    assert textnorm.wer("a b c d", "a b c d e") == 0.25


def test_wer_edge_cases():
    assert textnorm.wer("", "") == 0.0
    assert textnorm.wer("", "x") == 1.0


def test_cer_is_finer_than_wer():
    assert textnorm.cer("docker", "dockor") == pytest.approx(1 / 6)
    assert textnorm.wer("docker", "dockor") == 1.0


def test_difference_is_symmetric():
    a, b = "one two three four", "one 2 three"
    assert textnorm.difference(a, b) == textnorm.difference(b, a)


def test_diff_markup_shows_only_disagreements():
    out = textnorm.diff_markup("نستخدم docker في النظام", "نستخدم دوكر في النظام")
    assert "[[ docker <> دوكر ]]" in out
    assert out.startswith("نستخدم") and out.endswith("في النظام")


def test_diff_markup_handles_missing_words():
    assert "[[ b <> - ]]" in textnorm.diff_markup("a b c", "a c")
    assert "[[ - <> b ]]" in textnorm.diff_markup("a c", "a b c")
