# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which English lines need a look, shown in the editor and counted on the card."""

from __future__ import annotations

import json

from sawtak import srt, translate


def _job(folder, arabic, english, flags=(), reviewed=None):
    cue = lambda i, t: srt.Cue(i * 2.0, i * 2.0 + 1.8, t)  # noqa: E731
    (folder / "ar.auto.srt").write_text(
        srt.format([cue(i, t) for i, t in enumerate(arabic)]), encoding="utf-8"
    )
    (folder / "en.auto.srt").write_text(
        srt.format([cue(i, t) for i, t in enumerate(english)]), encoding="utf-8"
    )
    (folder / "en.flags.json").write_text(json.dumps(list(flags)), encoding="utf-8")
    if reviewed:
        (folder / "en.reviewed.srt").write_text(
            srt.format([cue(i, t) for i, t in enumerate(reviewed)]), encoding="utf-8"
        )


def test_a_flagged_arabic_line_marks_its_english_line(tmp_path):
    _job(tmp_path, ["a", "b", "c"], ["First line.", "Second line.", "Third line."], flags=[2])
    assert translate.english_flags(tmp_path) == [2]


def test_editing_the_line_clears_the_flag(tmp_path):
    english = ["First line.", "Second line.", "Third line."]
    _job(tmp_path, ["a", "b", "c"], english, flags=[2], reviewed=[english[0], "Fixed.", english[2]])
    assert translate.english_flags(tmp_path) == []


def test_a_line_that_says_again_what_the_last_one_ended_with_is_flagged(tmp_path):
    english = ["to OpenSSL 4.0 with", "improvements and support", "to OpenSSL 4.0 with", "Done."]
    _job(tmp_path, ["a", "b", "c", "d"], english)
    assert translate.english_flags(tmp_path) == [3]


def test_normal_lines_are_not_flagged(tmp_path):
    _job(tmp_path, ["a", "b"], ["It works well.", "And it is fast."])
    assert translate.english_flags(tmp_path) == []
