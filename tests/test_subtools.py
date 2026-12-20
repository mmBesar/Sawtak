# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import of subtitle files made elsewhere, and saving edited lines."""

from __future__ import annotations

import json
import urllib.request

import pytest

from sawtak import srt, subsplit
from sawtak.jobs import JobStore
from sawtak.server import start_in_thread


def test_decode_reads_utf8_bom_and_old_arabic_encoding():
    text = "1\n00:00:01,000 --> 00:00:02,000\nمرحبا بكم\n"
    assert "مرحبا" in srt.decode(text.encode("utf-8-sig"))
    assert "مرحبا" in srt.decode(text.encode("cp1256"))  # what older Arabic editors save


def test_clean_import_removes_styling_fixes_times_and_orders_lines():
    text = (
        "2\r\n00:00:05,000 --> 00:00:04,000\r\n<i>Second</i> line\r\n\r\n"
        "1\r\n00:00:01,000 --> 00:00:03,000 X1:100\r\n{\\an8}<font color=red>First</font>\r\n\r\n"
        "3\r\n00:00:07,000 --> 00:00:08,000\r\n<b></b>\r\n"
    )
    cues = srt.clean_import(text)
    assert [c.text for c in cues] == ["First", "Second line"]  # tags gone, empty line dropped
    assert cues[0].start == 1.0 and cues[1].end > cues[1].start  # an end before the start is fixed


def test_clean_import_refuses_a_file_with_no_subtitles():
    with pytest.raises(ValueError):
        srt.clean_import("this is not an srt file")


def _call(base, path, method="GET", body=None):
    req = urllib.request.Request(base + path, data=body, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


@pytest.fixture
def served(tmp_path):
    from sawtak.transcribe import Engines

    store = JobStore(tmp_path)
    job = store.create("a.mp3")["id"]
    folder = store.dir(job)
    cues = [srt.Cue(0, 2, "واحد"), srt.Cue(2, 4, "اثنان")]
    (folder / "ar.auto.srt").write_text(srt.format(cues), encoding="utf-8")
    server, base, _ = start_in_thread(tmp_path, lambda: Engines(tmp_path / "none"))
    yield base, store, job, folder
    server.shutdown()


def test_import_replaces_the_lines_and_keeps_a_backup(served):
    base, store, job, folder = served
    (folder / "ar.reviewed.srt").write_text(srt.format([srt.Cue(0, 1, "قديم")]), encoding="utf-8")
    new = "1\n00:00:00,500 --> 00:00:02,000\nجديد\n\n2\n00:00:03,000 --> 00:00:04,000\nآخر\n"
    status, body = _call(base, f"/api/jobs/{job}/importsrt?lang=ar", "POST", new.encode())
    assert status == 200 and json.loads(body)["lines"] == 2
    assert "جديد" in (folder / "ar.reviewed.srt").read_text(encoding="utf-8")
    assert "قديم" in (folder / "ar.reviewed.backup.srt").read_text(encoding="utf-8")


def test_importing_english_makes_stage_two_done(served):
    base, store, job, folder = served
    text = "1\n00:00:00,000 --> 00:00:02,000\nHello there\n"
    status, _ = _call(base, f"/api/jobs/{job}/importsrt?lang=en", "POST", text.encode())
    assert status == 200
    assert store.get(job)["en"]["status"] == "done"
    status, body = _call(base, f"/api/jobs/{job}/cues?lang=en")
    assert json.loads(body)["cues"][0]["text"] == "Hello there"


def test_a_bad_file_is_refused_clearly_and_nothing_changes(served):
    base, store, job, folder = served
    status, body = _call(base, f"/api/jobs/{job}/importsrt?lang=ar", "POST", b"nonsense")
    assert status == 400 and "cannot read" in json.loads(body)["error"]
    assert not (folder / "ar.reviewed.srt").exists()


def test_saving_puts_lines_in_time_order_and_drops_empty_ones(served):
    base, store, job, folder = served
    data = {"cues": [{"start": 5, "end": 6, "text": "b"}, {"start": 1, "end": 2, "text": "a"},
                     {"start": 3, "end": 4, "text": "  "}]}  # fmt: skip
    body = json.dumps(data).encode()
    status, _ = _call(base, f"/api/jobs/{job}/cues?lang=ar", "PUT", body)
    assert status == 200
    saved = srt.parse((folder / "ar.reviewed.srt").read_text(encoding="utf-8"))
    assert [c.text for c in saved] == ["a", "b"]


# --- possible missing speech ----------------------------------------------------------------

import subprocess  # noqa: E402

from sawtak import loudness, wordtime  # noqa: E402


@pytest.fixture
def tone_silence_tone(tmp_path):
    path = tmp_path / "t.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=3", "-f", "lavfi",
         "-i", "anullsrc=r=16000:cl=mono:d=3", "-f", "lavfi", "-i", "sine=f=300:d=3",
         "-filter_complex",
         "[0][1][2]concat=n=3:v=0:a=1,aformat=sample_rates=16000:channel_layouts=mono",
         str(path)],
        check=True,
    )  # fmt: skip
    return path


