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

import dataclasses
import fnmatch
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import modelscan, repair, runlog, srt, storage, subsplit, terms, vocab, wordtime
from . import settings as settings_mod
from .asrbench import _walk, find_binary, probe_duration
from .errors import SawtakError
from .jobs import JobStore

_PROGRESS = re.compile(r"progress\s*=\s*(\d+)\s*%")
# whisper-cli prints each finished piece as: [00:01:03.140 --> 00:01:07.850]  text
_SEGMENT = re.compile(r"-->\s*(\d+):(\d{2}):(\d{2})[.,](\d{1,3})\]")
PREVIEW = "preview.mp4"  # a small copy that every browser can play
LOAD_SECONDS = 35  # about how long the model takes to load on the Orange Pi 6
SLOWNESS = 2.8  # measured: transcribing takes about 2.8x the audio length with 8 threads


@dataclass
class Engines:
    """Where the speech program is, and (optionally) models given on the command line.

    The speech MODEL normally comes from your choice in Settings (see `choose_models`);
    a model given with --whisper-model always wins for that run.
    """

    whisper_bin: Path
    whisper_model: Path | None = None
    vad_model: Path | None = None
    threads: int = 8
    extra: list[str] = field(default_factory=list)
    search: list[Path] = field(default_factory=list)  # where we looked (for later model lookups)
    dtw: str | None = None  # per-word timing preset (see wordtime.py); None = classic timing
    beam: int = 0  # whisper beam size (-bs); 0 = leave whisper's own default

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
        if not binary:
            raise SawtakError("not found: whisper-cli (use --whisper-bin or --search DIR)")
        return cls(Path(binary), whisper_model, vad_model, threads, extra or [], search)

    def describe(self) -> dict:
        return {
            "whisper_bin": str(self.whisper_bin),
            "whisper_model": str(self.whisper_model) if self.whisper_model else "",
            "vad_model": str(self.vad_model) if self.vad_model else "",
            "threads": self.threads,
        }


def choose_models(engines: Engines, settings: settings_mod.Settings) -> tuple[Path, Path | None]:
    """Pick the speech model and the VAD model for a job.

    Order: given on the command line  >  your choice in Settings  >  automatic
    (the best verified model found in your model folders or search folders).
    """
    roots = [Path(d) for d in settings.model_dirs] + list(engines.search)
    found = modelscan.scan(roots) if roots else []

    def pick(explicit: Path | None, chosen: str, role: str) -> Path | None:
        if explicit:
            return explicit
        if chosen and Path(chosen).is_file():
            return Path(chosen)
        auto = modelscan.default_pick(found, role)
        return Path(auto.path) if auto else None

    model = pick(engines.whisper_model, settings.whisper_model, "speech")
    if model is None:
        raise SawtakError(
            "no speech model found. Add the folder that holds ggml-large-v3-turbo.bin "
            "in Settings (Models), or use --whisper-model"
        )
    return model, pick(engines.vad_model, settings.vad_model, "vad")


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
    if engines.beam > 0:  # more candidate sentences weighed before one is chosen
        cmd += ["-bs", str(engines.beam)]
    if engines.dtw:  # per-word times; needs flash attention off and the silence filter off
        cmd += ["-nfa", "--dtw", engines.dtw, "-ojf"]
    elif engines.vad_model:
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


_BROWSER_VIDEO = {"h264", "vp8", "vp9", "av1"}
_BROWSER_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "pcm_s24le"}
_BROWSER_FILES = {".mp4", ".m4v", ".mov", ".webm", ".wav", ".mp3", ".m4a", ".ogg", ".opus", ".flac"}


def _codecs(media: Path) -> tuple[str, str]:
    """(video codec, audio codec) names; empty when the file has none of that kind."""

    def first(kind: str) -> str:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", f"{kind}:0", "-show_entries",
             "stream=codec_name", "-of", "csv=p=0", str(media)],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        return out.stdout.strip().split("\n")[0].strip()

    return first("v"), first("a")


