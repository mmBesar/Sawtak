# SPDX-License-Identifier: AGPL-3.0-or-later
"""`sawtak asr-bench`: run the speech engines on the SAME audio and compare them.

For every audio file and every engine setting it records how long the run took,
how much CPU and RAM it used, and the transcript. The report then shows where the
engines disagree, word by word, so a human can judge them on real channel audio.

Engines are existing programs that this tool only calls:
  - whisper.cpp   (`whisper-cli` + a ggml model)
  - audio.cpp     (`audiocpp_cli`, Qwen3-ASR family, used for QwenCleo)
Nothing here touches the network.
"""

from __future__ import annotations

import difflib
import json
import os
import platform
import shlex
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from . import srt as srt_mod
from . import textnorm
from .errors import SawtakError

GIB = 1024**3


def _say(message: str) -> None:
    """Print at once, even when the output goes to a file (nohup ... > log)."""
    print(message, flush=True)


# A few terms from the channel. Whisper can take them as a "prompt" that nudges it
# to spell these words the way you do. Used only when you pass --glossary.
GLOSSARY = (
    "أخبار لينكس: فيدورا، ووركستيشن، جنوم، كي دي اي، أر بي إم، دي إن إف، "
    "أناكوندا، ستراتيز، كوكبيت، كيك ستارت، أوبونتو، ديبيان، دوكر، "
    "راسبيري باي، أورانج باي، جيت هب، لينكس."
)


# ---- finding programs and models on disk ----------------------------------------


def _walk(roots: list[Path], max_depth: int):
    """Walk folders down to max_depth, skipping hidden ones."""
    for root in roots:
        root = Path(root).expanduser()
        if not root.is_dir():
            continue
        base = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            if len(Path(dirpath).parts) - base >= max_depth:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            yield Path(dirpath), filenames


# ELF "machine" numbers of the CPU types we may meet.
_ELF_MACHINES = {"x86_64": 62, "amd64": 62, "aarch64": 183, "arm64": 183, "riscv64": 243}


def runs_on_this_machine(path: Path) -> bool:
    """False for a program built for another CPU type (an x86 build on an ARM board)."""
    want = _ELF_MACHINES.get(platform.machine().lower())
    try:
        with path.open("rb") as fh:
            head = fh.read(20)
    except OSError:
        return False
    if want is None or len(head) < 20 or head[:4] != bytes([0x7F]) + b"ELF":
        return True  # a script, or a CPU type we do not know: let the system decide
    order = "little" if head[5] == 1 else "big"
    return int.from_bytes(head[18:20], order) == want


def find_binary(names: list[str], roots: list[Path], max_depth: int = 6) -> Path | None:
    """A program that can run HERE, on PATH or inside the given folders."""
    for name in names:
        found = shutil.which(name)
        if found and runs_on_this_machine(Path(found)):
            return Path(found)
    for folder, files in _walk(roots, max_depth):
        for name in names:
            candidate = folder / name
            if name in files and os.access(candidate, os.X_OK) and runs_on_this_machine(candidate):
                return candidate
    return None


def find_file(name: str, roots: list[Path], max_depth: int = 6) -> Path | None:
    for folder, files in _walk(roots, max_depth):
        if name in files:
            return folder / name
    return None


# ---- audio preparation ---------------------------------------------------------


def probe_duration(path: Path) -> float:
    """Length of an audio file in seconds."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    try:
        return float(out.stdout.strip())
    except ValueError as exc:
        raise SawtakError(f"cannot read the length of {path}: {out.stderr.strip()}") from exc


def parse_clip(text: str) -> tuple[float, float]:
    """ "START,LENGTH" -> (start, length) in seconds. Each part is seconds or mm:ss, e.g. 120,180
    or 2:00,3:00 (a clip of 3 minutes starting at minute 2)."""

    def secs(part: str) -> float:
        bits = [float(b) for b in part.strip().split(":")]
        return sum(b * 60**i for i, b in enumerate(reversed(bits)))

    pieces = text.split(",")
    try:
        if len(pieces) != 2:
            raise ValueError
        start, length = secs(pieces[0]), secs(pieces[1])
    except ValueError:
        raise SawtakError(
            "--clip looks like 120,180 (start and length; seconds or mm:ss)"
        ) from None
    if start < 0 or length <= 0:
        raise SawtakError("--clip needs a start of 0 or more and a length above 0")
    return start, length


def prepare_audio(
    src: Path, workdir: Path, clip: tuple[float, float] | None = None
) -> tuple[Path, float]:
    """Convert to 16 kHz mono WAV (what the engines expect). Returns (file, seconds).
    With `clip` = (start, length) only that part is kept."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise SawtakError("ffmpeg and ffprobe are needed to prepare the audio")
    workdir.mkdir(parents=True, exist_ok=True)
    out = workdir / f"{src.stem}.16k.wav"
    window = ["-ss", str(clip[0]), "-t", str(clip[1])] if clip else []
    done = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *window, "-i", str(src), "-ar", "16000", "-ac", "1",
         "-c:a", "pcm_s16le", str(out)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise SawtakError(f"ffmpeg could not convert {src}: {done.stderr.strip()}")
    return out, probe_duration(out)


