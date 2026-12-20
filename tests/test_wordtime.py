# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subtitle times from per-word times."""

from __future__ import annotations

import json

from sawtak import wordtime


def _seg(a, b, text, times):
    toks = [{"text": " w", "t_dtw": int(t * 100), "offsets": {"from": 0, "to": 0}} for t in times]
    toks.insert(0, {"text": "[_BEG_]", "t_dtw": -1, "offsets": {"from": 0, "to": 0}})
    return {"offsets": {"from": int(a * 1000), "to": int(b * 1000)}, "text": text, "tokens": toks}


def _write(tmp_path, segs):
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"transcription": segs}), encoding="utf-8")
    return path


def test_the_greeting_after_a_jingle_starts_at_its_first_word(tmp_path):
    # Whisper started the greeting right where the teaser ended (25.7); the words are at 30.18.
    path = _write(tmp_path, [
        _seg(23.2, 25.72, "والكثير من أخبار لينكس", [23.8, 24.6, 25.3, 25.7]),
        _seg(25.72, 31.8, "السلام عليكم", [30.18, 30.9, 31.64]),
    ])  # fmt: skip
    first, greeting = wordtime.cues_from_json(path)
    assert first.end <= 26.4  # not held over the jingle
    assert 30.0 <= greeting.start <= 30.18
    assert greeting.end <= 31.8


def test_a_sentence_ends_with_its_last_word_not_with_the_gap(tmp_path):
    path = _write(tmp_path, [
        _seg(0.0, 8.4, "a b c", [0.26, 1.0, 3.3]),
        _seg(8.4, 12.0, "d e", [8.94, 9.5]),
    ])  # fmt: skip
    one, two = wordtime.cues_from_json(path)
    assert one.start == 0.16 and 3.45 <= one.end <= 3.9
    assert two.start < 8.9


def test_untrustworthy_word_times_keep_the_sentence_times(tmp_path):
    path = _write(tmp_path, [_seg(10.0, 14.0, "a b", [2.0, 3.0]), _seg(14.0, 16.0, "c", [])])
    one, two = wordtime.cues_from_json(path)
    assert (one.start, one.end) == (10.0, 14.0)
    assert (two.start, two.end) == (14.0, 16.0)


def test_cues_never_overlap_and_empty_sentences_are_dropped(tmp_path):
    path = _write(tmp_path, [
        _seg(0.0, 3.0, "a", [0.5, 2.9]),
        _seg(3.0, 4.0, "  ", []),
        _seg(2.9, 6.0, "b", [3.0, 5.0]),
    ])  # fmt: skip
    cues = wordtime.cues_from_json(path)
    assert len(cues) == 2
    assert all(a.end <= b.start + 1e-6 for a, b in zip(cues, cues[1:], strict=False))


def test_preset_for_model_names():
    assert wordtime.preset_for("ggml-large-v3-turbo-q8_0.bin") == "large.v3.turbo"
    assert wordtime.preset_for("ggml-large-v3.bin") == "large.v3"
    assert wordtime.preset_for("ggml-medium.en.bin") == "medium.en"
    assert wordtime.preset_for("ggml-small.bin") == "small"
    assert wordtime.preset_for("QwenCleo-ASR.gguf") is None


# --- the whole stage with a fake whisper-cli ---------------------------------------------

import stat  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

from sawtak import settings as settings_mod  # noqa: E402
from sawtak.jobs import JobStore  # noqa: E402
from sawtak.transcribe import Engines, add_media, run_job  # noqa: E402


def _fake(tmp_path, knows_dtw):
    seg = _seg(2.0, 3.5, "مرحبا بكم", [2.4, 3.0])
    body = (
        f"#!{sys.executable}\nimport sys, json\na = sys.argv\n"
        + ("if '-h' in a:\n    print('  --dtw MODEL')\n    sys.exit(0)\n" if knows_dtw
           else "if '-h' in a:\n    print('usage')\n    sys.exit(0)\n")
        + "of = a[a.index('-of') + 1]\n"
        "open(of + '.srt', 'w').write('1\\n00:00:00,000 --> 00:00:03,500\\n مرحبا بكم\\n')\n"
        f"if '--dtw' in a:\n"
        f"    json.dump({{'transcription': [{seg!r}]}}, open(of + '.json', 'w'))\n"
        "open(of + '.args', 'w').write(' '.join(a))\n"
    )  # fmt: skip
    path = tmp_path / "whisper-cli"
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _run(tmp_path, knows_dtw, timing="words"):
    model = tmp_path / "ggml-large-v3-turbo.bin"
    model.write_text("x")
    vad = tmp_path / "vad.bin"
    vad.write_text("x")
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", "-ar", "16000",
                    str(wav)], check=True)  # fmt: skip
    home = tmp_path / "home"
    store = JobStore(home)
    settings_mod.save(home, {"timing": timing, "auto_delete_audio": False})
    job = add_media(store, wav)
    run_job(store, job, Engines(_fake(tmp_path, knows_dtw), model, vad, threads=2), preview=False)
    folder = store.dir(job)
    return store.get(job), (folder / "ar.auto.srt").read_text(encoding="utf-8"), folder


def test_the_stage_times_subtitles_from_the_words_and_turns_the_filter_off(tmp_path):
    state, text, folder = _run(tmp_path, knows_dtw=True)
    assert state["status"] == "done", state.get("error")
    assert "00:00:02,300 -->" in text  # first word 2.4 s minus the lead, not Whisper's 0.0
    args = (folder / "ar.raw.args").read_text()
    assert "--dtw large.v3.turbo" in args and "--vad" not in args and "-nfa" in args
    assert state["models"]["timing"] == "words"


def test_an_old_whisper_without_dtw_falls_back_to_the_classic_way(tmp_path):
    state, text, folder = _run(tmp_path, knows_dtw=False)
    assert state["status"] == "done", state.get("error")
    assert "--vad" in (folder / "ar.raw.args").read_text()
    assert state["models"]["timing"] == "classic"


def test_classic_can_be_chosen(tmp_path):
    state, _, folder = _run(tmp_path, knows_dtw=True, timing="classic")
    assert "--dtw" not in (folder / "ar.raw.args").read_text()
    assert state["models"]["timing"] == "classic"


def _words_seg(a, b, text, starts):
    toks = [{"text": "[_BEG_]", "t_dtw": -1}]
    for i, (w, t) in enumerate(zip(text.split(), starts, strict=True)):
        toks.append({"text": ("" if i == 0 else " ") + w, "t_dtw": int(t * 100)})
    return {
        "offsets": {"from": int(a * 1000), "to": int(b * 1000)},
        "text": " " + text,
        "tokens": toks,
    }


def test_the_start_of_every_word_is_kept_when_the_words_match_the_text(tmp_path):
    path = _write(tmp_path, [_words_seg(1.0, 3.0, "one two three", [1.2, 1.9, 2.5])])
    cues, starts = wordtime.cues_with_words(path)
    assert len(cues) == 1 and starts == [[1.2, 1.9, 2.5]]


def test_word_times_are_dropped_when_the_tokens_do_not_spell_the_text(tmp_path):
    seg = _words_seg(1.0, 3.0, "one two three", [1.2, 1.9, 2.5])
    seg["tokens"][2]["text"] = " tw"  # a token that is not the word of the text
    cues, starts = wordtime.cues_with_words(_write(tmp_path, [seg]))
    assert len(cues) == 1 and starts == [None]  # the sentence keeps its times, no word times