def needs_preview(media: Path) -> bool:
    """True when a browser could not play this file as it is (e.g. old MPEG-4 video in a .mov)."""
    if media.suffix.lower() not in _BROWSER_FILES:
        return True
    video, audio = _codecs(media)
    if video and video not in _BROWSER_VIDEO:
        return True
    return bool(audio) and audio not in _BROWSER_AUDIO


def make_preview(store: JobStore, job_id: str) -> None:
    """Make preview.mp4 (H.264, 540p) in the background at low priority; never fails the job."""
    folder = store.dir(job_id)
    try:
        media = folder / store.get(job_id)["media"]
        if not needs_preview(media):
            return
        store.update(job_id, preview="building")
        tmp = folder / "preview.tmp.mp4"
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(media), "-map", "0:v:0", "-map", "0:a:0?",
               "-vf", "scale=-2:540:flags=fast_bilinear,fps=25", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", "-threads", "2",
               "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(tmp)]  # fmt: skip
        if shutil.which("nice"):
            cmd = ["nice", "-n", "10", *cmd]  # Whisper matters more than the preview
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise SawtakError(done.stderr.strip()[-300:])
        tmp.replace(folder / PREVIEW)
        store.update(job_id, preview="ready")
    except Exception as exc:  # noqa: BLE001 - the preview is a convenience only
        try:
            store.update(job_id, preview="failed")
            (folder / "log.txt").open("a", encoding="utf-8").write(f"\npreview failed: {exc}\n")
        except Exception:  # noqa: BLE001
            pass


def load_terms(home: Path) -> terms.Dictionary:
    """The built-in rules plus the dictionary in <home>/terms.txt (made on first use)."""
    path = home / "terms.txt"
    if not path.is_file():
        home.mkdir(parents=True, exist_ok=True)
        path.write_text(terms.default_text(), encoding="utf-8")
    return terms.Dictionary(terms.merged(path.read_text(encoding="utf-8")))