# ---- running and measuring a program ---------------------------------------------


@dataclass
class Measured:
    returncode: int
    seconds: float
    cpu_seconds: float
    peak_rss: int  # bytes
    stdout: str
    stderr: str
    timed_out: bool = False


def run_measured(cmd: list[str], timeout: float | None = None) -> Measured:
    """Run a program and measure wall time, CPU time and peak RAM (from the kernel)."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.monotonic()
        try:
            proc = subprocess.Popen(cmd, stdout=out, stderr=err, stdin=subprocess.DEVNULL)
        except OSError as exc:
            return Measured(127, 0.0, 0.0, 0, "", f"cannot start {cmd[0]}: {exc}")
        timed_out = False
        while True:
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if timeout and time.monotonic() - start > timeout:
                proc.kill()
                pid, status, usage = os.wait4(proc.pid, 0)
                timed_out = True
                break
            time.sleep(0.02)
        seconds = time.monotonic() - start
        proc.returncode = os.waitstatus_to_exitcode(status)
        out.seek(0)
        err.seek(0)
        return Measured(
            returncode=proc.returncode,
            seconds=seconds,
            cpu_seconds=usage.ru_utime + usage.ru_stime,
            peak_rss=usage.ru_maxrss * 1024,  # Linux reports kilobytes
            stdout=out.read().decode("utf-8", errors="replace"),
            stderr=err.read().decode("utf-8", errors="replace"),
            timed_out=timed_out,
        )


# ---- the engine settings we compare -----------------------------------------------


@dataclass(frozen=True)
class Variant:
    name: str
    build: Callable[[Path, Path], list[str]]  # (wav, output prefix) -> command line
    text_in_file: bool  # True: an SRT is written to <prefix>.srt; False: text is printed


def model_label(model: Path) -> str:
    """Short name of a ggml model file: ggml-large-v3-turbo-q8_0.bin -> large-v3-turbo-q8_0."""
    stem = model.stem
    return stem[5:] if stem.startswith("ggml-") else stem


def whisper_variants(
    binary: Path,
    models: Path | list[Path],
    threads: list[int],
    prompts: list[tuple[str, str]],
    extra: list[str],
    beams: list[int] | None = None,
) -> list[Variant]:
    """One variant per model x threads x prompt x beam size. A single model keeps the short
    old name (`whisper-turbo-t8`), several models are named after their files."""
    model_list = [models] if isinstance(models, Path) else list(models)
    variants: list[Variant] = []
    for model in model_list:
        # the old name when it is the one turbo file, so earlier reports still compare
        tag = "turbo" if len(model_list) == 1 else model_label(model)
        for t in threads:
            for beam in beams or [0]:
                for label, prompt in prompts:

                    def build(wav, prefix, model=model, t=t, beam=beam, prompt=prompt):
                        cmd = [str(binary), "-m", str(model), "-f", str(wav), "-l", "ar",
                               "-t", str(t), "-osrt", "-of", str(prefix), "-np"]  # fmt: skip
                        if beam:
                            cmd += ["-bs", str(beam)]
                        if prompt:
                            cmd += ["--prompt", prompt]
                        return cmd + extra

                    name = f"whisper-{tag}-t{t}" + (f"-b{beam}" if beam else "") + label
                    variants.append(Variant(name, build, text_in_file=True))
    return variants


def audiocpp_variants(
    binary: Path, model_dir: Path, backends: list[str], extra: list[str]
) -> list[Variant]:
    variants: list[Variant] = []
    for backend in backends:

        def build(wav, prefix, backend=backend):
            cmd = [str(binary), "--task", "asr", "--family", "qwen3_asr", "--model", str(model_dir),
                   "--backend", backend, "--audio", str(wav), "--language", "Arabic"]  # fmt: skip
            return cmd + extra

        variants.append(Variant(f"qwencleo-{backend}", build, text_in_file=False))
    return variants


# audio.cpp prints a few "key=value" status lines before the transcript.
_HEADER_KEYS = ("family=", "task=", "mode=", "backend=", "model=", "text_output=")


def strip_audiocpp_header(stdout: str) -> str:
    """Keep only the transcript from audio.cpp's stdout.

    Header lines look like `family=qwen3_asr`; `text_output=<text>` carries the transcript
    itself on the same line, so we keep what follows the `=`.
    """
    kept: list[str] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("text_output="):
            stripped = stripped[len("text_output=") :]
        elif stripped.startswith(_HEADER_KEYS):
            continue
        if stripped:
            kept.append(stripped)
    return "\n".join(kept).strip()


# ---- running the whole comparison -----------------------------------------------


@dataclass
class RunResult:
    sample: str
    variant: str
    audio_seconds: float
    ok: bool
    seconds: float
    cpu_seconds: float
    peak_rss: int
    text: str
    error: str = ""
    command: str = ""  # the exact command line that was run


def run_bench(
    samples: list[Path],
    variants: list[Variant],
    out_dir: Path,
    timeout: float | None,
    log: Callable[[str], None] = _say,
    clip: tuple[float, float] | None = None,
) -> tuple[list[RunResult], dict[str, float]]:
    """Run every variant on every sample. Returns the results and each sample's length."""
    results: list[RunResult] = []
    durations: dict[str, float] = {}
    for sample in samples:
        wav, seconds = prepare_audio(sample, out_dir / "work", clip)
        durations[sample.stem] = seconds
        for variant in variants:
            raw = out_dir / "raw"
            raw.mkdir(parents=True, exist_ok=True)
            prefix = raw / f"{sample.stem}.{variant.name}"
            log(f"  {sample.stem}  [{variant.name}]  running ...")
            argv = variant.build(wav, prefix)
            command = shlex.join(argv)
            m = run_measured(argv, timeout)
            (raw / f"{prefix.name}.stdout.txt").write_text(m.stdout, encoding="utf-8")
            (raw / f"{prefix.name}.stderr.txt").write_text(m.stderr, encoding="utf-8")
            if variant.text_in_file:
                try:
                    text = srt_to_text(Path(f"{prefix}.srt").read_text(encoding="utf-8"))
                except OSError:
                    text = ""
            else:
                text = strip_audiocpp_header(m.stdout)
            ok = m.returncode == 0 and bool(text)
            error = ""
            if not ok:
                tail = "\n".join(m.stderr.strip().splitlines()[-15:])
                reason = "timed out" if m.timed_out else f"exit code {m.returncode}"
                error = f"{reason}{'' if text else ', no transcript'}\n{tail}".strip()
            results.append(RunResult(sample.stem, variant.name, seconds, ok, m.seconds,
                                     m.cpu_seconds, m.peak_rss, text, error, command))  # fmt: skip
            log(
                f"  {sample.stem}  [{variant.name}]  {'ok' if ok else 'FAILED'} in {m.seconds:.1f}s"
            )
            if not ok:  # show why right away, not only in the report
                log("    reason: " + (error.replace("\n", "\n            ") or "unknown"))
                log(f"    command: {command}")
    return results, durations