def test_loudness_sees_sound_and_silence(tone_silence_tone):
    db = loudness.measure(tone_silence_tone)
    assert 34 <= len(db) <= 38  # nine seconds, a quarter second each
    assert db[2] > -40 and db[16] < -80 and db[30] > -40  # tone, silence, tone


def test_loudness_is_measured_once_and_cached(tmp_path, tone_silence_tone, monkeypatch):
    first = loudness.for_job(tmp_path, tone_silence_tone)
    monkeypatch.setattr(loudness, "measure", lambda *a, **k: pytest.fail("measured again"))
    assert loudness.for_job(tmp_path, tone_silence_tone)["db"] == first["db"]


def test_the_levels_route_needs_the_original(served):
    base, store, job, folder = served
    status, body = _call(base, f"/api/jobs/{job}/levels")
    assert status == 404 and "original" in json.loads(body)["error"]


def test_unsure_lines_are_marked_until_you_edit_them(tmp_path):
    sure = json.dumps([[0, 2, 0.9], [2, 4, 0.3]])
    (tmp_path / "ar.conf.json").write_text(sure, encoding="utf-8")
    cues = [srt.Cue(0, 2, "واضح"), srt.Cue(2, 4, "مشكوك")]
    (tmp_path / "ar.auto.srt").write_text(srt.format(cues), encoding="utf-8")
    assert wordtime.weak_lines(tmp_path, cues) == {2: 0.3}
    edited = [cues[0], srt.Cue(2, 4, "صُحّح")]
    assert wordtime.weak_lines(tmp_path, edited) == {}  # your fix clears the mark


def test_confidences_from_whisper_json(tmp_path):
    tokens = [{"text": "[_BEG_]", "p": 1.0}, {"text": "a", "p": 0.4}, {"text": "b", "p": 0.6}]
    seg = {"offsets": {"from": 0, "to": 2000}, "text": "a", "tokens": tokens}
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"transcription": [seg]}), encoding="utf-8")
    assert wordtime.confidences(path) == [[0.0, 2.0, 0.5]]


# --- subtitle files that you bring: Arabic goes to translation, English goes to the dub -------


