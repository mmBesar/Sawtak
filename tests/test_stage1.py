# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 1 (Arabic subtitles): SRT, dictionary, the job pipeline and the web server."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from sawtak import srt, terms
from sawtak.jobs import JobStore
from sawtak.server import start_in_thread, suggestions
from sawtak.transcribe import Engines, add_media, run_job, whisper_command

SRT_TEXT = (
    "1\n00:00:00,000 --> 00:00:02,500\n ننتقل بقى الى فدورة 45\n\n"
    "2\n00:00:02,500 --> 00:00:04,000\n واستخدام ربي ام\n"
)


def make_script(path, body):
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture
def fake_whisper(tmp_path):
    """Acts like whisper-cli: prints progress to stderr, writes <prefix>.srt."""
    return make_script(
        tmp_path / "whisper-cli",
        "import sys\n"
        "a = sys.argv\n"
        "for p in (10, 50, 100):\n"
        "    sys.stderr.write(f'whisper_print_progress_callback: progress = {p:3d}%\\n')\n"
        f"open(a[a.index('-of') + 1] + '.srt', 'w').write({SRT_TEXT!r})\n"
        "open(a[a.index('-of') + 1] + '.args', 'w').write(' '.join(a))\n",
    )


@pytest.fixture
def engines(tmp_path, fake_whisper):
    model = tmp_path / "ggml-large-v3-turbo.bin"
    model.write_text("fake")
    return Engines(fake_whisper, model, None, threads=3)


@pytest.fixture
def wav(tmp_path):
    path = tmp_path / "talk.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
         "-ar", "48000", "-ac", "2", str(path)],
        check=True,
    )  # fmt: skip
    return path


# ---- SRT ---------------------------------------------------------------------


def test_srt_round_trip_and_tolerance():
    cues = srt.parse(SRT_TEXT)
    assert [c.text for c in cues] == ["ننتقل بقى الى فدورة 45", "واستخدام ربي ام"]
    assert cues[0].end == 2.5
    assert srt.parse(srt.format(cues)) == cues
    # Windows line ends, a missing number and a dot instead of a comma are all accepted.
    assert srt.parse("00:00:01.5 --> 00:00:02,0\r\nhi\r\n")[0].start == 1.5
    assert srt.format_time(3725.04) == "01:02:05,040"


# ---- dictionary --------------------------------------------------------------


def test_dictionary_fixes_whole_words_and_reports_changes():
    d = terms.Dictionary.from_text("فدورة = فيدورا\nربي ام = أر بي إم\n# comment\n")
    text, changes = d.apply("في فدورة واستخدام ربي ام")
    assert text == "في فيدورا واستخدام أر بي إم"
    assert {(c.before, c.after) for c in changes} == {("فدورة", "فيدورا"), ("ربي ام", "أر بي إم")}


def test_dictionary_keeps_a_one_letter_prefix_and_ignores_parts_of_words():
    d = terms.Dictionary.from_text("فدورة = فيدورا\nتوقعات = توقيعات")
    assert d.apply("وفدورة")[0] == "وفيدورا"  # "and Fedora"
    assert d.apply("بفدورة")[0] == "بفيدورا"
    assert d.apply("فدورةx")[0] == "فدورةx"  # not a whole word
    assert d.apply("متوقعات")[0] == "متوقعات"  # "expectations" must stay


def test_longest_rule_wins_and_latin_is_case_insensitive():
    d = terms.Dictionary.from_text("دي انه = دي إن إف\nانه = إنه\nrpm = أر بي إم")
    assert d.apply("والفرق ان دي انه فعلا")[0] == "والفرق ان دي إن إف فعلا"
    assert d.apply("the RPM tool")[0] == "the أر بي إم tool"


def test_the_built_in_dictionary_loads():
    rules = terms.parse_rules(terms.default_text())
    assert ("فدورة", "فيدورا") in rules and len(rules) > 10


# ---- pipeline ----------------------------------------------------------------