# ---- the report ----------------------------------------------------------------


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def marginal_speed(results: list[RunResult], variant: str) -> tuple[float, float] | None:
    """Speed with the model-loading time removed, from a short and a long sample.

    Returns (seconds per audio second, estimated fixed start-up seconds), or None if
    there are not two successful runs of clearly different length.
    """
    runs = sorted(
        (r for r in results if r.variant == variant and r.ok), key=lambda r: r.audio_seconds
    )
    if len(runs) < 2 or runs[-1].audio_seconds - runs[0].audio_seconds < 5:
        return None
    short, long_ = runs[0], runs[-1]
    slope = (long_.seconds - short.seconds) / (long_.audio_seconds - short.audio_seconds)
    return slope, short.seconds - slope * short.audio_seconds


def machine_summary() -> str:
    mem = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            mem[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    total, free = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
    ram = f"RAM {total / GIB:.1f} GiB total, {free / GIB:.1f} GiB free at start"
    return f"{os.cpu_count()} cores, {ram}"


def render_report(
    results: list[RunResult],
    durations: dict[str, float],
    refs: dict[str, str],
    machine: str,
) -> str:
    ok = [r for r in results if r.ok]
    out = [
        "# Sawtak ASR comparison",
        "",
        f"Date: {datetime.now():%Y-%m-%d %H:%M}",
        f"Machine: {machine}",
        "",
    ]

    out += ["## Speed and memory", "",
            "RTF = run time / audio length (below 1.0 is faster than real time). "
            "CPU/wall is roughly how many cores were busy. The first run of each engine "
            "includes reading the model from disk.", ""]  # fmt: skip
    rows = []
    for r in results:
        rtf = r.seconds / r.audio_seconds if r.audio_seconds else 0
        busy = r.cpu_seconds / r.seconds if r.seconds else 0
        rows.append([r.sample, r.variant, "yes" if r.ok else "**FAILED**", f"{r.seconds:.1f}",
                     f"{rtf:.2f}", f"{busy:.1f}", f"{r.peak_rss / GIB:.2f} GiB"])  # fmt: skip
    out += [_table(["Sample", "Engine", "OK", "Wall s", "RTF", "CPU/wall", "Peak RAM"], rows), ""]

    marginal = []
    for name in dict.fromkeys(r.variant for r in results):
        m = marginal_speed(results, name)
        if m:
            marginal.append([name, f"{m[0]:.2f}", f"{max(m[1], 0):.1f}"])
    if marginal:
        out += ["## Speed without model loading", "",
                "Computed from the short and the long sample. Rough: a cold disk cache on the "
                "first run can distort it.", "",
                _table(["Engine", "Seconds per audio second", "Estimated start-up s"], marginal),
                ""]  # fmt: skip

    if refs:
        rows = []
        scored = [r for r in ok if r.sample in refs]
        for r in sorted(scored, key=lambda r: (r.sample, textnorm.wer(refs[r.sample], r.text))):
            rows.append([r.sample, r.variant, f"{textnorm.wer(refs[r.sample], r.text):.1%}",
                         f"{textnorm.cer(refs[r.sample], r.text):.1%}",
                         f"{r.seconds / 60:.1f} min"])  # fmt: skip
        if rows:
            out += ["## Accuracy against your corrected text", "",
                    "Best first. Diacritics, punctuation and alef/ya/ta-marbuta spellings are "
                    "ignored. WER = share of words that are wrong.", "",
                    _table(["Sample", "Engine", "WER", "CER", "Time"], rows), ""]  # fmt: skip

        rows = []
        for sample in dict.fromkeys(r.sample for r in scored):
            sh = shape(refs[sample])
            rows.append([sample, "**reference**", f"{sh['commas']:.1f}", f"{sh['stops']:.1f}"])
            for r in (x for x in scored if x.sample == sample):
                sh = shape(r.text)
                rows.append([sample, r.variant, f"{sh['commas']:.1f}", f"{sh['stops']:.1f}"])
        if rows:
            out += ["## Punctuation (per 100 words)", "",
                    "Commas and full stops / question marks in the text. The reference row is "
                    "what the answer key itself has. (Line breaks are not scored yet: the "
                    "raw whisper lines and a caption block are not the same thing.)", "",
                    _table(["Sample", "Engine", "Commas", "Stops"], rows), ""]  # fmt: skip

    for sample in durations:
        runs = [r for r in ok if r.sample == sample]
        out += [f"## Sample: {sample}  ({durations[sample]:.0f} s)", ""]
        if len(runs) >= 2:
            rows = []
            for i, a in enumerate(runs):
                for b in runs[i + 1 :]:
                    rows.append(
                        [a.variant, b.variant, f"{textnorm.difference(a.text, b.text):.1%}"]
                    )
            out += ["Share of words the engines disagree on:", "",
                    _table(["A", "B", "Different words"], rows), ""]  # fmt: skip
        for r in runs:
            out += [f"### {r.variant}", "", r.text, ""]
        if len(runs) >= 2:
            base = runs[0]
            for other in runs[1:]:
                out += [f"### Where {base.variant} and {other.variant} disagree", "",
                        "Shared text is plain. [[ first <> second ]] marks a disagreement.", "",
                        textnorm.diff_markup(base.text, other.text), ""]  # fmt: skip

    failed = [r for r in results if not r.ok]
    if failed:
        out += ["## Failures", ""]
        for r in failed:
            out += [f"### {r.sample} / {r.variant}", "", "```", r.error or "no details"]
            out += [f"command: {r.command}", "```", ""] if r.command else ["```", ""]
    return "\n".join(out)


def srt_to_text(srt: str) -> str:
    """Plain text of an .srt file: drops the numbers and the time lines."""
    keep = [
        line.strip()
        for line in srt.splitlines()
        if line.strip() and not line.strip().isdigit() and "-->" not in line
    ]
    return "\n".join(keep)


def srt_slice(srt_text: str, start: float, length: float) -> str:
    """The lines of an SRT that are spoken inside [start, start+length): a subtitle belongs to
    the window when its middle falls inside it."""
    keep = []
    for cue in srt_mod.parse(srt_text):
        if start <= (cue.start + cue.end) / 2 < start + length:
            keep.append(cue.text)
    return "\n".join(keep)


def _lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if textnorm.words(ln)]


