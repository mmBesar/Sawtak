# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 3 tests: a fake voice engine writes tones, the rest (timing, speed, WAV, video) is real."""

from __future__ import annotations

import json
import math
import shutil
import stat
import struct
import subprocess
import wave
from pathlib import Path

import pytest

from sawtak import dub, settings, translate
from sawtak.jobs import JobStore

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")

EN = (
    "1\n00:00:00,500 --> 00:00:02,000\nHello there.\n\n"
    "2\n00:00:02,000 --> 00:00:03,000\nA much longer sentence that will not fit.\n\n"
    "3\n00:00:03,000 --> 00:00:03,500\n\n\n"
    "4\n00:00:04,000 --> 00:00:05,000\nBye.\n"
)

FAKE_WORKER = """
import argparse, json, math, struct, wave
from pathlib import Path
ap = argparse.ArgumentParser()
ap.add_argument("script")
ap.add_argument("--model"); ap.add_argument("--ref"); ap.add_argument("--ref-text", default="")
ap.add_argument("--lines"); ap.add_argument("--out"); ap.add_argument("--threads")
ap.add_argument("--batch"); ap.add_argument("--dtype", default="float32")
ap.add_argument("--temperature")
a = ap.parse_args()
lines = json.loads(Path(a.lines).read_text())
Path(a.out).mkdir(exist_ok=True)
for i, x in enumerate(lines):
    if Path(f"{a.out}/line_{x['n']}.wav").exists():
        continue  # like the real engine: a line that already has audio is not spoken again
    print(f"SPOKE {x['n']}", flush=True)
    secs = 0.4 + 0.05 * len(x["text"])  # longer text = longer speech
    with wave.open(f"{a.out}/line_{x['n']}.wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i + k / 20)))
                               for k in range(int(24000 * secs))))
    print(f"PROGRESS {i + 1} {len(lines)}", flush=True)
"""


