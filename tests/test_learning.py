# SPDX-License-Identifier: AGPL-3.0-or-later
"""Learning from corrections: no duplicate rules, vocabulary for Whisper."""

from __future__ import annotations

from sawtak import vocab
from sawtak.server import add_rule, known_rule


def test_a_rule_is_never_added_twice(tmp_path):
    f = tmp_path / "terms.txt"
    assert add_rule(f, "بترFS", "Btrfs") is True
    assert add_rule(f, "بترFS", "Btrfs") is False
    assert add_rule(f, " بترFS ", "Btrfs") is False  # extra spaces do not make a new rule
    assert f.read_text(encoding="utf-8").count("بترFS") == 1


def test_a_new_answer_for_the_same_word_replaces_the_old_one(tmp_path):
    f = tmp_path / "terms.txt"
    f.write_text("# mine\nXT4 = XT4\nother = thing\n", encoding="utf-8")
    assert add_rule(f, "XT4", "EXT4") is True
    text = f.read_text(encoding="utf-8")
    assert "XT4 = EXT4" in text and "XT4 = XT4" not in text
    assert "# mine" in text and "other = thing" in text


def test_saved_rules_are_not_offered_again(tmp_path):
    assert not known_rule(tmp_path, "بترFS", "Btrfs")
    add_rule(tmp_path / "terms.txt", "بترFS", "Btrfs")
    assert known_rule(tmp_path, "بترFS", "Btrfs")
    assert not known_rule(tmp_path, "بترFS", "BTRFS")


def test_vocabulary_prompt_and_learning(tmp_path):
    text = vocab.prompt(tmp_path)
    assert text.startswith(vocab.INTRO) and "Btrfs" in text and len(text) <= vocab.LIMIT + 5
    assert vocab.learn(tmp_path, "حلقة عن Zorin OS و btrfs") == ["Zorin", "OS"]
    assert vocab.learn(tmp_path, "Zorin") == []  # already known: not added twice
    assert vocab.prompt(tmp_path).index("Zorin") < vocab.prompt(tmp_path).index("Btrfs")
    assert (tmp_path / "vocabulary.txt").read_text(encoding="utf-8").count("Zorin") == 1


def test_the_8_bit_whisper_file_is_preferred(tmp_path):
    from sawtak.modelscan import ModelInfo, default_pick

    lic = {"state": "verified"}
    full = ModelInfo(
        "/m/ggml-large-v3-turbo.bin", "ggml-large-v3-turbo.bin", "speech", 1600, "", lic
    )
    q8 = ModelInfo(
        "/m/ggml-large-v3-turbo-q8_0.bin", "ggml-large-v3-turbo-q8_0.bin", "speech", 870, "", lic
    )
    q5 = ModelInfo(
        "/m/ggml-large-v3-turbo-q5_0.bin", "ggml-large-v3-turbo-q5_0.bin", "speech", 570, "", lic
    )
    assert default_pick([full, q5, q8], "speech") is q8
    assert default_pick([full, q5], "speech") is full  # the less-tested 5-bit file is not picked


def test_built_in_names_are_fixed_and_digits_stay_digits():
    from sawtak import terms

    d = terms.Dictionary(terms.parse_rules(terms.default_text()))
    text, changes = d.apply("حصلت تحسينات في Btrfs وXT4 ودعم NVIC مع Q6.10 وEXT4")
    assert "وEXT4" in text and "NVENC" in text and "Qt6.10" in text
    assert text.count("EXT4") == 2 and len(changes) == 3  # an already correct EXT4 is left alone
    assert any(ch.isdigit() for ch in vocab.INTRO)