def break_scores(reference: str, hypothesis: str) -> tuple[float, float]:
    """How well the line breaks of `hypothesis` match the reference's (both texts have one
    subtitle line per text line). Words are matched first, then every reference break is
    looked up: (recall, precision), or (0, 0) when there is nothing to compare.
    recall = share of the reference's breaks that the hypothesis also has;
    precision = share of the hypothesis' breaks that the reference also has."""

    def flat(lines: list[str]) -> tuple[list[str], set[int]]:
        out: list[str] = []
        ends: set[int] = set()
        for ln in lines:
            out += textnorm.words(ln)
            ends.add(len(out))  # a break after this many words
        ends.discard(len(out))  # the last line is not a break
        return out, ends

    ref_words, ref_ends = flat(_lines(reference))
    hyp_words, hyp_ends = flat(_lines(hypothesis))
    if not ref_ends or not hyp_ends:
        return 0.0, 0.0
    # map word positions of the hypothesis onto the reference through the matched words
    pos: dict[int, int] = {}
    for i, j, n in difflib.SequenceMatcher(
        None, ref_words, hyp_words, autojunk=False
    ).get_matching_blocks():
        for k in range(n):
            pos[j + k + 1] = i + k + 1
    hit_ref = {pos[e] for e in hyp_ends if e in pos and pos[e] in ref_ends}
    hit_hyp = sum(1 for e in hyp_ends if e in pos and pos[e] in ref_ends)
    return len(hit_ref) / len(ref_ends), hit_hyp / len(hyp_ends)