def run_job(
    store: JobStore,
    job_id: str,
    engines: Engines,
    settings: settings_mod.Settings | None = None,
    preview: bool = False,
) -> None:
    """Run every step of stage 1 for one job. Errors are written to the job, never raised."""
    settings = settings or settings_mod.load(store.home)
    engines = dataclasses.replace(engines, threads=settings.threads, beam=settings.beam_size)
    try:
        model, vad = choose_models(engines, settings)
    except SawtakError as exc:
        store.update(job_id, status="error", error=str(exc))
        return
    start = vocab.prompt(store.home) if settings.whisper_prompt else ""
    extra = [*engines.extra, "--prompt", start] if start else engines.extra
    plain = dataclasses.replace(engines, whisper_model=model, vad_model=None)  # for the 2nd listen
    dtw = None
    if settings.timing == "words" and wordtime.supports(engines.whisper_bin):
        dtw = wordtime.preset_for(model.name)
    if dtw:
        vad = None  # with the silence filter on, whisper.cpp reports word times of the cut audio
    engines = dataclasses.replace(engines, whisper_model=model, vad_model=vad, extra=extra, dtw=dtw)
    store.update(
        job_id,
        models={"whisper": model.name, "vad": vad.name if vad else "",
                "timing": "words" if dtw else "classic"},
    )  # fmt: skip
    folder = store.dir(job_id)
    started = time.monotonic()
    current = "prepare"
    try:
        state = store.get(job_id)
        media = folder / state["media"]
        store.update(job_id, status="running", error="", started_at=time.time())
        if preview:  # a browser-playable copy is made alongside, at low priority
            threading.Thread(target=make_preview, args=(store, job_id), daemon=True).start()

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
        word_map: dict[
            tuple[int, int], list[float]
        ] = {}  # (start ms, end ms) -> start of each word
        if dtw and (folder / "ar.raw.json").is_file():  # times from the words, not the sentences
            (folder / "ar.conf.json").write_text(
                json.dumps(wordtime.confidences(folder / "ar.raw.json")), encoding="utf-8"
            )  # how sure Whisper was of each sentence (the editor marks the shaky ones)
            by_word, word_starts = wordtime.cues_with_words(folder / "ar.raw.json")
            if by_word:
                raw.write_text(srt.format(by_word), encoding="utf-8")
                store.log(job_id, f"timing from word times: {len(by_word)} subtitles")
                for c, starts in zip(by_word, word_starts, strict=True):
                    if starts:
                        word_map[(round(c.start * 1000), round(c.end * 1000))] = starts
                store.log(
                    job_id,
                    f"word times for cutting lines: {len(word_map)} of {len(by_word)} subtitles",
                )
        store.step(job_id, "transcribe", status="done", pct=100, note="")

        # 2b. listen again where Whisper skipped words ---------------------------
        current = "repair"
        store.step(job_id, "repair", status="running", pct=0)
        heard = srt.parse(raw.read_text(encoding="utf-8"))
        note = ""
        if any(repair.sparse(c) for c in heard):
            shutil.copy(raw, folder / "ar.raw.first.srt")  # kept in case you want to compare
            heard, fixed, left = repair.repair(
                heard,
                _listen_again(store, job_id, plain, wav, folder),
                progress=lambda d, t: store.step(job_id, "repair", pct=int(d / t * 100)),
            )
            raw.write_text(srt.format(heard), encoding="utf-8")
            note = f"{fixed} repaired" + (f", {left} to check by ear" if left else "")
            store.log(job_id, f"missing-speech check: {note}")
        store.step(job_id, "repair", status="done", pct=100, note=note)

        # 3. terms ------------------------------------------------------------
        current = "terms"
        store.step(job_id, "terms", status="running")
        dictionary = load_terms(store.home)
        cues, changes = [], {}
        for cue in srt.parse(raw.read_text(encoding="utf-8")):
            fixed, made = dictionary.apply(cue.text)
            starts = word_map.get((round(cue.start * 1000), round(cue.end * 1000)))
            if starts and len(starts) != len(fixed.split()):
                starts = None  # a fix changed the number of words: the times no longer fit
            pieces = subsplit.split_cue(
                srt.Cue(cue.start, cue.end, fixed),
                settings.max_chars,
                settings.lines_per_block,
                times=starts,
            )
            for change in made:  # a fix belongs to the piece that now contains it
                home = next((p for p in pieces if change.after in p.text), pieces[0])
                n = len(cues) + pieces.index(home) + 1
                changes.setdefault(str(n), []).append(
                    {"before": change.before, "after": change.after}
                )
            cues += pieces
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
        if settings.auto_delete_audio:  # only needed while Whisper runs
            (folder / "audio.16k.wav").unlink(missing_ok=True)
        try:
            storage.export_srt(store, job_id, settings.export_dir)
        except OSError as exc:  # an unwritable export folder must not fail the job
            (folder / "log.txt").open("a", encoding="utf-8").write(f"\nexport failed: {exc}\n")
        store.update(
            job_id,
            status="done",
            eta_seconds=0,
            took=round(time.monotonic() - started, 1),
        )
        runlog.record(
            store.home, "transcribe", job_id, time.monotonic() - started, seconds, settings,
            {"speech": str(model), "vad": str(vad or ""), "timing": "words" if dtw else "classic"},
            {"subtitles": len(cues), "term fixes": total, "repairs": note or "none"},
            bench=bool(store.get(job_id).get("bench")),
        )  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - any failure must end up in the job, not crash
        store.step(job_id, current, status="error")
        store.update(job_id, status="error", error=str(exc), eta_seconds=None)


def _listen_again(store: JobStore, job_id: str, engines: Engines, wav: Path, folder: Path):
    """A function that runs Whisper on one stretch of the audio (for the missing-speech check)."""
    flags = {"steady": ["-mc", "0", "-bs", "1"]}  # any other name: the engine already differs

    def retry(start: float, end: float, variant: str) -> list[srt.Cue]:
        clip, prefix = folder / "repair.wav", folder / "repair"
        out = prefix.with_suffix(".srt")
        out.unlink(missing_ok=True)
        try:
            cut = subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
                 "-i", str(wav), "-c", "copy", str(clip)],
                capture_output=True, text=True, check=False, timeout=120,
            )  # fmt: skip
            if cut.returncode != 0 or not clip.is_file():
                return []
            cmd = whisper_command(engines, clip, prefix) + flags.get(variant, [])
            store.log(job_id, f"listening again at {start:.0f}-{end:.0f} s ({variant})")
            subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=600)
            if not out.is_file():
                return []
            return [
                srt.Cue(c.start + start, c.end + start, c.text)
                for c in srt.parse(out.read_text(encoding="utf-8"))
            ]
        except (OSError, subprocess.TimeoutExpired):
            return []
        finally:
            clip.unlink(missing_ok=True)
            out.unlink(missing_ok=True)

    return retry