def test_whisper_command_uses_the_measured_settings(engines, tmp_path):
    engines.vad_model = tmp_path / "vad.bin"
    cmd = whisper_command(engines, tmp_path / "a.wav", tmp_path / "out")
    assert "-osrt" in cmd and "-pp" in cmd and "--vad" in cmd and "-nt" not in cmd
    assert cmd[cmd.index("-t") + 1] == "3" and cmd[cmd.index("-l") + 1] == "ar"


def test_a_job_runs_all_steps(tmp_path, wav, engines):
    store = JobStore(tmp_path / "home")
    job_id = add_media(store, wav)
    run_job(store, job_id, engines)
    job = store.get(job_id)
    assert job["status"] == "done" and all(s["status"] == "done" for s in job["steps"])
    folder = store.dir(job_id)
    auto = (folder / "ar.auto.srt").read_text(encoding="utf-8")
    assert "فيدورا" in auto and "أر بي إم" in auto
    assert "فدورة" in (folder / "ar.raw.srt").read_text(encoding="utf-8")  # raw stays untouched
    changes = json.loads((folder / "changes.json").read_text(encoding="utf-8"))
    assert changes["1"][0] == {"before": "فدورة", "after": "فيدورا"}
    assert (store.home / "terms.txt").is_file()  # the dictionary is created on first use


def test_a_failing_engine_ends_in_a_readable_error(tmp_path, wav, engines):
    engines.whisper_bin = make_script(
        tmp_path / "bad", "import sys\nsys.stderr.write('boom\\n')\nsys.exit(2)\n"
    )
    store = JobStore(tmp_path / "home")
    job_id = add_media(store, wav)
    run_job(store, job_id, engines)
    job = store.get(job_id)
    assert job["status"] == "error" and "exit code 2" in job["error"] and "boom" in job["error"]


def test_an_unreadable_file_is_reported(tmp_path, engines):
    junk = tmp_path / "junk.mp4"
    junk.write_text("not media")
    store = JobStore(tmp_path / "home")
    job_id = add_media(store, junk)
    run_job(store, job_id, engines)
    job = store.get(job_id)
    assert job["status"] == "error" and "ffmpeg" in job["error"]


def test_job_names_are_made_safe(tmp_path):
    store = JobStore(tmp_path)
    assert store.create("../../etc/passwd")["name"] == "passwd"
    with pytest.raises(Exception, match="bad job id"):
        store.dir("../x")


def test_suggestions_only_for_small_word_swaps():
    assert suggestions("في فدورة 45", "في فيدورا 45") == [{"before": "فدورة", "after": "فيدورا"}]
    assert suggestions("a b c", "a b c") == []


# ---- the web server ----------------------------------------------------------


