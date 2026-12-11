# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run history, the built-in terms reaching an old terms file, and a guard for personal data."""

from __future__ import annotations

import re
from pathlib import Path

from sawtak import runlog, settings, terms, transcribe


def _record(home, seconds, **change):
    run = settings.Settings(**change)
    runlog.record(home, "transcribe", "abc", seconds, 60, run, {"speech": "/x/model-q8.bin"},
                  {"subtitles": 20})  # fmt: skip


def test_runs_are_recorded_and_compared(tmp_path):
    _record(tmp_path, 120, threads=8)
    _record(tmp_path, 100, threads=12)
    runs = runlog.annotate(runlog.load(tmp_path))
    assert [r["speed"] for r in runs] == [2.0, 1.67]
    assert runs[1]["delta"] == -17
    assert runs[1]["changed"] == ["setting threads: 8 -> 12"]
    assert runs[0]["models"] == {"speech": "model-q8.bin"}  # a file name, never a folder path
    text = runlog.report(runlog.load(tmp_path))
    assert "changed setting threads: 8 -> 12" in text and "(-17%)" in text


def test_an_empty_history_says_how_to_start(tmp_path):
    assert "sawtak bench" in runlog.report(runlog.load(tmp_path))


def test_new_builtin_terms_reach_an_old_terms_file(tmp_path):
    (tmp_path / "terms.txt").write_text("# mine\nفدورة = فيدورا\n", encoding="utf-8")
    fixed, _ = transcribe.load_terms(tmp_path).apply("دعم S&P داخل النواة و ABT")
    assert "SMB" in fixed and "APT" in fixed


def test_your_own_rule_wins_and_a_same_word_rule_switches_a_builtin_off(tmp_path):
    (tmp_path / "terms.txt").write_text("ABT = abt-mine\nS&P = S&P\n", encoding="utf-8")
    fixed, _ = transcribe.load_terms(tmp_path).apply("ABT و S&P")
    assert fixed == "abt-mine و S&P"
    assert ("S&P", "S&P") not in terms.merged("S&P = S&P\n")


def test_nothing_personal_is_in_the_repo():
    """No address, folder, name or e-mail of the author may sit in a tracked file."""
    root = Path(__file__).resolve().parents[1]
    bad = [r"\b10\.10\.\d+\.\d+", "/mnt/" + "data", "proton" + r"\.me", "mohammed(?!aly22)",
           "محمد", "@mbe" + "sar"]  # fmt: skip
    hits = []
    for path in [*root.glob("src/**/*"), *root.glob("tests/*.py"), *root.glob("tools/*"),
                 root / "README.md", root / "pyproject.toml", root / "models.toml"]:  # fmt: skip
        if path.suffix in {".png", ".pyc"} or not path.is_file() or path.name == "test_runlog.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        hits += [f"{path.name}: {p}" for p in bad if re.search(p, text, re.IGNORECASE)]
    assert not hits, hits