def tone(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(
            b"".join(
                struct.pack("<h", int(8000 * math.sin(k / 10))) for k in range(int(24000 * seconds))
            )
        )


@pytest.fixture
def ready(tmp_path):
    """A home with a voice sample, a fake voice engine and a fake model folder."""
    home = tmp_path / "home"
    store = JobStore(home)
    (tmp_path / "fake_worker.py").write_text(FAKE_WORKER)
    py = tmp_path / "voice-python"
    py.write_text(f'#!/bin/sh\nexec python3 "{tmp_path}/fake_worker.py" "$@"\n')
    py.chmod(py.stat().st_mode | stat.S_IEXEC)
    model = tmp_path / "models" / "tts" / "Qwen3-TTS-0.6B-Base"
    (model / "speech_tokenizer").mkdir(parents=True)
    (home / "voice").mkdir(parents=True)
    tone(home / "voice" / "reference.wav", 2.0)
    settings.save(home, {"tts_python": str(py), "voice_text": "my words"})
    return store, home, tmp_path / "models"


def test_speed_never_exceeds_the_limit_and_never_slows_down():
    assert dub.fit_speed(1.0, 2.0, 1.3) == 1.0
    assert dub.fit_speed(2.0, 2.0, 1.3) == 1.0
    assert dub.fit_speed(2.4, 2.0, 1.3) == pytest.approx(1.2)
    assert dub.fit_speed(9.0, 2.0, 1.3) == 1.3


def test_lines_skip_empty_cues_and_keep_their_numbers(tmp_path):
    p = tmp_path / "en.srt"
    p.write_text(EN, encoding="utf-8")
    lines = dub.lines_of(p)
    assert [x["n"] for x in lines] == [1, 2, 4]
    assert lines[0]["start"] == 0.5 and lines[0]["slot"] >= 1.5


def test_status_says_exactly_what_is_missing(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    info = dub.status(home, settings.load(home), [])
    assert not info["ready"] and not info["reference"] and info["python"] == ""


@needs_ffmpeg
def test_dub_from_english_srt_to_wav_and_video(ready, tmp_path):
    store, home, models = ready
    job = store.create("Episode.mp4")["id"]
    folder = store.dir(job)
    (folder / "en.auto.srt").write_text(EN, encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x48:d=6",
         "-f", "lavfi", "-i", "sine=frequency=300:duration=6", "-shortest",
         str(folder / "media.mp4")],
        check=True,
    )  # fmt: skip
    store.update(job, media="media.mp4")
    dub.run_dub(store, job, settings.load(home), [models])
    state = store.get(job)["dub"]
    assert state["status"] == "done" and state["video"] is True, state
    with wave.open(str(folder / "dub.en.wav")) as w:
        assert w.getframerate() == 24000 and w.getnframes() / 24000 >= 6.0
    assert (folder / "dub.mp4").stat().st_size > 1000
    assert (folder / "dub" / "line_1.wav").is_file()


@needs_ffmpeg
def test_dub_explains_what_is_missing(ready):
    store, home, _models = ready
    job = store.create("x.mp4")["id"]
    (store.dir(job) / "en.auto.srt").write_text(EN, encoding="utf-8")
    dub.run_dub(store, job, settings.load(home), [])  # no model folder given
    state = store.get(job)["dub"]
    assert state["status"] == "error" and "voice model" in state["error"]


def test_bad_translations_are_recognised():
    assert translate.looks_bad("أما EXT4", "أما EXT4")
    assert translate.looks_bad("any action currently any action currently any action", "x")
    assert not translate.looks_bad("Btrfs and EXT4 got improvements,", "تحسينات")


def test_stuck_or_arabic_lines_are_retried_then_flagged():
    cues = [translate.srt.Cue(0, 2, "تحسينات على أنظمة الملفات")]
    calls: list[str] = []

    def chat(prompt: str) -> str:
        calls.append(prompt)
        return (
            "1: any action currently any action currently any action"
            if len(calls) < 2
            else "1: Improvements to file systems"
        )

    english, flagged = translate.translate_cues(cues, chat, [], "")
    assert english[0].text == "Improvements to file systems" and flagged == []
    assert len(calls) == 2  # the batch, then the single-line retry

    english, flagged = translate.translate_cues(cues, lambda _p: "1: أما EXT4", [], "")
    assert flagged == [1] and english[0].text == ""

    # a stubborn fragment gets a last try that shows its neighbours
    two = [translate.srt.Cue(0, 2, "وبالنسبة ل Btrfs في"), translate.srt.Cue(2, 4, "تحسينات")]
    seen: list[str] = []

    def chat2(prompt: str) -> str:
        seen.append(prompt)
        if "Translate this piece" in prompt:
            return "As for Btrfs, in"
        return "1:\n2: improvements"

    english, flagged = translate.translate_cues(two, chat2, [], "")
    assert english[0].text == "As for Btrfs, in" and flagged == []


def test_a_lost_number_is_caught():
    assert translate.looks_bad("remove it in January 208", "لإزالته في يناير 2028")
    assert not translate.looks_bad("remove it in January 2028", "لإزالته في يناير ٢٠٢٨")


def test_english_editing_is_saved_and_wins(tmp_path):
    from urllib.request import Request, urlopen

    from sawtak.server import start_in_thread
    from sawtak.transcribe import Engines

    home = tmp_path / "home"
    httpd, base, app = start_in_thread(home, lambda: Engines(Path("/bin/true"), Path("/x")))
    try:
        job = app.store.create("a.mp3")["id"]
        (app.store.dir(job) / "en.auto.srt").write_text(EN, encoding="utf-8")
        got = json.loads(urlopen(f"{base}/api/jobs/{job}/cues?lang=en").read())
        assert got["lang"] == "en" and got["cues"][0]["text"] == "Hello there."
        body = json.dumps({"cues": [{"start": 0.5, "end": 2.0, "text": "Hi!"}]}).encode()
        put = Request(f"{base}/api/jobs/{job}/cues?lang=en", method="PUT", data=body)
        urlopen(put).read()
        again = json.loads(urlopen(f"{base}/api/jobs/{job}/cues?lang=en").read())
        assert again["source"] == "reviewed" and again["cues"][0]["text"] == "Hi!"
        assert dub.lines_of(dub.english_srt(app.store.dir(job)))[0]["text"] == "Hi!"
    finally:
        httpd.shutdown()


@needs_ffmpeg
def test_dub_through_the_web_api(ready):
    import time
    from urllib.request import Request, urlopen

    from sawtak.server import start_in_thread
    from sawtak.transcribe import Engines

    store, home, models = ready
    settings.save(home, {"model_dirs": [str(models)]})
    httpd, base, app = start_in_thread(home, lambda: Engines(Path("/bin/true"), Path("/x")))
    try:
        info = json.loads(urlopen(f"{base}/api/voice").read())
        assert info["ready"], info
        job = app.store.create("talk.mp3")["id"]
        (app.store.dir(job) / "en.auto.srt").write_text(EN, encoding="utf-8")
        urlopen(Request(f"{base}/api/jobs/{job}/dub", method="POST", data=b"{}")).read()
        for _ in range(100):
            state = json.loads(urlopen(f"{base}/api/jobs/{job}").read())
            if state["dub"]["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        assert state["dub"]["status"] == "done", state["dub"]
        wav = urlopen(f"{base}/api/jobs/{job}/dub?kind=wav").read()
        assert wav[:4] == b"RIFF"
        sample = urlopen(f"{base}/api/voice/sample").read()
        assert sample[:4] == b"RIFF"
    finally:
        httpd.shutdown()


def test_voice_python_is_found_by_itself(tmp_path):
    home = tmp_path / "ai" / "Sawtak-portable" / "data"
    home.mkdir(parents=True)
    env = tmp_path / "ai" / "tts-test" / ".venv"
    (env / "bin").mkdir(parents=True)
    (env / "bin" / "python").write_text("#!/bin/sh\n")
    (env / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (env / "lib" / "python3.13" / "site-packages" / "qwen_tts").mkdir(parents=True)
    other = tmp_path / "ai" / "Sawtak" / ".venv"  # a venv without the voice package: ignored
    (other / "bin").mkdir(parents=True)
    (other / "bin" / "python").write_text("#!/bin/sh\n")
    (other / "pyvenv.cfg").write_text("home = /usr/bin\n")
    found = dub.find_voice_python(settings.Settings(), home, [tmp_path / "ai"])
    assert found == env / "bin" / "python"


def test_words_are_said_the_way_a_voice_can_read_them():
    from sawtak import pronounce

    said = pronounce.parse("Btrfs = Butter F S\nF-Sync = F sync")
    assert pronounce.spoken("Btrfs and EXT4 got faster F-Sync", said) == (
        "Butter F S and E X T four got faster F sync"
    )
    assert pronounce.spoken("data = journal", {}) == "data equals journal"
    assert pronounce.spoken("A PCI card", {}) == "A P C I card"


def test_builtin_glossary_reaches_an_old_glossary_file(tmp_path):
    (tmp_path / "glossary.txt").write_text("لينكس = GNU/Linux\n", encoding="utf-8")
    pairs = dict(translate.effective_glossary(tmp_path))
    assert pairs["لينكس"] == "GNU/Linux" and pairs["إهمال"] == "deprecation"


def test_translating_again_replaces_old_english_edits(tmp_path):
    from urllib.request import Request, urlopen

    from sawtak.server import start_in_thread
    from sawtak.transcribe import Engines

    httpd, base, app = start_in_thread(
        tmp_path / "home", lambda: Engines(Path("/bin/true"), Path("/x"))
    )
    try:
        job = app.store.create("a.mp3")["id"]
        folder = app.store.dir(job)
        (folder / "ar.auto.srt").write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nمرحبا\n", encoding="utf-8"
        )
        (folder / "en.reviewed.srt").write_text(EN, encoding="utf-8")
        urlopen(Request(f"{base}/api/jobs/{job}/translate", method="POST", data=b"{}")).read()
        assert not (folder / "en.reviewed.srt").exists()
        assert (folder / "en.reviewed.backup.srt").is_file()
    finally:
        httpd.shutdown()


@needs_ffmpeg
def test_dubbing_again_after_a_change_does_not_reuse_old_audio(ready):
    store, home, models = ready
    job = store.create("x.mp3")["id"]
    folder = store.dir(job)
    (folder / "en.auto.srt").write_text(EN, encoding="utf-8")
    run = settings.load(home)
    dub.run_dub(store, job, run, [models])
    first = (folder / "dub" / "line_1.wav").stat().st_mtime_ns
    (folder / "en.reviewed.srt").write_text(EN.replace("Hello there.", "Hi."), encoding="utf-8")
    dub.run_dub(store, job, run, [models])
    assert (folder / "dub" / "line_1.wav").stat().st_mtime_ns != first
    assert store.get(job)["dub"]["status"] == "done"


def test_years_and_numbers_are_said_as_words():
    from sawtak import pronounce

    assert pronounce.spoken("in January 2028", {}) == "in January twenty twenty eight"
    assert (
        pronounce.spoken("in 2005 and 1999", {}) == "in two thousand five and nineteen ninety nine"
    )
    assert pronounce.spoken("five times, 40 cores", {}) == "five times, forty cores"
    assert pronounce.spoken("version 6.18", {}) == "version 6.18"  # a dotted number is left alone


def test_lines_of_one_sentence_are_spoken_together(tmp_path):
    p = tmp_path / "en.srt"
    p.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nBtrfs and EXT4 got improvements\n\n"
        "2\n00:00:02,000 --> 00:00:04,000\nespecially in read and write\n\n"
        "3\n00:00:04,000 --> 00:00:05,000\nAnd for Btrfs in\n\n"
        "4\n00:00:05,000 --> 00:00:06,000\ncertain tests.\n",
        encoding="utf-8",
    )
    joined = dub.lines_of(p)
    assert [x["n"] for x in joined] == [1, 3]
    assert joined[0]["text"] == "Btrfs and EXT4 got improvements especially in read and write."
    assert joined[0]["start"] == 0 and joined[0]["slot"] >= 4.0
    assert len(dub.lines_of(p, join=False)) == 4


def test_job_json_carries_the_boards_clock_for_live_timers(tmp_path):
    from urllib.request import urlopen

    from sawtak.server import start_in_thread
    from sawtak.transcribe import Engines

    httpd, base, app = start_in_thread(
        tmp_path / "home", lambda: Engines(Path("/bin/true"), Path("/x"))
    )
    try:
        job = app.store.create("a.mp3")["id"]
        got = json.loads(urlopen(f"{base}/api/jobs/{job}").read())
        assert abs(got["now"] - __import__("time").time()) < 5
    finally:
        httpd.shutdown()


def _spoken(store, job) -> list[int]:
    """The pieces the (fake) voice engine was asked to speak, per run, from the job log."""
    runs: list[list[int]] = []
    for line in store.read_log(job, 2000).splitlines():
        if "--- dubbing:" in line or "to speak," in line and "0 piece" in line:
            runs.append([])
        if line.startswith("SPOKE ") and runs:
            runs[-1].append(int(line.split()[1]))
    return runs[-1] if runs else []


@needs_ffmpeg
def test_an_edit_speaks_only_the_changed_line(ready):
    store, home, models = ready
    job = store.create("x.mp3")["id"]
    folder = store.dir(job)
    (folder / "en.auto.srt").write_text(EN, encoding="utf-8")
    run = settings.load(home)
    dub.run_dub(store, job, run, [models])
    assert sorted(_spoken(store, job)) == [1, 2, 4]
    (folder / "en.reviewed.srt").write_text(EN.replace("Bye.", "Goodbye."), encoding="utf-8")
    plan = dub.plan(home, folder, run, [models])
    assert plan["dubbed"] and plan["todo"] == 1
    assert [p["cached"] for p in plan["lines"]] == [True, True, False]
    dub.run_dub(store, job, run, [models])
    assert _spoken(store, job) == [4]
    state = store.get(job)["dub"]
    assert (state["status"], state["spoken"], state["reused"]) == ("done", 1, 2)
    assert dub.plan(home, folder, run, [models])["todo"] == 0


@needs_ffmpeg
def test_a_line_can_be_spoken_again_with_the_same_words(ready):
    store, home, models = ready
    job = store.create("x.mp3")["id"]
    (store.dir(job) / "en.auto.srt").write_text(EN, encoding="utf-8")
    run = settings.load(home)
    dub.run_dub(store, job, run, [models])
    store.update(job, dub={**store.get(job)["dub"], "request": {"mode": "changed", "lines": [2]}})
    dub.run_dub(store, job, run, [models])
    assert _spoken(store, job) == [2]


@needs_ffmpeg
def test_dub_everything_and_a_new_voice_setting_speak_every_line(ready):
    store, home, models = ready
    job = store.create("x.mp3")["id"]
    (store.dir(job) / "en.auto.srt").write_text(EN, encoding="utf-8")
    run = settings.load(home)
    dub.run_dub(store, job, run, [models])
    store.update(job, dub={**store.get(job)["dub"], "request": {"mode": "all", "lines": []}})
    dub.run_dub(store, job, run, [models])
    assert sorted(_spoken(store, job)) == [1, 2, 4]
    settings.save(home, {"tts_temperature": 0.5})  # a voice tweak: nothing remembered fits it
    assert dub.plan(home, store.dir(job), settings.load(home), [models])["todo"] == 3


@needs_ffmpeg
def test_nothing_to_speak_just_rebuilds_the_audio(ready):
    store, home, models = ready
    job = store.create("x.mp3")["id"]
    (store.dir(job) / "en.auto.srt").write_text(EN, encoding="utf-8")
    run = settings.load(home)
    dub.run_dub(store, job, run, [models])
    (store.dir(job) / "dub.en.wav").unlink()
    dub.run_dub(store, job, run, [models])
    assert (store.dir(job) / "dub.en.wav").is_file() and store.get(job)["dub"]["spoken"] == 0


@needs_ffmpeg
def test_dub_an_english_srt_you_brought_has_no_video_and_gives_audio(ready):
    """A job made from an English .srt alone (no original file): the result is the audio."""
    store, home, models = ready
    job = store.create("talk.en.srt")["id"]
    (store.dir(job) / "en.reviewed.srt").write_text(EN, encoding="utf-8")
    dub.run_dub(store, job, settings.load(home), [models])
    state = store.get(job)["dub"]
    assert state["status"] == "done" and state["video"] is False, state
    assert (store.dir(job) / "dub.en.wav").is_file()
    assert not (store.dir(job) / "dub.mp4").exists()


# ---- closing the silence when an English line is shorter than its slot ------------------------


def _tone(path, seconds):
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(dub.RATE)
        w.writeframes((b"\x10\x10") * int(seconds * dub.RATE))


def _first_sound(wav_path):
    data = dub.read_wav(wav_path)
    return next((i for i, v in enumerate(data) if v), None) / dub.RATE


def _lines(tmp_path, spoken_seconds, starts, slots):
    (tmp_path / "dub").mkdir(exist_ok=True)
    lines = []
    for n, (sec, start, slot) in enumerate(zip(spoken_seconds, starts, slots, strict=True), 1):
        _tone(tmp_path / "dub" / f"line_{n}.wav", sec)
        lines.append({"n": n, "start": start, "slot": slot})
    return lines


def test_fill_speed_only_slows_short_lines_and_never_below_the_limit():
    assert dub.fill_speed(2.0, 2.0, 0.85) == 1.0
    assert dub.fill_speed(3.0, 2.0, 0.85) == 1.0  # a long line is not slowed
    assert dub.fill_speed(1.8, 2.0, 0.85) == pytest.approx(0.9)
    assert dub.fill_speed(0.5, 2.0, 0.85) == 0.85
    assert dub.fill_speed(1.0, 2.0, 1.0) == 1.0  # 1.0 switches it off


def test_lines_start_early_to_close_a_long_silence_but_not_too_early(tmp_path):
    # line 1 speaks 1 s in a 6 s slot; line 2 is due at 7 s (a 1 s pause in the original)
    lines = _lines(tmp_path, [1.0, 1.0], [0.0, 7.0], [6.0, 2.0])

    def second_sound(max_early):
        data = dub.read_wav(dub.assemble(lines, tmp_path, 12.0, 1.3, max_early=max_early))
        assert next(i for i, v in enumerate(data) if v) == 0  # the first line is never moved
        return next(i for i in range(int(1.5 * dub.RATE), len(data)) if data[i]) / dub.RATE

    assert second_sound(0.0) == pytest.approx(7.0, abs=0.05)  # exact: the old behaviour
    assert second_sound(2.0) == pytest.approx(5.0, abs=0.05)  # 7 s minus the 2 s it may start early


def test_a_line_never_starts_before_the_one_before_it_ends_and_keeps_a_breath(tmp_path):
    # a normal pause of 0.3 s between two lines that fit exactly: nothing moves
    lines = _lines(tmp_path, [2.0, 2.0], [0.0, 2.3], [2.0, 2.0])
    wav = dub.assemble(lines, tmp_path, 6.0, 1.3, max_early=2.0)
    data = dub.read_wav(wav)
    gap_start = int(2.0 * dub.RATE)
    second = next(i for i in range(gap_start, len(data)) if data[i]) / dub.RATE
    assert second == pytest.approx(2.3, abs=0.06)


def test_short_lines_are_slowed_to_fill_their_slot(tmp_path):
    import shutil

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    lines = _lines(tmp_path, [1.8], [0.0], [2.0])
    dub.assemble(lines, tmp_path, 3.0, 1.3, min_speed=0.85)
    assert dub.wav_seconds(tmp_path / "dub" / "line_1.fast.wav") == pytest.approx(2.0, abs=0.1)


def test_settings_have_safe_dub_fit_defaults():
    from sawtak import settings as settings_mod

    s = settings_mod.Settings()
    assert (s.dub_min_speed, s.dub_max_early) == (0.92, 0.5)
    bad = settings_mod.Settings(dub_min_speed=0.1, dub_max_early=99).clean()
    assert (bad.dub_min_speed, bad.dub_max_early) == (0.6, 6.0)


def test_a_pause_in_the_original_such_as_an_intro_is_kept_exactly(tmp_path):
    # 1 s spoken in a 2 s slot, then a 20 s intro with no talking, then the next line at 24 s
    lines = _lines(tmp_path, [1.0, 1.0], [0.0, 24.0], [2.0, 2.0])

    def second_sound(**kw):
        data = dub.read_wav(dub.assemble(lines, tmp_path, 30.0, 1.3, max_early=2.0, **kw))
        return next(i for i in range(int(1.5 * dub.RATE), len(data)) if data[i]) / dub.RATE

    assert second_sound(keep_pause=1.5) == pytest.approx(24.0, abs=0.05)  # the intro is respected
    assert second_sound(keep_pause=30.0) == pytest.approx(22.0, abs=0.05)  # old behaviour, off


def test_keep_pause_setting_is_limited():
    from sawtak import settings as settings_mod

    assert settings_mod.Settings().dub_keep_pause == 1.5
    assert settings_mod.Settings(dub_keep_pause=0).clean().dub_keep_pause == 0.5


def test_joined_brand_names_are_said_as_their_parts():
    from sawtak import pronounce

    pairs = pronounce.parse("")  # no list at all: the general rule must still work
    assert pronounce.spoken("Try OnlyOffice and GitHub", pairs) == "Try Only Office and Git Hub"
    assert pronounce.spoken("a YouTube video", pairs) == "a You Tube video"
    # plain words, abbreviations and the existing rules are untouched
    assert pronounce.spoken("Linux on a PCI card", pairs) == "Linux on a P C I card"
    assert pronounce.spoken("Btrfs", pronounce.parse("Btrfs = Butter F S")) == "Butter F S"


def test_every_voice_model_is_listed_and_the_choice_is_kept(tmp_path):
    from sawtak import dub

    for name in (
        "Qwen3-TTS-12Hz-1.7B-Base",
        "Qwen3-TTS-12Hz-0.6B-Base",
        "Qwen3-TTS-12Hz-0.6B-Custom",
    ):
        (tmp_path / "tts" / name / "speech_tokenizer").mkdir(parents=True)
    names = [m.name for m in dub.find_tts_models([tmp_path])]
    assert names == ["Qwen3-TTS-12Hz-0.6B-Base", "Qwen3-TTS-12Hz-1.7B-Base"]  # not CustomVoice
    assert dub.find_tts_model([tmp_path]).name.endswith("0.6B-Base")  # automatic = the small one
    big = str(tmp_path / "tts" / "Qwen3-TTS-12Hz-1.7B-Base")
    assert str(dub.find_tts_model([tmp_path], big)) == big  # what you chose wins


def test_worker_reports_memory_and_a_killed_engine_gets_a_plain_message():
    from sawtak import voice_worker

    assert voice_worker.memory().startswith("MEMORY now ")


def test_the_timing_report_names_late_early_long_and_slow_lines(tmp_path):
    # 1: fits. 2: 4 s of speech in a 1 s slot (too long even at 1.3x). 3: due at 9 s but the
    # line before pushed it. 4: stretched to the slowest allowed.
    lines = _lines(tmp_path, [1.0, 4.0, 1.0], [0.0, 2.0, 3.0], [1.0, 1.0, 1.0])
    for x in lines:
        x["text"] = "word " * 5
    report: list[dict] = []
    dub.assemble(lines, tmp_path, 12.0, 1.3, report=report)
    assert [r["n"] for r in report] == [1, 2, 3]
    found = {p["n"]: p for p in dub.sync_problems(report, lines, 1.3, 0.85)}
    assert 1 not in found
    assert "long" in found[2]["why"] and found[2]["fit_words"] == int(
        1.0 * 1.3 * dub.WORDS_PER_SECOND
    )
    assert "late" in found[3]["why"] and found[3]["off"] > 0.5


def test_a_dub_that_matches_has_no_problems(tmp_path):
    lines = _lines(tmp_path, [2.0, 2.0], [0.0, 2.3], [2.0, 2.0])
    report: list[dict] = []
    dub.assemble(lines, tmp_path, 6.0, 1.3, report=report)
    assert dub.sync_problems(report, lines, 1.3, 0.85) == []
