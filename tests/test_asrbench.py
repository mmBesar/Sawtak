# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ASR comparison tool, tested with FAKE engines (small scripts) and real ffmpeg."""

import json
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from sawtak import asrbench, cli
from sawtak.asrbench import RunResult
from sawtak.errors import SawtakError

TEXT_A = "مرحبا بكم في قناة أخبار لينكس اليوم نتكلم عن Docker"
TEXT_B = "مرحبا بكم في قناة أخبار لينكس اليوم نتكلم عن دوكر"


def make_script(path, body):
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture
def wav(tmp_path):
    """A 2-second 48 kHz stereo file, like the real recordings."""
    path = tmp_path / "Sample-A.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
         "-ar", "48000", "-ac", "2", str(path)],
        check=True,
    )  # fmt: skip
    return path


@pytest.fixture
def fake_whisper(tmp_path):
    """Behaves like whisper-cli: writes <prefix>.srt and remembers its arguments."""
    return make_script(
        tmp_path / "whisper-cli",
        "import sys\n"
        "a = sys.argv\n"
        f"srt = '1\\n00:00:00,000 --> 00:00:02,000\\n ' + {TEXT_A!r} + '\\n'\n"
        "open(a[a.index('-of') + 1] + '.srt', 'w').write(srt)\n"
        "open(a[a.index('-of') + 1] + '.args', 'w').write(' '.join(a))\n",
    )


@pytest.fixture
def fake_audiocpp(tmp_path):
    """Behaves like audiocpp_cli: prints the transcript."""
    return make_script(
        tmp_path / "audiocpp_cli",
        f"import sys\nprint({TEXT_B!r})\nsys.stderr.write('loading model...\\n')\n",
    )


# ---- measuring programs --------------------------------------------------------


def test_run_measured_reports_time_cpu_and_memory(tmp_path):
    script = make_script(tmp_path / "work", "x = bytearray(30_000_000)\nprint('hi')\n")
    m = asrbench.run_measured([str(script)])
    assert m.returncode == 0
    assert m.stdout.strip() == "hi"
    assert m.seconds > 0
    assert m.peak_rss > 30_000_000


def test_run_measured_exit_code_and_missing_program(tmp_path):
    bad = make_script(tmp_path / "bad", "import sys\nsys.stderr.write('boom')\nsys.exit(3)\n")
    m = asrbench.run_measured([str(bad)])
    assert (m.returncode, m.stderr) == (3, "boom")
    assert asrbench.run_measured([str(tmp_path / "nope")]).returncode == 127


def test_run_measured_stops_a_run_that_takes_too_long(tmp_path):
    slow = make_script(tmp_path / "slow", "import time\ntime.sleep(30)\n")
    m = asrbench.run_measured([str(slow)], timeout=0.3)
    assert m.timed_out
    assert m.seconds < 5


# ---- audio and discovery ---------------------------------------------------------


def test_prepare_audio_converts_to_16k_mono(wav, tmp_path):
    out, seconds = asrbench.prepare_audio(wav, tmp_path / "work")
    assert seconds == pytest.approx(2.0, abs=0.1)
    info = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels",
         "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    assert info == "16000,1"


def test_find_binary_and_file_search_inside_folders(tmp_path, fake_whisper):
    deep = tmp_path / "ai" / "tools" / "bin"
    deep.mkdir(parents=True)
    exe = make_script(deep / "audiocpp_cli", "pass\n")
    (deep.parent / "model.gguf").write_text("x")
    assert asrbench.find_binary(["audiocpp_cli"], [tmp_path / "ai"]) == exe
    assert asrbench.find_file("model.gguf", [tmp_path / "ai"]) == deep.parent / "model.gguf"
    assert asrbench.find_binary(["does-not-exist"], [tmp_path / "ai"]) is None


def test_search_respects_depth_and_skips_hidden_folders(tmp_path):
    hidden = tmp_path / ".cache"
    hidden.mkdir()
    make_script(hidden / "audiocpp_cli", "pass\n")
    assert asrbench.find_binary(["audiocpp_cli"], [tmp_path]) is None


# ---- speed maths and report ----------------------------------------------------


def result(sample, variant, audio, seconds, ok=True, text=TEXT_A):
    return RunResult(sample, variant, audio, ok, seconds, seconds * 4, 2 * 1024**3, text)