def _run_whisper(
    store: JobStore, job_id: str, engines: Engines, wav: Path, folder: Path, seconds: float
) -> None:
    """Start whisper-cli and follow how far it got, keeping its messages in log.txt.

    Progress comes from the best source available:
      1. "progress = N%" messages from whisper-cli,
      2. the end time of each finished piece it prints (how much audio is done),
      3. otherwise an estimate from the elapsed time (shown with "about").
    """
    prefix = folder / "ar.raw"
    cmd = whisper_command(engines, wav, prefix)
    log = folder / "log.txt"
    seen = {"pct": None, "audio": 0.0}  # filled in by the reader threads
    lock = threading.Lock()
    with log.open("w", encoding="utf-8") as fh:
        fh.write("$ " + " ".join(cmd) + "\n")
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL, text=True, errors="replace",
            )  # fmt: skip
        except OSError as exc:
            raise SawtakError(f"cannot start whisper: {exc}") from exc

        def read_stderr() -> None:
            for line in proc.stderr:  # type: ignore[union-attr]
                with lock:
                    fh.write(line)
                    if m := _PROGRESS.search(line):
                        seen["pct"] = int(m.group(1))

        def read_stdout() -> None:
            for line in proc.stdout:  # type: ignore[union-attr]
                with lock:
                    fh.write(line)
                    if m := _SEGMENT.search(line):
                        h, mi, sec, ms = m.groups()
                        t = int(h) * 3600 + int(mi) * 60 + int(sec) + int(ms.ljust(3, "0")) / 1000
                        seen["audio"] = max(seen["audio"], t)

        readers = [threading.Thread(target=f, daemon=True) for f in (read_stderr, read_stdout)]
        for t in readers:
            t.start()
        began, last = time.monotonic(), None
        while proc.poll() is None:
            time.sleep(1)
            elapsed = time.monotonic() - began
            with lock:
                pct, audio = seen["pct"], seen["audio"]
            estimated = False
            if pct is None and audio > 0 and seconds > 0:
                pct = int(min(audio / seconds * 100, 99))
            if pct is None:  # nothing reported yet: estimate from the clock
                estimated = elapsed > LOAD_SECONDS
                total = seconds * SLOWNESS * 8 / max(engines.threads, 1)
                pct = int(min(max(elapsed - LOAD_SECONDS, 0) / max(total, 1) * 100, 95))
            eta = None
            if pct >= 2:
                eta = round(
                    max(elapsed - (0 if estimated else LOAD_SECONDS), 1) / pct * (100 - pct)
                )
            note = "loading the model" if (pct == 0 and elapsed < LOAD_SECONDS) else ""
            if (pct, estimated, note) != last:
                last = (pct, estimated, note)
                store.step(job_id, "transcribe", pct=pct, note=note, estimated=estimated)
                store.update(job_id, eta_seconds=eta)
        for t in readers:
            t.join(2)
        code = proc.wait()
    if code != 0:
        tail = "\n".join(log.read_text(encoding="utf-8").splitlines()[-6:])
        raise SawtakError(f"whisper stopped with exit code {code}:\n{tail}")
    if not (folder / "ar.raw.srt").is_file():
        raise SawtakError("whisper did not write ar.raw.srt")