def _call(url, data=None, method=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read()
        return r.status, r.headers, body


def test_the_web_server_end_to_end(tmp_path, wav, engines):
    httpd, base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        status, _, page = _call(base + "/")
        assert status == 200 and b"Sawtak" in page
        assert b"function" in _call(base + "/static/app.js")[2]
        info = json.loads(_call(base + "/api/info")[2])
        assert info["engines"]["ok"] is True

        # upload a file: a job is created and runs in the background
        _, _, body = _call(base + "/api/jobs?name=talk.wav", wav.read_bytes(), "POST")
        job = json.loads(body)
        for _ in range(100):
            job = json.loads(_call(f"{base}/api/jobs/{job['id']}")[2])
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        assert job["status"] == "done", job["error"]

        # cues with the automatic changes
        data = json.loads(_call(f"{base}/api/jobs/{job['id']}/cues")[2])
        assert data["source"] == "auto" and data["cues"][0]["changes"]

        # save an edit: we get dictionary suggestions back, and the edit wins afterwards
        cues = data["cues"]
        cues[1]["text"] = "واستخدام أداة أر بي إم"
        payload = json.dumps({"cues": cues}).encode()
        saved = json.loads(_call(f"{base}/api/jobs/{job['id']}/cues", payload, "PUT")[2])
        assert saved["ok"] is True
        again = json.loads(_call(f"{base}/api/jobs/{job['id']}/cues")[2])
        assert again["source"] == "reviewed" and "أداة" in again["cues"][1]["text"]
        _, headers, srt_body = _call(f"{base}/api/jobs/{job['id']}/srt")
        assert "attachment" in headers["Content-Disposition"] and "أداة".encode() in srt_body

        # the dictionary can be read, extended and replaced
        assert b"=" in _call(base + "/api/terms")[2]
        _call(
            base + "/api/terms/add",
            json.dumps({"before": "كوب", "after": "كوبرنتس"}).encode(),
            "POST",
        )
        assert "كوب = كوبرنتس" in _call(base + "/api/terms")[2].decode()

        # the original media can be fetched in pieces (the video player seeks)
        status, headers, part = _call(
            f"{base}/api/jobs/{job['id']}/media", headers={"Range": "bytes=0-99"}
        )
        assert (
            status == 206
            and len(part) == 100
            and headers["Content-Range"].startswith("bytes 0-99/")
        )

        # unknown things are refused, and job folders cannot be escaped
        for bad in ("/api/jobs/zzzzzzzzzzzz", "/static/../server.py", "/nope"):
            with pytest.raises(urllib.error.HTTPError):
                _call(base + bad)

        # deleting removes the job
        _call(f"{base}/api/jobs/{job['id']}", method="DELETE")
        assert json.loads(_call(base + "/api/jobs")[2]) == []
    finally:
        httpd.shutdown()


def test_a_job_that_was_running_when_the_server_stopped_is_marked(tmp_path, engines):
    store = JobStore(tmp_path / "home")
    job = store.create("x.wav")
    store.update(job["id"], status="running")
    httpd, _base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        assert store.get(job["id"])["error"] == "interrupted by a restart"
    finally:
        httpd.shutdown()


# ---- subtitle splitting, settings, threads -----------------------------------

LONG = (
    "واحدة من اهم التغييرات اللي حصلت في فيدورا 45 هي ان التحقق من توقيعات الحزم "
    "بقى الزامي بشكل افتراضي على مستوى أر بي إم نفسه"
)


def test_long_subtitles_are_split_into_short_ones():
    from sawtak.subsplit import split_cue, split_text

    pieces = split_text(LONG, 42)
    assert len(pieces) >= 3 and " ".join(pieces) == LONG  # nothing lost or reordered
    assert max(len(p) for p in pieces) <= 42 * 1.25  # balanced, close to the limit
    assert split_text("قصير", 42) == ["قصير"]
    cues = split_cue(srt.Cue(10.0, 19.0, LONG), 42)
    assert cues[0].start == 10.0 and cues[-1].end == 19.0
    assert all(a.end == b.start for a, b in zip(cues, cues[1:], strict=False))  # no gaps


def test_splitting_prefers_good_break_points():
    from sawtak.subsplit import split_text

    first = split_text("هنشوف التحديث الجديد، وبعد كده هنجرب الأداة", 25)[0]
    assert first.endswith("،")  # cut at the comma


def test_settings_are_kept_in_range_and_saved(tmp_path):
    from sawtak import settings

    s = settings.save(tmp_path, {"threads": 999, "max_chars": 5, "bogus": 1})
    assert 1 <= s.threads <= 64 and s.max_chars == 20
    assert settings.load(tmp_path) == s
    assert settings.load(tmp_path / "missing").threads == min(8, os.cpu_count() or 4)


def test_job_uses_the_threads_and_the_split_from_settings(tmp_path, wav, engines):
    from sawtak import settings

    store = JobStore(tmp_path / "home")
    settings.save(store.home, {"threads": 2, "max_chars": 20, "lines_per_block": 1})
    job_id = add_media(store, wav)
    run_job(store, job_id, engines)
    folder = store.dir(job_id)
    args = (folder / "ar.raw.args").read_text()
    assert "-t 2" in args
    cues = srt.parse((folder / "ar.auto.srt").read_text(encoding="utf-8"))
    assert len(cues) > 2  # the two short fake subtitles were cut further
    changes = json.loads((folder / "changes.json").read_text(encoding="utf-8"))
    for n, items in changes.items():  # every fix is listed under the piece that holds it
        assert all(i["after"] in cues[int(n) - 1].text for i in items)


def test_progress_comes_from_printed_segments_when_there_are_no_progress_lines(
    tmp_path, wav, engines
):
    engines.whisper_bin = make_script(
        tmp_path / "quiet",
        "import sys, time\n"
        "a = sys.argv\n"
        "print('[00:00:00.000 --> 00:00:01.000]  hello'); sys.stdout.flush()\n"
        "time.sleep(1.5)\n"
        f"open(a[a.index('-of') + 1] + '.srt', 'w').write({SRT_TEXT!r})\n",
    )
    store = JobStore(tmp_path / "home")
    job_id = add_media(store, wav)
    run_job(store, job_id, engines)
    assert store.get(job_id)["status"] == "done"
    assert "hello" in (store.dir(job_id) / "log.txt").read_text(encoding="utf-8")


def test_settings_over_the_web_and_the_icon(tmp_path, engines):
    httpd, base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        info = json.loads(_call(base + "/api/info")[2])
        assert info["cpus"] >= 1 and info["settings"]["threads"] == min(8, os.cpu_count() or 4)
        out = json.loads(
            _call(base + "/api/settings", json.dumps({"threads": 1}).encode(), "PUT")[2]
        )
        assert out["threads"] == 1
        assert json.loads(_call(base + "/api/settings")[2])["threads"] == 1
        assert _call(base + "/favicon.ico")[2].startswith(b"\x89PNG")
        assert b"<svg" in _call(base + "/static/favicon.svg")[2]
    finally:
        httpd.shutdown()


# ---- download with an Arabic name, and the browser-friendly preview ----------


def _make_video(path, vcodec):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=1:r=25",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:v", vcodec,
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
        check=True,
    )  # fmt: skip
    return path


