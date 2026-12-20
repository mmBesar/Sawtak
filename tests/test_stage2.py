# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 2 tests: a tiny fake OpenAI-style server stands in for the real model."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from sawtak import settings, srt, translate
from sawtak.jobs import JobStore
from sawtak.server import start_in_thread
from sawtak.transcribe import Engines

AR = (
    "1\n00:00:00,000 --> 00:00:02,000\nافتح فدورة وركستيشن\n\n"
    "2\n00:00:02,000 --> 00:00:04,000\nوشوف أر بي إم\n\n"
    "3\n00:00:04,000 --> 00:00:06,000\nتمام كده\n"
)


@pytest.fixture
def fake_llm():
    """Answers `N: ...` lines. `drop` = line numbers it forgets on the first try."""
    seen: list[str] = []
    state = {"drop": set()}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompt = body["messages"][0]["content"]
            seen.append(prompt)
            tail = prompt.split("Translate these lines:\n")[-1].split(
                "Translate these passages:\n"
            )[-1]
            lines = re.findall(r"^(\d+): ", tail, re.M)
            out = "<think>hmm</think>\n" + "\n".join(
                f"{n}: EN{n}" for n in lines if n not in state["drop"]
            )
            state["drop"] = set()  # only forgets once: the retry works
            data = json.dumps({"choices": [{"message": {"content": out}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    httpd = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", seen, state
    httpd.shutdown()


def test_reply_parsing_ignores_chatter_and_thinking():
    reply = "<think>x\n1: no</think>\nSure!\n```\n1: Hello\n2) World\n9: stray\n```"
    assert translate.parse_reply(reply, [1, 2]) == {1: "Hello", 2: "World"}


def test_prompt_only_carries_needed_glossary_description_and_context():
    cues = srt.parse(AR)
    gloss = translate.parse_glossary("# c\nفدورة = Fedora\nدوكر = Docker\n")
    p = translate.build_prompt(cues[:1], [1], gloss, "a Fedora review", [("قبل", "before")])
    assert "فدورة = Fedora" in p and "Docker" not in p
    assert "a Fedora review" in p and "قبل  ->  before" in p and "1: افتح" in p


def test_missing_lines_are_asked_again_and_hopeless_ones_flagged(fake_llm):
    url, seen, state = fake_llm
    client = translate.LlmClient(url)
    cues = srt.parse(AR)
    state["drop"] = {"2"}
    out, flagged = translate.translate_cues(cues, client.chat, [], batch_size=10)
    assert [c.text for c in out] == ["EN1", "EN2", "EN3"] and flagged == [] and len(seen) == 2
    out, flagged = translate.translate_cues(cues, lambda _p: "", [], batch_size=10)
    assert flagged == [1, 2, 3] and all(c.text == "" for c in out)


def test_context_from_the_previous_batch_is_sent(fake_llm):
    url, seen, _ = fake_llm
    translate.translate_cues(srt.parse(AR), translate.LlmClient(url).chat, [], batch_size=2)
    assert "->  EN2" in seen[1]


def test_long_english_is_split_with_the_same_timing(fake_llm):
    long = "word " * 30
    cues = [srt.Cue(0, 6, "نص")]
    out, _ = translate.translate_cues(cues, lambda _p: f"1: {long}", [], max_chars=40)
    assert len(out) > 1 and out[0].start == 0 and abs(out[-1].end - 6) < 0.01
    assert all(len(c.text) <= 45 for c in out)


def test_run_translate_writes_english_and_reports(tmp_path, fake_llm):
    url, _, _ = fake_llm
    store = JobStore(tmp_path / "home")
    jid = store.create("talk.srt")["id"]
    (store.dir(jid) / "ar.reviewed.srt").write_text(AR, encoding="utf-8")
    translate.run_translate(
        store, jid, settings.load(store.home), [], translate.LlmClient(url, "m")
    )
    en = store.get(jid)["en"]
    assert en["status"] == "done" and en["pct"] == 100 and en["model"] == "m"
    assert "EN1" in (store.dir(jid) / "en.auto.srt").read_text(encoding="utf-8")


def test_a_missing_model_or_binary_is_a_clear_error_on_the_job(tmp_path):
    store = JobStore(tmp_path / "home")
    jid = store.create("talk.srt")["id"]
    (store.dir(jid) / "ar.auto.srt").write_text(AR, encoding="utf-8")
    translate.run_translate(store, jid, settings.load(store.home), [tmp_path])
    en = store.get(jid)["en"]
    assert en["status"] == "error" and "llama-server" in en["error"]


def test_web_upload_srt_then_translate_then_download(tmp_path, fake_llm):
    url, _, _ = fake_llm
    home = tmp_path / "home"
    settings.save(home, {"llm_url": url})
    httpd, base, app = start_in_thread(home, lambda: Engines(whisper_bin=Path("/bin/true")))

    def call(path, data=None, method=None):
        req = urllib.request.Request(base + path, data=data, method=method)
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()

    try:
        _, body = call("/api/jobs?name=talk.srt", AR.encode(), "POST")
        job = json.loads(body)
        assert job["status"] == "done" and job["media"] == ""
        call(
            f"/api/jobs/{job['id']}/translate",
            json.dumps({"description": "Fedora"}).encode(),
            "POST",
        )
        for _ in range(100):
            en = json.loads(call(f"/api/jobs/{job['id']}")[1])["en"]
            if en["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        assert en["status"] == "done", en
        assert json.loads(call(f"/api/jobs/{job['id']}")[1])["description"] == "Fedora"
        got = call(f"/api/jobs/{job['id']}/srt?lang=en")[1].decode()
        assert "EN1" in got and "افتح" not in got
        assert "فدورة" in call(f"/api/jobs/{job['id']}/srt")[1].decode()
        assert "Fedora" in call("/api/glossary")[1].decode()
        call("/api/glossary", b"x = y\n", "PUT")
        assert call("/api/glossary")[1] == b"x = y\n"
        with pytest.raises(Exception, match="400|500"):
            call("/api/jobs?name=bad.srt", b"not subtitles", "POST")
    finally:
        httpd.shutdown()


def test_a_server_that_dies_at_start_shows_its_own_message(tmp_path):
    bad = tmp_path / "llama-server"
    bad.write_text("#!/bin/sh\necho 'error: unknown argument: --nope' >&2\nexit 1\n")
    bad.chmod(0o755)
    model = tmp_path / "m.gguf"
    model.write_bytes(b"x")
    with pytest.raises(Exception, match="unknown argument"):
        with translate.LlamaServer(bad, model, 2, tmp_path / "log.txt"):
            pass


def test_llama_server_is_started_with_its_own_folder_on_the_library_path(tmp_path):
    fake = tmp_path / "llama-server"
    fake.write_text(
        "#!/bin/sh\n"
        'echo "LD=$LD_LIBRARY_PATH" >&2\n'
        'case "$LD_LIBRARY_PATH" in "' + str(tmp_path) + '":*) exit 1;; esac\nexit 2\n'
    )
    fake.chmod(0o755)
    model = tmp_path / "m.gguf"
    model.write_bytes(b"x")
    with pytest.raises(Exception, match="LD=" + str(tmp_path)):
        with translate.LlamaServer(fake, model, 2, tmp_path / "log.txt"):
            pass


def test_a_busy_port_is_skipped_not_fought_over():
    import socket

    from sawtak.server import free_port

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert free_port("127.0.0.1", taken) != taken
    assert free_port("127.0.0.1", taken) == taken  # free again


def test_the_first_llama_server_that_really_starts_is_chosen(tmp_path):
    def make(folder, ok):
        folder.mkdir(parents=True)
        f = folder / "llama-server"
        f.write_text(
            "#!/bin/sh\n" + ("exit 0\n" if ok else 'echo "GLIBC_2.43 not found" >&2\nexit 127\n')
        )
        f.chmod(0o755)
        return f

    bad = make(tmp_path / "a-portable", False)
    good = make(tmp_path / "b-debian", True)
    assert translate.find_llama_server([tmp_path]) == good
    good.unlink()
    with pytest.raises(Exception, match="GLIBC_2.43") as err:
        translate.find_llama_server([tmp_path])
    assert str(bad) in str(err.value)


def test_a_server_that_dies_mid_translation_reports_how_it_died(tmp_path):
    fake = tmp_path / "llama-server"
    fake.write_text(
        "#!/bin/sh\n"
        "python3 - \"$@\" <<'PY'\n"
        "import sys, http.server\n"
        "port = int(sys.argv[sys.argv.index('--port') + 1])\n"
        "class H(http.server.BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        self.send_response(200); self.send_header('Content-Length','2')\n"
        "        self.end_headers(); self.wfile.write(b'ok')\n"
        "    def do_POST(self):\n"
        "        import os, sys\n"
        "        print('ggml_vulkan: device lost', file=sys.stderr, flush=True)\n"
        "        os._exit(139)\n"
        "http.server.HTTPServer(('127.0.0.1', port), H).serve_forever()\n"
        "PY\n"
    )
    fake.chmod(0o755)
    model = tmp_path / "m.gguf"
    model.write_bytes(b"x")
    store = JobStore(tmp_path / "home")
    jid = store.create("t.srt")["id"]
    (store.dir(jid) / "ar.auto.srt").write_text(AR, encoding="utf-8")
    s = settings.Settings(llm_bin=str(fake), llm_model=str(model))
    translate.run_translate(store, jid, s, [])
    err = store.get(jid)["en"]["error"]
    assert "exit code 139" in err and "device lost" in err


def test_the_log_records_what_happened_and_is_served(tmp_path, fake_llm):
    url, _, _ = fake_llm
    home = tmp_path / "home"
    settings.save(home, {"llm_url": url})
    httpd, base, app = start_in_thread(home, lambda: Engines(whisper_bin=Path("/bin/true")))
    try:
        jid = app.store.create("t.srt")["id"]
        (app.store.dir(jid) / "ar.auto.srt").write_text(AR, encoding="utf-8")
        translate.run_translate(app.store, jid, settings.load(home), [])
        with urllib.request.urlopen(f"{base}/api/jobs/{jid}/log?tail=50", timeout=10) as r:
            text = r.read().decode()
        assert "translating 3 subtitles" in text and "translated 3/3 lines" in text
        assert "free RAM" in text and "done in" in text
    finally:
        httpd.shutdown()


def test_llama_server_is_cpu_only_unless_you_pick_a_device(tmp_path):
    a = translate.LlamaServer(tmp_path / "x", tmp_path / "m", 2, tmp_path / "l")
    assert a.extra[-2:] == ["--device", "none"]
    b = translate.LlamaServer(
        tmp_path / "x", tmp_path / "m", 2, tmp_path / "l", extra=["-ngl", "0"]
    )
    assert b.extra == ["-ngl", "0", "--device", "none"]
    c = translate.LlamaServer(
        tmp_path / "x", tmp_path / "m", 2, tmp_path / "l", extra=["-dev", "Vulkan0"]
    )
    assert c.extra == ["-dev", "Vulkan0"]


def test_the_next_lines_are_sent_as_context_and_style_rules_are_in_the_prompt(fake_llm):
    url, seen, _ = fake_llm
    translate.translate_cues(srt.parse(AR), translate.LlmClient(url).chat, [], batch_size=1)
    assert (
        "Lines that come next" in seen[0]
        and "وشوف أر بي إم" in seen[0].split("Lines that come next")[1]
    )
    assert "Lines that come next" not in seen[2]  # the last line has nothing after it
    assert "lowercase" in seen[0] and "cp, mv, rm" in seen[0]


def test_a_port_that_was_just_used_is_still_free():
    import socket

    from sawtak.server import free_port

    with socket.socket() as first:
        first.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        first.bind(("127.0.0.1", 0))
        first.listen()
        port = first.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port))
        conn, _ = first.accept()
        conn.close()  # the side that closes first keeps the port in TIME_WAIT
        client.close()
    assert free_port("127.0.0.1", port) == port


def test_an_item_the_model_wrapped_over_two_lines_keeps_both_lines():
    reply = (
        "7: oppressed brothers everywhere\n"
        "8: the war, the cold, and the rain. The video is sponsored by OnlyOffice,\n"
        "but as usual, no one sees the video before you.\n"
        "\n"
        "Note: I kept the names as written.\n"
    )
    got = translate.parse_reply(reply, [7, 8])
    assert got[7] == "oppressed brothers everywhere"
    assert got[8].endswith("OnlyOffice, but as usual, no one sees the video before you.")
    assert "Note" not in got[8]  # chatter after a blank line is not glued on


def test_a_repeated_number_and_a_version_inside_a_wrapped_line_are_handled():
    reply = "1: first\n1: again\n2: release\n26.10 is out\n"
    got = translate.parse_reply(reply, [1, 2])
    assert got == {1: "first", 2: "release 26.10 is out"}


def _passage_cues():
    return srt.parse(
        "1\n00:00:00,000 --> 00:00:04,000\nحصل طفرة في البرمجيات الحرة\n\n"
        "2\n00:00:04,000 --> 00:00:08,000\nلكن تظل مجموعة OnlyOffice الرائدة\n\n"
        "3\n00:00:08,000 --> 00:00:12,000\nفي التوافق مع Microsoft Office خلينا نجربه\n\n"
        "4\n00:00:20,000 --> 00:00:24,000\nالسلام عليكم أنا هنا\n\n"
        "5\n00:00:24,000 --> 00:00:28,000\nالفيديو برعاية OnlyOffice\n"
    )


def test_passages_are_cut_at_real_pauses():
    assert translate.passages(_passage_cues()) == [[0, 1, 2], [3, 4]]


def test_english_is_laid_back_where_the_arabic_was_spoken_and_names_stay_in_their_line():
    cues = _passage_cues()[:3]
    english = (
        "There was a leap in free software, but the OnlyOffice suite remains the leader in "
        "compatibility with Microsoft Office, so let's try it."
    )
    pieces = translate.lay_over(cues, english)
    assert " ".join(pieces) == english  # nothing is lost, nothing is repeated
    assert "OnlyOffice" in pieces[1] and "Microsoft Office" in pieces[2]
    assert all(pieces)  # every Arabic line has English


def test_sentence_mode_translates_passages_and_keeps_the_timing(fake_llm):
    cues = _passage_cues()
    seen = []

    def chat(prompt: str) -> str:
        seen.append(prompt)
        items = re.findall(r"^(\d+): .+$", prompt.split("Translate these passages:")[1], re.M)
        said = {
            "1": "There was a leap in free software, but the OnlyOffice suite remains the leader "
            "in compatibility with Microsoft Office, so let's try it.",
            "2": "Peace be upon you, I am here. The video is sponsored by OnlyOffice.",
        }
        return "\n".join(f"{n}: {said[n]}" for n in items)

    out, flagged = translate.translate_cues(cues, chat, [], "", mode="sentences")
    assert len(seen) == 1  # both passages went in one go
    assert flagged == []
    text = " ".join(c.text for c in out)
    assert "Microsoft Office" in text and text.endswith("sponsored by OnlyOffice.")
    assert out[0].start == 0 and out[-1].end == 28  # the Arabic timing is kept
    starts = [c.start for c in out]
    assert 20 in starts and not any(12 < t < 20 for t in starts)  # the pause stays a pause


def test_a_name_that_is_missing_makes_the_model_try_again_and_then_flags_it():
    cues = _passage_cues()[3:]
    calls = []

    def chat(prompt: str) -> str:
        calls.append(prompt)
        return "1: Peace be upon you, I am here. The video is sponsored by a company."

    _, flagged = translate.translate_cues(cues, chat, [], "", mode="sentences")
    assert len(calls) == 2  # the passage was asked again, alone
    assert flagged == [1, 2]  # the editor will show it


def test_names_and_numbers_are_checked_in_line_mode_too():
    cues = _passage_cues()[3:]
    _, flagged = translate.translate_cues(
        cues, lambda p: "1: peace be upon you, I am here\n2: the video is sponsored", [], ""
    )
    assert 2 in flagged


def test_split_marks_give_hints_only_when_usable():
    assert translate.split_marks("one two | three four five", 2) == ("one two three four five", [2])
    assert translate.split_marks("one two three", 2) == ("one two three", None)
    assert translate.split_marks("one | | two", 3) == ("one two", None)
    assert translate.split_marks("a b | c | d", 2)[1] is None


def test_lay_over_follows_the_models_marks():
    cues = [srt.Cue(0, 2, "واحد اتنين تلاتة"), srt.Cue(2, 4, "اربعة خمسة ستة")]
    plain = translate.lay_over(cues, "one two three four five six")
    marked = translate.lay_over(cues, "one two three four five six", hints=[2])
    assert plain == ["one two three", "four five six"]
    assert marked[0].split()[:2] == ["one", "two"] and len(marked[0].split()) <= 3
