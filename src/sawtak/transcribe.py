# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 1: audio or video in, Arabic subtitles out.

    prepare     ffmpeg turns any file into 16 kHz mono audio
    transcribe  whisper.cpp (with Silero voice detection) writes an SRT, with progress
    terms       the term dictionary fixes the English words (and reports every change)
    write       ar.auto.srt, changes.json

These are the settings we measured on real channel audio (see `sawtak asr-bench`):
timestamps ON (turning them off made Whisper drop sentences), VAD ON, 8 threads.
"""

from __future__ import annotations

import fnmatch
import json
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import srt, terms
from .asrbench import _walk, find_binary, find_file, probe_duration
from .errors import SawtakError
from .jobs import JobStore

_PROGRESS = re.compile(r"progress\s*=\s*(\d+)\s*%")


@dataclass
class Engines:
    """Where the speech engine and its models are, and how to run them."""

    whisper_bin: Path
    whisper_model: Path
    vad_model: Path | None = None
    threads: int = 8
    extra: list[str] = field(default_factory=list)

    @classmethod
    def find(
        cls,
        search: list[Path],
        whisper_bin: Path | None = None,
        whisper_model: Path | None = None,
        vad_model: Path | None = None,
        threads: int = 8,
        extra: list[str] | None = None,
    ) -> Engines:
        roots = [Path.cwd(), *search]
        binary = whisper_bin or find_binary(["whisper-cli", "whisper-cpp"], roots)
        model = whisper_model or find_file("ggml-large-v3-turbo.bin", roots)
        vad = vad_model or _find_glob("*silero*.bin", roots)
        missing = []
        if not binary:
            missing.append("whisper-cli (use --whisper-bin or --search DIR)")
        if not model:
            missing.append("ggml-large-v3-turbo.bin (use --whisper-model or --search DIR)")
        if missing:
            raise SawtakError("not found: " + "; ".join(missing))
        return cls(Path(binary), Path(model), vad, threads, extra or [])

    def describe(self) -> dict:
        return {
            "whisper_bin": str(self.whisper_bin),
            "whisper_model": str(self.whisper_model),
            "vad_model": str(self.vad_model) if self.vad_model else "",
            "threads": self.threads,
        }


def _find_glob(pattern: str, roots: list[Path], max_depth: int = 6) -> Path | None:
    for folder, files in _walk(roots, max_depth):
        for name in sorted(files):
            if fnmatch.fnmatch(name.lower(), pattern):
                return folder / name
    return None


def whisper_command(engines: Engines, wav: Path, prefix: Path) -> list[str]:
    """The exact whisper-cli command line (also shown in the job log)."""
    cmd = [
        str(engines.whisper_bin), "-m", str(engines.whisper_model), "-f", str(wav),
        "-l", "ar", "-t", str(engines.threads),
        "-osrt", "-of", str(prefix), "-pp",  # an SRT file, and progress messages
    ]  # fmt: skip
    if engines.vad_model:
        cmd += ["--vad", "--vad-model", str(engines.vad_model)]
    return cmd + engines.extra


def _convert_audio(src: Path, out: Path) -> None:
    if not shutil.which("ffmpeg"):
        raise SawtakError("ffmpeg is needed (install it with your package manager)")
    done = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ar", "16000", "-ac", "1",
         "-c:a", "pcm_s16le", str(out)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise SawtakError(f"ffmpeg could not read this file: {done.stderr.strip()[-300:]}")


def load_terms(home: Path) -> terms.Dictionary:
    """The dictionary in <home>/terms.txt (created from the built-in list on first use)."""
    path = home / "terms.txt"
    if not path.is_file():
        home.mkdir(parents=True, exist_ok=True)
        path.write_text(terms.default_text(), encoding="utf-8")
    return terms.Dictionary.from_text(path.read_text(encoding="utf-8"))


def run_job(store: JobStore, job_id: str, engines: Engines) -> None:
    """Run every step of stage 1 for one job. Errors are written to the job, never raised."""
    folder = store.dir(job_id)
    started = time.monotonic()
    current = "prepare"
    try:
        state = store.get(job_id)
        media = folder / state["media"]
        store.update(job_id, status="running", error="")

        # 1. prepare ----------------------------------------------------------
        store.step(job_id, "prepare", status="running", note="")
        wav = folder / "audio.16k.wav"
        _convert_audio(media, wav)
        seconds = probe_duration(wav)
        store.update(job_id, duration=seconds)
        store.step(job_id, "prepare", status="done", pct=100, note=f"{seconds:.0f} s of audio")

        # 2. transcribe -------------------------------------------------------
        current = "transcribe"
        store.step(job_id, "transcribe", status="running", pct=0, note="loading the model")
        _run_whisper(store, job_id, engines, wav, folder, seconds)
        raw = folder / "ar.raw.srt"
        if not raw.is_file():
            raise SawtakError("Whisper finished but wrote no subtitles")
        store.step(job_id, "transcribe", status="done", pct=100, note="")

        # 3. terms ------------------------------------------------------------
        current = "terms"
        store.step(job_id, "terms", status="running")
        dictionary = load_terms(store.home)
        cues = srt.parse(raw.read_text(encoding="utf-8"))
        changes: dict[str, list[dict]] = {}
        for n, cue in enumerate(cues, 1):
            cue.text, made = dictionary.apply(cue.text)
            if made:
                changes[str(n)] = [{"before": c.before, "after": c.after} for c in made]
        total = sum(len(v) for v in changes.values())
        store.step(job_id, "terms", status="done", pct=100, note=f"{total} fixes")

        # 4. write ------------------------------------------------------------
        current = "write"
        store.step(job_id, "write", status="running")
        (folder / "ar.auto.srt").write_text(srt.format(cues), encoding="utf-8")
        (folder / "changes.json").write_text(
            json.dumps(changes, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        store.step(job_id, "write", status="done", pct=100, note=f"{len(cues)} subtitles")
        store.update(
            job_id,
            status="done",
            eta_seconds=0,
            took=round(time.monotonic() - started, 1),
        )
    except Exception as exc:  # noqa: BLE001 - any failure must end up in the job, not crash
        store.step(job_id, current, status="error")
        store.update(job_id, status="error", error=str(exc), eta_seconds=None)


def _run_whisper(
    store: JobStore, job_id: str, engines: Engines, wav: Path, folder: Path, seconds: float
) -> None:
    """Start whisper-cli, follow its progress messages, keep its output in log.txt."""
    prefix = folder / "ar.raw"
    cmd = whisper_command(engines, wav, prefix)
    log = folder / "log.txt"
    with log.open("w", encoding="utf-8") as fh:
        fh.write("$ " + " ".join(cmd) + "\n")
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL, text=True, errors="replace",
            )  # fmt: skip
        except OSError as exc:
            raise SawtakError(f"cannot start whisper: {exc}") from exc
        first_progress: float | None = None
        last_pct = -1
        assert proc.stderr is not None
        for line in proc.stderr:
            fh.write(line)
            m = _PROGRESS.search(line)
            if not m:
                continue
            pct = int(m.group(1))
            now = time.monotonic()
            if first_progress is None:
                first_progress = now
            if pct != last_pct:
                last_pct = pct
                eta = None
                if pct >= 2 and first_progress is not None and now > first_progress:
                    eta = round((now - first_progress) / pct * (100 - pct))
                store.step(job_id, "transcribe", pct=pct, note="")
                store.update(job_id, eta_seconds=eta)
        code = proc.wait()
    if code != 0:
        tail = "\n".join(log.read_text(encoding="utf-8").splitlines()[-6:])
        raise SawtakError(f"whisper stopped with exit code {code}:\n{tail}")
    # whisper-cli names the file <prefix>.srt
    if not (folder / "ar.raw.srt").is_file():
        raise SawtakError("whisper did not write ar.raw.srt")


class Worker:
    """Runs jobs one after another in the background (the board does one thing at a time)."""

    def __init__(self, store: JobStore, engines: Callable[[], Engines]):
        self.store = store
        self._engines = engines
        self._queue: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._loop, daemon=True).start()

    def submit(self, job_id: str) -> None:
        self._queue.put(job_id)

    def _loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                run_job(self.store, job_id, self._engines())
            except Exception as exc:  # noqa: BLE001 - e.g. engines not found
                self.store.update(job_id, status="error", error=str(exc))


def add_media(store: JobStore, src: Path, name: str | None = None) -> str:
    """Make a job for a file already on disk (copies it into the job folder)."""
    state = store.create(name or src.name)
    ext = src.suffix.lower() or ".bin"
    shutil.copyfile(src, store.dir(state["id"]) / f"media{ext}")
    store.update(state["id"], media=f"media{ext}")
    return state["id"]