def test_marginal_speed_removes_the_loading_time():
    runs = [result("short", "e", 20, 30.0), result("long", "e", 100, 110.0)]
    slope, startup = asrbench.marginal_speed(runs, "e")
    assert slope == pytest.approx(1.0)
    assert startup == pytest.approx(10.0)


def test_marginal_speed_needs_two_different_lengths():
    assert asrbench.marginal_speed([result("a", "e", 20, 30)], "e") is None
    close = [result("a", "e", 20, 30), result("b", "e", 22, 33)]
    assert asrbench.marginal_speed(close, "e") is None


def test_report_has_speed_agreement_diff_and_failures():
    results = [
        result("s1", "whisper", 20, 10, text=TEXT_A),
        result("s1", "qwencleo", 20, 40, text=TEXT_B),
        RunResult("s1", "broken", 20, False, 1, 1, 0, "", "exit code 2\nsome error"),
    ]
    report = asrbench.render_report(results, {"s1": 20.0}, {}, "12 cores")
    assert "Speed and memory" in report
    assert "[[ docker <> دوكر ]]" in report
    assert "Different words" in report
    assert "**FAILED**" in report and "some error" in report


def test_report_scores_against_a_corrected_text():
    results = [result("s1", "whisper", 20, 10, text=TEXT_A)]
    report = asrbench.render_report(results, {"s1": 20.0}, {"s1": TEXT_B}, "x")
    assert "Accuracy against your corrected text" in report
    assert "WER" in report


# ---- the whole thing -----------------------------------------------------------


def run_all(tmp_path, wav, whisper, audiocpp, **kw):
    model = tmp_path / "ggml-large-v3-turbo.bin"
    model.write_text("fake")
    cleo = tmp_path / "cleo"
    cleo.mkdir(exist_ok=True)
    args = dict(
        search=[], whisper_bin=whisper, whisper_model=model, audiocpp_bin=audiocpp,
        qwencleo_dir=cleo, threads=[2], backends=["cpu"], glossary=False,
        extra_whisper="", extra_audiocpp="", timeout=60, ref_dir=None, log=lambda _: None,
    )  # fmt: skip
    args.update(kw)
    return asrbench.run([wav], tmp_path / "out", **args)


def test_full_run_with_fake_engines(tmp_path, wav, fake_whisper, fake_audiocpp):
    report = run_all(tmp_path, wav, fake_whisper, fake_audiocpp).read_text(encoding="utf-8")
    assert "whisper-turbo-t2" in report and "qwencleo-cpu" in report
    assert "[[ docker <> دوكر ]]" in report
    data = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    assert {r["variant"] for r in data} == {"whisper-turbo-t2", "qwencleo-cpu"}
    assert all(r["ok"] for r in data)
    # The engines received the converted 16 kHz file and the Arabic language flags.
    args = (tmp_path / "out" / "raw" / "Sample-A.whisper-turbo-t2.args").read_text()
    assert "16k.wav" in args and "-l ar" in args and "-t 2" in args


def test_glossary_adds_a_prompt_variant(tmp_path, wav, fake_whisper, fake_audiocpp):
    report = run_all(tmp_path, wav, fake_whisper, fake_audiocpp, glossary=True)
    text = report.read_text(encoding="utf-8")
    assert "whisper-turbo-t2+glossary" in text
    args = (tmp_path / "out" / "raw" / "Sample-A.whisper-turbo-t2+glossary.args").read_text()
    assert "--prompt" in args


def test_a_failing_engine_does_not_stop_the_others(tmp_path, wav, fake_whisper):
    broken = make_script(tmp_path / "broken", "import sys\nsys.exit(1)\n")
    report = run_all(tmp_path, wav, fake_whisper, broken).read_text(encoding="utf-8")
    assert "**FAILED**" in report
    assert TEXT_A in report


def test_missing_engines_are_reported_not_crashed(tmp_path, wav):
    with pytest.raises(SawtakError, match="no engine"):
        asrbench.run(
            [wav], tmp_path / "out", search=[tmp_path / "empty"], whisper_bin=None,
            whisper_model=None, audiocpp_bin=None, qwencleo_dir=None, threads=[1],
            backends=["cpu"], glossary=False, extra_whisper="", extra_audiocpp="",
            timeout=5, ref_dir=None, log=lambda _: None,
        )  # fmt: skip


def test_reference_next_to_audio_is_used(tmp_path, wav, fake_whisper, fake_audiocpp):
    (tmp_path / "Sample-A.ref.txt").write_text(TEXT_B, encoding="utf-8")
    text = run_all(tmp_path, wav, fake_whisper, fake_audiocpp).read_text(encoding="utf-8")
    assert "Accuracy against your corrected text" in text