def test_downloading_a_subtitle_with_an_arabic_name_works(tmp_path, wav, engines):
    # Regression: an Arabic job name crashed the download (HTTP headers are Latin-only).
    httpd, base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        name = "Episode-7-تشديد التحقق من توقيعات الحزم.wav"
        import urllib.parse

        url = base + "/api/jobs?name=" + urllib.parse.quote(name)
        job = json.loads(_call(url, wav.read_bytes(), "POST")[2])
        for _ in range(100):
            if json.loads(_call(f"{base}/api/jobs/{job['id']}")[2])["status"] == "done":
                break
            time.sleep(0.1)
        _, headers, body = _call(f"{base}/api/jobs/{job['id']}/srt")
        disp = headers["Content-Disposition"]
        assert disp.isascii() and "filename*=UTF-8''" in disp
        assert urllib.parse.quote("تشديد") in disp and b"-->" in body
    finally:
        httpd.shutdown()


def test_only_files_a_browser_cannot_play_need_a_preview(tmp_path):
    from sawtak.transcribe import needs_preview

    assert needs_preview(_make_video(tmp_path / "old.mov", "mpeg4"))  # the .mov from the channel
    assert not needs_preview(_make_video(tmp_path / "ok.mp4", "libx264"))
    assert needs_preview(tmp_path / "x.avi")


def test_a_preview_is_made_and_served_for_an_unplayable_video(tmp_path, engines):
    from sawtak.transcribe import PREVIEW, make_preview

    store = JobStore(tmp_path / "home")
    src = _make_video(tmp_path / "old.mov", "mpeg4")
    job_id = add_media(store, src)
    make_preview(store, job_id)
    assert store.get(job_id)["preview"] == "ready"
    assert (store.dir(job_id) / PREVIEW).stat().st_size > 0
    # a playable file gets no preview at all
    ok = add_media(store, _make_video(tmp_path / "ok.mp4", "libx264"))
    make_preview(store, ok)
    assert store.get(ok)["preview"] == ""


# ---- finding and choosing models ---------------------------------------------


def _gguf(path, size=0, **general):
    """A tiny GGUF file: header with general.* entries, padded to `size` bytes."""
    import struct

    def s(text):
        raw = text.encode()
        return struct.pack("<Q", len(raw)) + raw

    body = b""
    for key, value in general.items():
        body += s(f"general.{key}") + struct.pack("<I", 8) + s(value)
    data = b"GGUF" + struct.pack("<IQQ", 3, 0, len(general)) + body
    data += s("llama.context_length") + struct.pack("<I", 4) + struct.pack("<I", 4096)
    path.write_bytes(data.ljust(size, b"\0"))
    return path