_COMMAS = "،,؛;"
_STOPS = ".?!؟"


def shape(text: str, max_chars: int = 42) -> dict[str, float]:
    """Numbers that describe how a transcript reads: commas and full stops per 100 words,
    average line length, and the share of lines longer than `max_chars`."""
    lines = _lines(text)
    n_words = sum(len(textnorm.words(ln)) for ln in lines) or 1
    lengths = [len(ln.strip()) for ln in lines] or [0]
    return {
        "commas": 100 * sum(text.count(c) for c in _COMMAS) / n_words,
        "stops": 100 * sum(text.count(c) for c in _STOPS) / n_words,
        "avg_line": sum(lengths) / len(lengths),
        "too_long": sum(1 for n in lengths if n > max_chars) / len(lengths),
        "lines": float(len(lengths)),
    }


def load_refs(
    samples: list[Path],
    ref_dir: Path | None,
    ref_file: Path | None = None,
    clip: tuple[float, float] | None = None,
) -> dict[str, str]:
    """Corrected transcripts: --ref FILE (one audio file only), else <name>.ref.txt or
    <name>.ref.srt (or .sbv, YouTube's format) next to the audio (or in ref_dir). With `clip`,
    an SRT is cut to the same window as the audio; a plain text file cannot be cut, so it must
    already be that part."""
    refs: dict[str, str] = {}
    for s in samples:
        folder = ref_dir or s.parent
        found = ref_file if ref_file else None
        if found is None:
            for cand in (folder / f"{s.stem}.ref{ext}" for ext in (".txt", ".srt", ".sbv")):
                if cand.is_file():
                    found = cand
                    break
        if found is None:
            continue
        raw = found.read_bytes()
        text = srt_mod.decode(raw)
        if found.suffix.lower() in (".srt", ".sbv"):
            text = srt_mod.format(srt_mod.parse(text))  # .sbv (YouTube) becomes plain SRT
            refs[s.stem] = srt_slice(text, *clip) if clip else srt_to_text(text)
        else:
            refs[s.stem] = text
    return refs