def test_cli_command_end_to_end(tmp_path, wav, fake_whisper, fake_audiocpp, capsys):
    model = tmp_path / "ggml-large-v3-turbo.bin"
    model.write_text("fake")
    (tmp_path / "cleo").mkdir()
    code = cli.main([
        "asr-bench", str(wav), "--out", str(tmp_path / "o"),
        "--whisper-bin", str(fake_whisper), "--whisper-model", str(model),
        "--audiocpp-bin", str(fake_audiocpp), "--qwencleo-dir", str(tmp_path / "cleo"),
        "--threads", "2",
    ])  # fmt: skip
    assert code == 0
    assert "Report written" in capsys.readouterr().out
    assert (tmp_path / "o" / "report.md").is_file()


# ---- robustness fixes ----------------------------------------------------------


def test_audiocpp_header_lines_are_stripped_from_the_transcript():
    out = "family=qwen3_asr\ntask=asr\nmode=offline\ntext_output=مرحبا بكم\n"
    assert asrbench.strip_audiocpp_header(out) == "مرحبا بكم"
    # Plain transcripts (no header) pass through unchanged.
    assert asrbench.strip_audiocpp_header("hello\nworld\n") == "hello\nworld"


def test_a_program_built_for_another_cpu_is_not_chosen(tmp_path):
    # A fake ELF file whose machine field says "some other architecture".
    other = 62 if _machine() == 183 else 183
    fake = tmp_path / "whisper-cli"
    head = bytearray(64)
    head[:4] = bytes([0x7F]) + b"ELF"
    head[5] = 1  # little endian
    head[18:20] = other.to_bytes(2, "little")
    fake.write_bytes(bytes(head))
    fake.chmod(0o755)
    assert not asrbench.runs_on_this_machine(fake)
    assert asrbench.find_binary(["whisper-cli"], [tmp_path]) is None


def test_scripts_still_count_as_runnable(fake_whisper):
    assert asrbench.runs_on_this_machine(fake_whisper)


def test_failure_keeps_the_exact_command(tmp_path, wav, fake_whisper):
    broken = make_script(tmp_path / "broken", "import sys\nsys.exit(3)\n")
    run_all(tmp_path, wav, fake_whisper, broken)
    data = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    bad = [r for r in data if not r["ok"]][0]
    assert "broken" in bad["command"] and "exit code 3" in bad["error"]


def _machine() -> int:
    import platform

    return {"x86_64": 62, "aarch64": 183, "arm64": 183}.get(platform.machine(), 0)


def test_srt_reference_is_read_as_plain_text(tmp_path, wav):
    (tmp_path / "Sample-A.ref.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\n مرحبا بكم\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\n يا جماعة\n",
        encoding="utf-8",
    )
    assert asrbench.load_refs([wav], None) == {"Sample-A": "مرحبا بكم\nيا جماعة"}


def test_whisper_is_run_with_timestamps_and_srt_output(tmp_path, wav, fake_whisper, fake_audiocpp):
    run_all(tmp_path, wav, fake_whisper, fake_audiocpp)
    args = (tmp_path / "out" / "raw" / "Sample-A.whisper-turbo-t2.args").read_text()
    # -nt (no timestamps) made Whisper drop sentences, so it must never be used.
    assert "-osrt" in args and "-nt" not in args.split()


# ---- scoring against a reference (YouTube captions) ------------------------------

YT = """1
00:00:00,000 --> 00:00:02,000
إصدار جديد من توزيعة المفضلة

2
00:00:02,000 --> 00:00:04,000
فيدورا، وأهم توزيعات لينكس

3
00:00:60,000 --> 00:00:62,000
هذا خارج المقطع
"""


def test_parse_clip():
    assert asrbench.parse_clip("120,180") == (120.0, 180.0)
    assert asrbench.parse_clip("2:00,3:00") == (120.0, 180.0)
    for bad in ("120", "a,b", "5,0", "-1,10"):
        with pytest.raises(SawtakError):
            asrbench.parse_clip(bad)


def test_the_reference_is_cut_to_the_clip():
    cut = asrbench.srt_slice(YT, 0, 10)
    assert "فيدورا" in cut and "خارج" not in cut
    assert asrbench.srt_slice(YT, 55, 10).strip() == "هذا خارج المقطع"