def test_scan_finds_models_sorts_them_and_hides_helper_files(tmp_path):
    from sawtak import modelscan

    models = tmp_path / "models"
    models.mkdir()
    (models / "ggml-large-v3-turbo.bin").write_bytes(b"lmgg" + b"\0" * 6_000_000)
    (models / "ggml-silero-v6.2.0.bin").write_bytes(b"lmgg" + b"\0" * 6_000_000)
    (models / "for-tests-ggml-tiny.bin").write_bytes(b"x" * 6_000_000)  # whisper.cpp test file
    _gguf(models / "google_gemma-4-E4B-it-Q6_K.gguf", architecture="gemma4", size_label="E4B")
    _gguf(models / "mmproj-gemma.gguf", architecture="clip")  # vision helper: hidden
    _gguf(models / "mtp-gemma-4-E2B-it.gguf", architecture="gemma4")  # draft helper: hidden
    _gguf(models / "mystery-7B-Q4_K_M.gguf", architecture="llama")
    (models / "notes.txt").write_text("not a model")

    found = {m.name: m for m in modelscan.scan([models])}
    assert set(found) == {
        "ggml-large-v3-turbo.bin", "ggml-silero-v6.2.0.bin",
        "google_gemma-4-E4B-it-Q6_K.gguf", "mystery-7B-Q4_K_M.gguf",
    }  # fmt: skip
    assert found["ggml-large-v3-turbo.bin"].role == "speech"
    assert found["ggml-silero-v6.2.0.bin"].role == "vad"
    gemma = found["google_gemma-4-E4B-it-Q6_K.gguf"]
    assert gemma.role == "llm" and gemma.licence["state"] == "verified"
    assert "gemma4" in gemma.detail and "Q6_K" in gemma.detail
    assert found["mystery-7B-Q4_K_M.gguf"].licence["state"] == "unverified"


def test_licence_states():
    from sawtak.modelscan import licence_for

    assert licence_for("gemma3-4B-Q4_K_M.gguf", {})["state"] == "custom"
    assert licence_for("gemma-4-E2B-it.gguf", {})["state"] == "verified"
    assert licence_for("Qwen_Qwen3-8B-Q4_K_M.gguf", {})["state"] == "verified"
    assert licence_for("NVIDIA-Nemotron-3-Nano.gguf", {})["state"] == "custom"
    # unknown name: the file's own licence line decides
    assert licence_for("new-model.gguf", {"general.license": "mit"})["state"] == "declared"
    assert licence_for("new-model.gguf", {"general.license": "cc-by-nc-4.0"})["state"] == "custom"
    assert licence_for("new-model.gguf", {})["state"] == "unverified"


def test_default_pick_prefers_verified_and_known_good_names(tmp_path):
    from sawtak import modelscan

    (tmp_path / "ggml-large-v3-turbo.bin").write_bytes(b"lmgg" + b"\0" * 6_000_000)
    (tmp_path / "ggml-small.bin").write_bytes(b"lmgg" + b"\0" * 6_000_000)
    pick = modelscan.default_pick(modelscan.scan([tmp_path]), "speech")
    assert pick.name == "ggml-large-v3-turbo.bin"
    assert modelscan.default_pick([], "llm") is None


def test_a_job_uses_the_model_you_chose_and_records_it(tmp_path, wav, engines):
    from sawtak import settings

    models = tmp_path / "m"
    models.mkdir()
    for name in ("ggml-large-v3-turbo.bin", "ggml-small.bin"):
        (models / name).write_bytes(b"lmgg" + b"\0" * 6_000_000)
    engines.whisper_model = None  # nothing given on the command line
    store = JobStore(tmp_path / "home")
    settings.save(
        store.home, {"model_dirs": [str(models)], "whisper_model": str(models / "ggml-small.bin")}
    )
    job_id = add_media(store, wav)
    run_job(store, job_id, engines)
    job = store.get(job_id)
    assert job["status"] == "done" and job["models"]["whisper"] == "ggml-small.bin"
    assert "ggml-small.bin" in (store.dir(job_id) / "ar.raw.args").read_text()