def run(
    audio: list[Path],
    out_dir: Path,
    *,
    search: list[Path],
    whisper_bin: Path | None,
    whisper_model: Path | list[Path] | None,
    audiocpp_bin: Path | None,
    qwencleo_dir: Path | None,
    threads: list[int],
    backends: list[str],
    glossary: bool,
    extra_whisper: str,
    extra_audiocpp: str,
    timeout: float | None,
    ref_dir: Path | None,
    only: str = "both",
    log: Callable[[str], None] = _say,
    vocab_text: str = "",
    ref_file: Path | None = None,
    clip: tuple[float, float] | None = None,
    beams: list[int] | None = None,
) -> Path:
    """Find the engines, run them, write report.md and results.json. Returns the report path."""
    for a in audio:
        if not a.is_file():
            raise SawtakError(f"audio file not found: {a}")
    roots = [Path.cwd(), *search]

    wbin = whisper_bin or find_binary(["whisper-cli", "whisper-cpp"], roots)
    if isinstance(whisper_model, Path):
        wmodels = [whisper_model]
    elif whisper_model:
        wmodels = list(whisper_model)
    else:
        found_model = find_file("ggml-large-v3-turbo.bin", roots)
        wmodels = [found_model] if found_model else []
    for m in wmodels:
        if not m.is_file():
            raise SawtakError(f"whisper model not found: {m}")
    wmodel = wmodels[0] if wmodels else None
    abin = audiocpp_bin or find_binary(["audiocpp_cli"], roots)
    cleo = qwencleo_dir
    if cleo is None:
        gguf = find_file("qwencleo-asr-q8_0.gguf", roots)
        cleo = gguf.parent if gguf else None

    prompts = [("", "")] + ([("+glossary", GLOSSARY)] if glossary else [])
    if vocab_text:  # the hint Sawtak itself gives Whisper (your vocabulary list)
        prompts.append(("+vocab", vocab_text))
    variants: list[Variant] = []
    if only == "qwencleo":
        pass  # whisper was not asked for
    elif wbin and wmodel:
        log(f"whisper program: {wbin}\nwhisper model(s): {', '.join(str(m) for m in wmodels)}")
        variants += whisper_variants(
            wbin, wmodels, threads, prompts, shlex.split(extra_whisper), beams
        )
    else:
        log(f"skipping whisper: program={wbin or 'NOT FOUND (use --whisper-bin)'}, "
            f"model={wmodel or 'NOT FOUND (use --whisper-model)'}")  # fmt: skip
    if only == "whisper":
        pass  # QwenCleo was not asked for
    elif abin and cleo:
        log(f"audio.cpp program: {abin}\nQwenCleo folder:   {cleo}")
        variants += audiocpp_variants(abin, cleo, backends, shlex.split(extra_audiocpp))
    else:
        log(f"skipping QwenCleo: audiocpp_cli={abin or 'NOT FOUND (use --audiocpp-bin)'}, "
            f"model folder={cleo or 'NOT FOUND (use --qwencleo-dir)'}")  # fmt: skip
    if not variants:
        raise SawtakError("no engine could be started; see the messages above (add --search DIR)")

    log("Engines that will run:")
    for v in variants:
        log(f"  - {v.name}")
    out_dir.mkdir(parents=True, exist_ok=True)
    results, durations = run_bench(audio, variants, out_dir, timeout, log, clip)
    refs = load_refs(audio, ref_dir, ref_file, clip)
    report = render_report(results, durations, refs, machine_summary())
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    (out_dir / "results.json").write_text(
        json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out_dir / "report.md"


def rescore(
    out_dir: Path,
    ref_file: Path,
    clip: tuple[float, float] | None = None,
    log: Callable[[str], None] = _say,
) -> Path:
    """Score the transcripts of an earlier run against ANOTHER answer key, without running
    any engine again. Writes report-<name of the key>.md next to the first report."""
    results_file = out_dir / "results.json"
    if not results_file.is_file():
        raise SawtakError(f"no results.json in {out_dir}: run asr-bench first")
    data = json.loads(results_file.read_text(encoding="utf-8"))
    results = [RunResult(**row) for row in data]
    durations = {r.sample: r.audio_seconds for r in results}
    refs = load_refs([Path(f"{name}.wav") for name in durations], None, ref_file, clip)
    report = render_report(results, durations, refs, machine_summary())
    target = out_dir / f"report-{ref_file.stem}.md"
    target.write_text(report, encoding="utf-8")
    log(f"scored {len(results)} earlier runs against {ref_file.name}")
    return target