def test_break_scores_reward_matching_breaks():
    ref = "إصدار جديد\nمن توزيعة\nالمفضلة فيدورا"
    same = asrbench.break_scores(ref, ref)
    assert same == (1.0, 1.0)
    one_line = asrbench.break_scores(ref, "إصدار جديد من توزيعة المفضلة فيدورا")
    assert one_line == (0.0, 0.0)  # no breaks to compare
    shifted = asrbench.break_scores(ref, "إصدار\nجديد من توزيعة\nالمفضلة فيدورا")
    assert shifted[0] < 1.0 and shifted[1] < 1.0
    # a wrong word does not break the matching of the others
    reworded = asrbench.break_scores(ref, "إصدار جديد\nمن توزيعه\nالمفضلة فيدورا")
    assert reworded == (1.0, 1.0)


def test_shape_counts_punctuation_and_long_lines():
    sh = asrbench.shape("مرحبا بكم، في القناة.\nسطر")
    assert sh["commas"] > 0 and sh["stops"] > 0 and sh["lines"] == 2
    long = asrbench.shape("ك" * 60)
    assert long["too_long"] == 1.0


def test_several_models_get_their_own_names_and_beams(tmp_path):
    a, b = tmp_path / "ggml-large-v3-turbo-q8_0.bin", tmp_path / "ggml-large-v3.bin"
    names = [
        v.name for v in asrbench.whisper_variants(Path("w"), [a, b], [8], [("", "")], [], [1, 5])
    ]
    assert names == [
        "whisper-large-v3-turbo-q8_0-t8-b1", "whisper-large-v3-turbo-q8_0-t8-b5",
        "whisper-large-v3-t8-b1", "whisper-large-v3-t8-b5",
    ]  # fmt: skip
    one = asrbench.whisper_variants(Path("w"), a, [8], [("", "")], [])
    assert [v.name for v in one] == ["whisper-turbo-t8"]  # the old name is kept


def test_full_run_with_a_youtube_reference_and_a_clip(tmp_path, wav, fake_whisper, fake_audiocpp):
    ref = tmp_path / "yt.srt"
    ref.write_text(YT, encoding="utf-8")
    report = run_all(
        tmp_path, wav, fake_whisper, fake_audiocpp, ref_file=ref, clip=(0.0, 5.0), beams=[5]
    ).read_text(encoding="utf-8")
    assert "Accuracy against your corrected text" in report
    assert "Punctuation (per 100 words)" in report and "**reference**" in report
    assert "whisper-turbo-t2-b5" in report
    args = (tmp_path / "out" / "raw" / "Sample-A.whisper-turbo-t2-b5.args").read_text()
    assert "-bs 5" in args


def test_a_youtube_sbv_reference_is_read_and_cut_to_the_clip(tmp_path):
    ref = tmp_path / "yt.sbv"
    ref.write_text(
        "0:00:01.000,0:00:03.000\nداخل\n\n0:01:00.000,0:01:02.000\nخارج\n", encoding="utf-8"
    )
    refs = asrbench.load_refs([tmp_path / "a.wav"], None, ref, (0.0, 10.0))
    assert refs == {"a": "داخل"}


def test_vocabulary_prompt_adds_a_variant(tmp_path, wav, fake_whisper, fake_audiocpp):
    report = run_all(
        tmp_path, wav, fake_whisper, fake_audiocpp, vocab_text="Names: Fedora, Btrfs."
    ).read_text(encoding="utf-8")
    assert "whisper-turbo-t2+vocab" in report
    args = (tmp_path / "out" / "raw" / "Sample-A.whisper-turbo-t2+vocab.args").read_text()
    assert "--prompt" in args


def test_rescore_uses_the_saved_runs_and_another_answer_key(
    tmp_path, wav, fake_whisper, fake_audiocpp
):
    run_all(tmp_path, wav, fake_whisper, fake_audiocpp)
    key = tmp_path / "mine.srt"
    key.write_text("1\n00:00:00,000 --> 00:00:04,000\nدوكر\n", encoding="utf-8")
    target = asrbench.rescore(tmp_path / "out", key, None, log=lambda _: None)
    text = target.read_text(encoding="utf-8")
    assert target.name == "report-mine.md"
    assert "Accuracy against your corrected text" in text and "Punctuation" in text
    with pytest.raises(SawtakError):
        asrbench.rescore(tmp_path / "nowhere", key)