def test_without_any_model_the_error_tells_you_what_to_do(tmp_path, wav, engines):
    engines.whisper_model = None
    store = JobStore(tmp_path / "home")
    job_id = add_media(store, wav)
    run_job(store, job_id, engines)
    job = store.get(job_id)
    assert job["status"] == "error" and "Settings" in job["error"]


def test_models_over_the_web(tmp_path, engines):
    models = tmp_path / "m"
    models.mkdir()
    (models / "ggml-large-v3-turbo.bin").write_bytes(b"lmgg" + b"\0" * 6_000_000)
    httpd, base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        _call(base + "/api/settings", json.dumps({"model_dirs": [str(models)]}).encode(), "PUT")
        data = json.loads(_call(base + "/api/models")[2])
        assert [m["name"] for m in data["models"]] == ["ggml-large-v3-turbo.bin"]
        assert data["auto"]["speech"].endswith("ggml-large-v3-turbo.bin")
    finally:
        httpd.shutdown()


def test_subtitle_style_is_checked_and_saved_on_the_server(tmp_path, engines):
    from sawtak import settings

    style = settings.clean_style({"size": 99, "bottom": -5, "color": "red", "shadow": "glow",
                                  "bg": "bar", "weight": 800, "bg_opacity": "30"})  # fmt: skip
    assert style["size"] == 6.0 and style["bottom"] == 2  # clamped
    assert style["color"] == "#ffffff" and style["shadow"] == "outline"  # bad values ignored
    assert style["bg"] == "bar" and style["weight"] == 800 and style["bg_opacity"] == 30.0
    assert settings.clean_style(None) == settings.STYLE_DEFAULT

    httpd, base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        body = json.dumps({"sub_style": {"size": 3.5, "bg": "box"}}).encode()
        out = json.loads(_call(base + "/api/settings", body, "PUT")[2])
        assert out["sub_style"]["size"] == 3.5 and out["sub_style"]["bg"] == "box"
        # another browser asking later sees the same look
        assert json.loads(_call(base + "/api/info")[2])["settings"]["sub_style"]["size"] == 3.5
    finally:
        httpd.shutdown()


# ---- file management ----------------------------------------------------------


def _finished_job(store, name="a.wav", status="done", media_bytes=5000, age_days=0):
    """A job folder with the files a real job leaves behind (no engine needed)."""
    state = store.create(name)
    folder = store.dir(state["id"])
    (folder / "media.wav").write_bytes(b"m" * media_bytes)
    (folder / "audio.16k.wav").write_bytes(b"a" * 1000)
    (folder / "preview.mp4").write_bytes(b"p" * 2000)
    (folder / "ar.auto.srt").write_text(SRT_TEXT, encoding="utf-8")
    store.update(state["id"], status=status, media="media.wav", preview="ready",
                 created=time.time() - age_days * 86400)  # fmt: skip
    return state["id"]


def test_usage_lists_every_job_with_sizes_and_groups(tmp_path):
    from sawtak import storage

    store = JobStore(tmp_path / "home")
    job_id = _finished_job(store)
    report = storage.usage(store)
    job = report["jobs"][0]
    assert report["home"].endswith("home") and report["total"] == job["size"] > 8000
    assert {f["group"] for f in job["files"]} == {"media", "audio", "preview", "keep"}
    assert job["id"] == job_id and job["pinned"] is False


def test_trim_removes_only_what_you_ask_for(tmp_path):
    import pytest

    from sawtak import storage

    store = JobStore(tmp_path / "home")
    job_id = _finished_job(store)
    assert storage.trim(store, job_id, ["audio"]) == 1000
    assert not (store.dir(job_id) / "audio.16k.wav").exists()
    assert (store.dir(job_id) / "media.wav").exists()
    storage.trim(store, job_id, ["media", "preview"])
    state = store.get(job_id)
    assert state["media"] == "" and state["preview"] == ""
    assert (store.dir(job_id) / "ar.auto.srt").exists()  # the subtitles always stay
    running = store.create("r.wav")
    with pytest.raises(ValueError, match="still running"):
        storage.trim(store, running["id"], ["audio"])