class Worker:
    """Runs jobs one after another in the background (the board does one thing at a time)."""

    def __init__(
        self, store: JobStore, engines: Callable[[], Engines], translate=None, dub=None, after=None
    ):
        self.store = store
        self._after = (
            after  # callable(job_id, kind), called when a stage ended without being cancelled
        )
        self._engines = engines
        self._translate = translate  # callable(job_id) for stage 2
        self._dub = dub  # callable(job_id) for stage 3
        self._queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self._lock = threading.Lock()
        self.working = False
        self.current: tuple[str, str] | None = None  # the stage running now: (job id, kind)
        self._cancelled: set[tuple[str, str]] = set()
        threading.Thread(target=self._loop, daemon=True).start()

    def submit(self, job_id: str, kind: str = "transcribe") -> None:
        self._queue.put((job_id, kind))

    def busy(self) -> bool:
        """True while a stage is running or waiting (the board does one thing at a time)."""
        return self.working or not self._queue.empty()

    def cancel(self, job_id: str) -> bool:
        """Stop this job's stage: the one running now (its programs are stopped) or one still
        waiting in line (it is skipped). False when the job has nothing running or waiting."""
        with self._lock:
            kinds = [k for j, k in list(self._queue.queue) if j == job_id]
            running = self.current is not None and self.current[0] == job_id
            if not kinds and not running:
                return False
            self._cancelled.update((job_id, k) for k in kinds)
            if running:
                self._cancelled.add(self.current)
        for kind in kinds:
            self._mark_cancelled(job_id, kind)  # a waiting stage shows it at once
        if running:
            threading.Thread(target=self._keep_stopping, args=(self.current,), daemon=True).start()
        return True

    def _keep_stopping(self, key: tuple[str, str]) -> None:
        """A stage may start another program after the first one dies (a retry, the next step):
        keep stopping until that stage has ended."""
        for _ in range(240):
            if self.current != key:
                return
            stop_children()
            time.sleep(0.5)

    def _loop(self) -> None:
        while True:
            job_id, kind = self._queue.get()
            with self._lock:
                self.working = True
                self.current = (job_id, kind)
                skip = (job_id, kind) in self._cancelled
            try:
                if not skip:
                    self._run_one(job_id, kind)
            finally:
                with self._lock:
                    was = (job_id, kind) in self._cancelled
                    self._cancelled.discard((job_id, kind))
                    self.working = False
                    self.current = None
                if was:
                    self._mark_cancelled(job_id, kind)
            if not was and self._after:
                try:
                    self._after(job_id, kind)
                except Exception as exc:  # noqa: BLE001 - a failed chain must never stop the worker
                    self.store.log(job_id, f"auto-continue failed: {exc!r}")

    def _mark_cancelled(self, job_id: str, kind: str) -> None:
        note = "Cancelled by you."
        self.store.log(job_id, f"--- {kind} cancelled")
        state = self.store.get(job_id)
        if kind == "transcribe":
            self.store.update(job_id, status="error", error=note, eta_seconds=None)
        elif kind == "translate":
            self.store.update(
                job_id, en={**(state.get("en") or {}), "status": "error", "error": note}
            )
        elif kind == "dub":
            self.store.update(
                job_id, dub={**(state.get("dub") or {}), "status": "error", "error": note}
            )

    def _run_one(self, job_id: str, kind: str) -> None:
        if kind == "translate":
            self._translate(job_id)  # reports its own errors in the job
            return
        if kind == "dub":
            self._dub(job_id)
            return
        try:
            run_job(self.store, job_id, self._engines(), preview=True)
        except Exception as exc:  # noqa: BLE001 - e.g. engines not found
            self.store.update(job_id, status="error", error=str(exc))


def stop_children() -> None:
    """Stop every program this one started (Whisper, the voice program, the translation server).
    Linux only: it reads /proc. The stage then fails by itself and the worker marks it cancelled."""
    me = os.getpid()
    parent: dict[int, int] = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                parent[int(entry.name)] = int(
                    (entry / "stat").read_text().rsplit(")", 1)[1].split()[1]
                )
            except (OSError, ValueError, IndexError):
                continue
    mine, grew = {me}, True
    while grew:
        grew = False
        for pid, ppid in parent.items():
            if ppid in mine and pid not in mine:
                mine.add(pid)
                grew = True
    for pid in mine - {me}:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def add_media(store: JobStore, src: Path, name: str | None = None) -> str:
    """Make a job for a file already on disk (copies it into the job folder)."""
    state = store.create(name or src.name)
    ext = src.suffix.lower() or ".bin"
    shutil.copyfile(src, store.dir(state["id"]) / f"media{ext}")
    store.update(state["id"], media=f"media{ext}")
    return state["id"]
