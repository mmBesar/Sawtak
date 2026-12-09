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


# ---- missing speech --------------------------------------------------------------


def _cue(start, end, text):
    from sawtak.srt import Cue

    return Cue(start, end, text)


def test_a_long_cue_with_few_words_is_suspicious():
    from sawtak import repair

    assert repair.sparse(_cue(560.0, 570.0, "ننتقل بقى لكيدي بلازما ستة بونت تمانية"))
    assert not repair.sparse(_cue(0.0, 2.6, "المهمة في عالم البرمجيات الحرة"))  # short
    assert not repair.sparse(_cue(0.0, 8.0, "كلام كثير " * 12))  # normal speed


def test_repair_replaces_only_believable_new_text():
    from sawtak import repair

    full = "جي سي سي ستة عشر بوينت اتنين وإل في ام تلاتة وعشرين وجي لبسي"
    cues = [_cue(0, 3, "أولا"), _cue(10, 20, "ننتقل بقى لكيدي"), _cue(20, 22, "ثم")]
    calls = []

    def retry(start, end, variant):
        calls.append(variant)
        if variant == "plain":  # a loop: refused, so the second try is used
            return [_cue(start, end, "أي إجراء " * 10)]
        return [_cue(start - 1, start + 4, full), _cue(start + 4, end + 3, "ننتقل بقى لكيدي")]

    out, fixed, left = repair.repair(cues, retry)
    assert (fixed, left) == (1, 0) and calls == ["plain", "steady"]
    assert out[0].text == "أولا" and out[-1].text == "ثم"
    assert out[1].text == full and out[1].start == 10  # clamped inside the old cue
    assert all(c.start >= 10 and c.end <= 20 for c in out[1:-1])


def test_repair_leaves_what_it_cannot_fix_and_respects_the_limit():
    from sawtak import repair

    cues = [_cue(i * 20, i * 20 + 10, "قصير") for i in range(4)]
    out, fixed, left = repair.repair(cues, lambda *a: [], limit=2)
    assert out == cues and fixed == 0 and left == 4


def test_a_job_listens_again_where_whisper_skipped_words(tmp_path):
    import subprocess

    from sawtak.jobs import JobStore
    from sawtak.transcribe import Engines, add_media, run_job

    script = tmp_path / "whisper-cli"
    script.write_text(
        "#!" + __import__("sys").executable + "\n"
        "import sys\n"
        "a = sys.argv\n"
        "f = a[a.index('-f') + 1]\n"
        "out = a[a.index('-of') + 1] + '.srt'\n"
        "if f.endswith('repair.wav'):\n"
        "    assert '--prompt' not in a and '--vad' not in a\n"
        "    text = '1\\n00:00:00,000 --> 00:00:02,000\\nجي سي سي ستة عشر وإل في ام تلاتة\\n'\n"
        "else:\n"
        "    text = '1\\n00:00:00,000 --> 00:00:09,000\\nننتقل بقى\\n'\n"
        "open(out, 'w').write(text)\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    model = tmp_path / "ggml-large-v3-turbo.bin"
    model.write_text("fake")
    vad = tmp_path / "vad.bin"
    vad.write_text("fake")
    wav = tmp_path / "talk.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
         "-ar", "16000", "-ac", "1", str(wav)],
        check=True,
    )  # fmt: skip
    store = JobStore(tmp_path / "home")
    job_id = add_media(store, wav)
    run_job(store, job_id, Engines(script, model, vad, threads=2))
    job = store.get(job_id)
    assert job["status"] == "done", job.get("error")
    step = next(s for s in job["steps"] if s["key"] == "repair")
    assert step["status"] == "done" and "1 repaired" in step["note"]
    folder = store.dir(job_id)
    assert "جي سي سي" in (folder / "ar.auto.srt").read_text(encoding="utf-8")
    assert "ننتقل" in (folder / "ar.raw.first.srt").read_text(encoding="utf-8")