def test_cleanup_never_touches_pinned_running_or_waiting_jobs(tmp_path):
    from sawtak import storage

    store = JobStore(tmp_path / "home")
    old = _finished_job(store, "old.wav", age_days=40)
    new = _finished_job(store, "new.wav", age_days=1)
    failed = _finished_job(store, "bad.wav", status="error")
    pinned = _finished_job(store, "keep.wav", age_days=90)
    store.update(pinned, pinned=True)
    running = _finished_job(store, "run.wav", status="running", age_days=90)

    plan = storage.plan(store, storage.Rules(failed=True, older_than_days=30))
    assert {j["id"] for j in plan.delete_jobs} == {old, failed}
    assert plan.bytes > 0
    assert (store.dir(old)).exists()  # planning removes nothing
    freed = storage.execute(store, plan)
    assert freed == plan.bytes
    assert not store.dir(old).exists() and not store.dir(failed).exists()
    for survivor in (new, pinned, running):
        assert store.dir(survivor).exists()


def test_cleanup_can_remove_temp_files_or_originals_but_keep_the_subtitles(tmp_path):
    from sawtak import storage

    store = JobStore(tmp_path / "home")
    job_id = _finished_job(store)
    storage.execute(store, storage.plan(store, storage.Rules(temp=True)))
    assert not (store.dir(job_id) / "audio.16k.wav").exists()
    assert (store.dir(job_id) / "media.wav").exists()
    storage.execute(store, storage.plan(store, storage.Rules(originals=True)))
    assert not (store.dir(job_id) / "media.wav").exists()
    assert not (store.dir(job_id) / "preview.mp4").exists()
    assert (store.dir(job_id) / "ar.auto.srt").exists()
    assert store.get(job_id)["media"] == ""


def test_export_copies_the_best_srt_to_your_folder(tmp_path):
    from sawtak import storage

    store = JobStore(tmp_path / "home")
    job_id = _finished_job(store, "talk.mp4")
    target = storage.export_srt(store, job_id, str(tmp_path / "out"))
    assert target.name == "talk.ar.srt" and "فدورة" in target.read_text(encoding="utf-8")
    (store.dir(job_id) / "ar.reviewed.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nمعدّل\n", encoding="utf-8"
    )
    storage.export_srt(store, job_id, str(tmp_path / "out"))
    assert "معدّل" in target.read_text(encoding="utf-8")  # your edits win
    assert storage.export_srt(store, job_id, "") is None  # off by default


def test_a_finished_job_deletes_its_temp_audio_and_exports(tmp_path, wav, engines):
    from sawtak import settings

    store = JobStore(tmp_path / "home")
    settings.save(store.home, {"export_dir": str(tmp_path / "exp")})
    job_id = add_media(store, wav)
    run_job(store, job_id, engines)
    assert not (store.dir(job_id) / "audio.16k.wav").exists()  # on by default
    assert (tmp_path / "exp" / "talk.ar.srt").is_file()
    settings.save(store.home, {"auto_delete_audio": False})
    other = add_media(store, wav)
    run_job(store, other, engines)
    assert (store.dir(other) / "audio.16k.wav").exists()


def test_storage_and_cleanup_over_the_web(tmp_path, engines):
    httpd, base, app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        job_id = _finished_job(app.store, age_days=50)
        report = json.loads(_call(base + "/api/storage")[2])
        assert report["jobs"][0]["id"] == job_id and report["disk_free"] > 0

        def post(path, data):
            return json.loads(_call(base + path, json.dumps(data).encode(), "POST")[2])

        post(f"/api/jobs/{job_id}/pin", {"pinned": True})
        dry = post("/api/cleanup", {"older_than_days": 30, "dry_run": True})
        assert dry["delete_jobs"] == [] and "freed" not in dry  # pinned: safe
        post(f"/api/jobs/{job_id}/pin", {"pinned": False})
        dry = post("/api/cleanup", {"older_than_days": 30, "dry_run": True})
        assert [j["id"] for j in dry["delete_jobs"]] == [job_id] and app.store.dir(job_id).exists()
        assert post(f"/api/jobs/{job_id}/trim", {"what": ["audio"]})["freed"] == 1000
        done = post("/api/cleanup", {"older_than_days": 30})
        assert done["freed"] > 0 and not app.store.dir(job_id).exists()
    finally:
        httpd.shutdown()