def _upload(base, name, body):
    req = urllib.request.Request(base + f"/api/jobs?name={name}", data=body, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_an_english_srt_goes_straight_to_the_dub(served):
    base, store, job, folder = served
    english = (
        "1\n00:00:00,000 --> 00:00:02,000\nHello everyone\n\n"
        "2\n00:00:02,000 --> 00:00:04,000\nWelcome\n"
    )
    made = _upload(base, "talk.en.srt", english.encode())
    assert made["source"] == "srt-en" and made["en"]["status"] == "done"
    assert (store.dir(made["id"]) / "en.reviewed.srt").is_file()
    assert not (store.dir(made["id"]) / "ar.reviewed.srt").exists()


def test_an_arabic_srt_goes_to_translation_even_from_an_old_arabic_editor(served):
    base, store, job, folder = served
    arabic = "1\n00:00:00,000 --> 00:00:02,000\nمرحبا بالجميع\n"
    made = _upload(base, "talk.srt", arabic.encode("cp1256"))
    assert made["source"] == "srt" and made["status"] == "done"
    saved = (store.dir(made["id"]) / "ar.reviewed.srt").read_text(encoding="utf-8")
    assert "مرحبا" in saved


def test_language_detection():
    assert srt.is_arabic([srt.Cue(0, 1, "مرحبا Linux")])
    assert not srt.is_arabic([srt.Cue(0, 1, "Hello and مرحبا welcome everyone")])


def test_youtube_sbv_files_are_read_like_srt():
    sbv = "\ufeff0:00:00.399,0:00:02.159\nإصدار جديد\nمن توزيعة\n\n1:02:03.100,1:02:05.000\nآخر\n"
    cues = srt.parse(sbv.lstrip("\ufeff"))
    assert [(c.start, c.end, c.text) for c in cues] == [
        (0.399, 2.159, "إصدار جديد من توزيعة"),
        (3723.1, 3725.0, "آخر"),
    ]
    assert len(srt.clean_import(sbv.lstrip("\ufeff"))) == 2


# ---- two lines per block -----------------------------------------------------------


def test_wrap_lays_out_balanced_lines_and_keeps_short_text_on_one():
    from sawtak import subsplit

    assert subsplit.wrap("جملة قصيرة", 42, 2) == "جملة قصيرة"
    text = "هذا نص طويل جدا يحتاج إلى سطرين، لأن السطر الواحد لا يكفي لعرضه كاملا للمشاهد"
    out = subsplit.wrap(text, 42, 2)
    first, second = out.split("\n")
    assert "،" in first  # cut right after the comma
    assert abs(len(first) - len(second)) < 25
    assert " ".join(out.split()) == text  # nothing lost
    assert subsplit.wrap(text, 42, 1) == text  # one line per block: untouched


def test_a_block_may_hold_two_lines_before_it_is_split_in_two_blocks():
    from sawtak import subsplit
    from sawtak.srt import Cue

    words = " ".join(["كلمة"] * 14)  # about 69 characters
    assert len(subsplit.split_cue(Cue(0, 6, words), 42, 1)) == 2  # one line per block
    assert len(subsplit.split_cue(Cue(0, 6, words), 42, 2)) == 1  # fits on two lines
    assert len(subsplit.split_cue(Cue(0, 6, " ".join(["كلمة"] * 40)), 42, 2)) >= 2


def test_downloads_come_with_two_balanced_lines(tmp_path):
    from sawtak.transcribe import Engines

    store = JobStore(tmp_path)
    job = store.create("a.mp3")["id"]
    long = "هذا نص طويل جدا يحتاج إلى سطرين، لأن السطر الواحد لا يكفي لعرضه كاملا للمشاهد"
    (store.dir(job) / "ar.auto.srt").write_text(
        f"1\n00:00:00,000 --> 00:00:05,000\n{long}\n", encoding="utf-8"
    )
    store.update(job, status="done")
    server, base, _ = start_in_thread(tmp_path, lambda: Engines(tmp_path / "none"))
    try:
        with urllib.request.urlopen(f"{base}/api/jobs/{job}/srt?lang=ar") as r:
            body = r.read().decode("utf-8")
        block = body.strip().split("\n")
        assert len(block) == 4  # number, time, and TWO text lines
        assert "،" in block[2]  # the first line ends at the comma
        assert len(srt.parse(body)) == 1  # still one block with the same timing
    finally:
        server.shutdown()


def test_a_long_line_is_cut_where_the_speaker_paused_and_pieces_start_with_their_words():
    # 12 words; the speaker stops for a second after the 7th. Cutting by length alone would cut
    # after the 6th word, in the middle of the phrase.
    text = "اليوم هنتكلم عن الإصدار الجديد من لينكس وبعد كده هنجرب التحديث عمليا"
    words = text.split()
    times = [0.0 + 0.4 * i for i in range(7)] + [3.8 + 0.4 * i for i in range(len(words) - 7)]
    cue = subsplit.Cue(0.1, 7.0, text)
    out = subsplit.split_cue(cue, 40, times=times)
    assert len(out) == 2
    assert out[0].text.split()[-1] == "لينكس" and out[1].text.split()[0] == "وبعد"
    assert abs(out[1].start - (times[7] - subsplit.LEAD)) < 0.01  # starts with its first word
    assert out[0].end <= out[1].start and out[-1].end == 7.0


def test_a_line_never_ends_on_a_word_that_cannot_end_it():
    # Cutting in the middle would end the first line on "في"; the cut moves to a better place.
    text = "الإصدار الجديد من النظام بيشتغل أحسن بكتير في الأجهزة القديمة والحديثة"
    pieces = subsplit.split_text(text, 38)
    assert all(p.split()[-1] not in {"في", "من", "لكن", "على"} for p in pieces)
    assert " ".join(pieces) == text  # nothing lost


def test_no_piece_is_a_single_stray_word():
    text = "هنشرح الموضوع ده بالتفصيل النهاردة إن شاء الله"
    for p in subsplit.split_text(text, 30):
        assert len(p.split()) >= 2


def test_pauses_are_measured_against_how_fast_the_speaker_talks():
    words = ["كلمة"] * 5
    times = [0.0, 0.4, 0.8, 2.4, 2.8]  # a pause before the 4th word only
    gaps = subsplit.pauses(words, times)
    assert gaps[3] > 0.8 and max(gaps[1], gaps[2], gaps[4]) < 0.05