def test_silero_vad_is_found_even_under_its_test_file_name(tmp_path):
    from sawtak import modelscan

    vad = tmp_path / "for-tests-silero-v6.2.0-ggml.bin"
    vad.write_bytes(b"v" * 900_000)
    tiny = tmp_path / "for-tests-ggml-tiny.bin"
    tiny.write_bytes(b"t" * 9_000_000)
    assert modelscan.classify(vad).role == "vad"
    assert modelscan.classify(tiny) is None


def test_a_finished_job_can_be_transcribed_again(tmp_path, wav, engines):
    httpd, base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        _, _, body = _call(base + "/api/jobs?name=talk.wav", wav.read_bytes(), "POST")
        job_id = json.loads(body)["id"]

        def wait():
            for _ in range(100):
                job = json.loads(_call(f"{base}/api/jobs/{job_id}")[2])
                if job["status"] in ("done", "error"):
                    return job
                time.sleep(0.1)
            raise AssertionError("never finished")

        assert wait()["status"] == "done"
        folder = _app.store.dir(job_id)
        (folder / "ar.reviewed.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nتعديلي\n")
        _call(f"{base}/api/jobs/{job_id}/retranscribe", b"{}", "POST")
        again = wait()
        assert again["status"] == "done" and all(s["status"] == "done" for s in again["steps"])
        assert not (folder / "ar.reviewed.srt").exists()  # the new transcript is what you see
        assert "تعديلي" in (folder / "ar.reviewed.backup.srt").read_text(encoding="utf-8")

        # without the original file there is nothing to transcribe again, and it says so
        (folder / again["media"]).unlink()
        with pytest.raises(urllib.error.HTTPError) as err:
            _call(f"{base}/api/jobs/{job_id}/retranscribe", b"{}", "POST")
        assert err.value.code == 400
    finally:
        httpd.shutdown()


def test_one_download_has_subtitles_and_audio_in_both_languages(tmp_path, wav, engines):
    import io
    import zipfile

    httpd, base, _app = start_in_thread(tmp_path / "home", lambda: engines)
    try:
        _, _, body = _call(
            base + "/api/jobs?name=%D8%AD%D9%84%D9%82%D8%A9.wav", wav.read_bytes(), "POST"
        )
        job_id = json.loads(body)["id"]
        for _ in range(100):
            if json.loads(_call(f"{base}/api/jobs/{job_id}")[2])["status"] == "done":
                break
            time.sleep(0.1)
        status, headers, data = _call(f"{base}/api/jobs/{job_id}/bundle")
        assert status == 200 and headers["Content-Type"] == "application/zip"
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        assert sorted(names) == ["حلقة.ar.m4a", "حلقة.ar.srt"]  # no English or dub yet

        folder = _app.store.dir(job_id)
        (folder / "en.auto.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
        (folder / "en.reviewed.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello there\n")
        (folder / "dub.en.wav").write_bytes(b"RIFFfake")
        names = zipfile.ZipFile(io.BytesIO(_call(f"{base}/api/jobs/{job_id}/bundle")[2]))
        assert sorted(names.namelist()) == [
            "حلقة.ar.m4a", "حلقة.ar.srt", "حلقة.en.srt", "حلقة.en.wav",
        ]  # fmt: skip
        assert b"Hello there" in names.read("حلقة.en.srt")  # your edited English, not the automatic
    finally:
        httpd.shutdown()


def test_beam_size_reaches_whisper_and_defaults_to_5(engines, tmp_path):
    from sawtak import settings as settings_mod

    assert settings_mod.Settings().beam_size == 5
    assert settings_mod.Settings(beam_size=99).clean().beam_size == 10
    assert settings_mod.Settings(beam_size=0).clean().beam_size == 1
    assert "-bs" not in whisper_command(engines, tmp_path / "a.wav", tmp_path / "out")
    engines.beam = 5
    cmd = whisper_command(engines, tmp_path / "a.wav", tmp_path / "out")
    assert cmd[cmd.index("-bs") + 1] == "5"
