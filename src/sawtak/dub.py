# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 3: the English subtitles, spoken in your own voice, in time with the video.

    1. every English line is spoken by Qwen3-TTS (voice cloning from your English sample), in a
       separate "voice environment" (it needs PyTorch; Sawtak itself does not),
    2. each line is sped up a little if it is longer than its slot (never more than the limit),
    3. the lines are placed at their subtitle times into one WAV (dub.en.wav),
    4. for a video, a copy with the new audio is made (dub.mp4), the picture is not re-encoded.

Everything is plain files in the job folder. Every spoken line is remembered by its words and
voice (dub/cache), so a stopped dub resumes and an edit speaks only the lines that changed.
"""

from __future__ import annotations

import array
import hashlib
import json
import os
import shutil
import subprocess
import time
import wave
from pathlib import Path

from . import pronounce, runlog, srt
from . import settings as settings_mod
from .errors import SawtakError
from .jobs import JobStore

RATE = 24000  # Qwen3-TTS speaks at 24 kHz
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
WORKER = Path(__file__).with_name("voice_worker.py")


# ---- what the voice needs --------------------------------------------------------------------
def voice_dir(home: Path) -> Path:
    return home / "voice"


def reference(home: Path) -> Path:
    return voice_dir(home) / "reference.wav"


def find_tts_models(roots: list[Path]) -> list[Path]:
    """Every Qwen3-TTS Base model folder under the search folders (it has a speech_tokenizer
    folder inside), in name order, so the small 0.6B comes before the 1.7B."""
    found: dict[str, Path] = {}
    for root in roots:
        if not Path(root).is_dir():
            continue
        base = len(Path(root).parts)
        for folder, dirs, _files in os.walk(root):
            if "speech_tokenizer" in dirs and "base" in Path(folder).name.lower():
                found.setdefault(str(Path(folder).resolve()), Path(folder))
                dirs[:] = []
            elif len(Path(folder).parts) - base >= 3:
                dirs[:] = []
    return sorted(found.values(), key=lambda p: p.name.lower())


def find_tts_model(roots: list[Path], chosen: str = "") -> Path | None:
    """The voice model to use: the one chosen in Settings, else the first one found."""
    if chosen and Path(chosen).is_dir():
        return Path(chosen)
    models = find_tts_models(roots)
    return models[0] if models else None


def _model_gb(folder: Path) -> float:
    try:
        size = sum(f.stat().st_size for f in folder.glob("*.safetensors"))
    except OSError:
        return 0.0
    return round(size / 2**30, 1)


def _voice_envs(roots: list[Path]):
    """Python environments (venvs) under the search folders that have the voice package."""
    for root in roots:
        if not Path(root).is_dir():
            continue
        base = len(Path(root).parts)
        for folder, dirs, files in os.walk(root):
            if "pyvenv.cfg" in files:
                if next(Path(folder).glob("lib/python*/site-packages/qwen_tts"), None):
                    yield Path(folder) / "bin" / "python"
                dirs[:] = []
            elif len(Path(folder).parts) - base >= 3 or Path(folder).name in (
                "site-packages",
                ".git",
            ):
                dirs[:] = []


def find_voice_python(
    settings: settings_mod.Settings, home: Path, roots: list[Path] | None = None
) -> Path | None:
    for cand in (settings.tts_python, os.environ.get("SAWTAK_TTS_PYTHON", "")):
        if cand and Path(cand).is_file():
            return Path(cand)
    for cand in _voice_envs(
        [home.parent.parent, home.parent, *(roots or [])]
    ):  # found by itself: nothing to type
        if cand.is_file():
            return cand
    return None


def transcribe_reference(binary: Path, model: Path, wav: Path, threads: int = 4) -> str:
    """What is said in the voice sample, written by Whisper (so you do not have to type it)."""
    run = subprocess.run(  # noqa: S603
        [str(binary), "-m", str(model), "-f", str(wav), "-l", "en", "-nt", "-np",
         "-t", str(threads)],
        capture_output=True, text=True, check=False, timeout=600,
        cwd=Path(binary).resolve().parent,
    )  # fmt: skip
    return " ".join(run.stdout.split()) if run.returncode == 0 else ""


def status(home: Path, settings: settings_mod.Settings, roots: list[Path]) -> dict:
    py, model = find_voice_python(settings, home, roots), find_tts_model(roots, settings.tts_model)
    return {
        "reference": reference(home).is_file(),
        "reference_text": settings.voice_text,
        "python": str(py or ""),
        "model": str(model or ""),
        "models": [
            {"name": m.name, "path": str(m), "gb": _model_gb(m)} for m in find_tts_models(roots)
        ],
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ready": bool(py and model and reference(home).is_file() and shutil.which("ffmpeg")),
    }


def save_reference(home: Path, upload: Path) -> None:
    """Whatever the person uploaded (wav, mp3, m4a, video) -> 24 kHz mono WAV, at most 30 s."""
    if not shutil.which("ffmpeg"):
        raise SawtakError("ffmpeg is needed to prepare your voice sample")
    voice_dir(home).mkdir(parents=True, exist_ok=True)
    target = reference(home)
    run = subprocess.run(  # noqa: S603
        ["ffmpeg", "-y", "-v", "error", "-i", str(upload), "-t", "30", "-ac", "1",
         "-ar", str(RATE), str(target)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if run.returncode != 0 or not target.is_file():
        raise SawtakError(f"cannot read that audio: {run.stderr.strip()[-200:]}")


# ---- putting the spoken lines on the timeline ------------------------------------------------
def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def read_wav(path: Path) -> array.array:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise SawtakError(f"{path.name}: expected 16-bit mono audio")
        data = array.array("h")
        data.frombytes(w.readframes(w.getnframes()))
    return data


def fit_speed(spoken: float, slot: float, limit: float) -> float:
    """How much faster to play a line so it fits its slot (1.0 = unchanged, never above limit)."""
    if slot <= 0 or spoken <= slot:
        return 1.0
    return min(spoken / slot, max(limit, 1.0))


def fill_speed(spoken: float, slot: float, min_speed: float) -> float:
    """How much slower to play a line that came out SHORTER than its slot, so the gap closes
    (1.0 = unchanged, never below min_speed: a cloned voice stretched too far sounds odd)."""
    if slot <= 0 or spoken >= slot or min_speed >= 1.0:
        return 1.0
    return max(spoken / slot, min_speed)


def speed_up(src: Path, dst: Path, speed: float) -> None:
    run = subprocess.run(  # noqa: S603
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-filter:a", f"atempo={speed:.3f}",
         "-ar", str(RATE), "-ac", "1", str(dst)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if run.returncode != 0:
        raise SawtakError(f"ffmpeg could not change the speed: {run.stderr.strip()[-200:]}")


def assemble(
    lines: list[dict],
    folder: Path,
    total_seconds: float,
    limit: float,
    say=lambda _m: None,
    min_speed: float = 1.0,
    max_early: float = 0.0,
    keep_pause: float = 1.5,
    report: list[dict] | None = None,
) -> Path:
    """Place every line at its time. If `report` is a list, one entry per line is added to it.

    - A line that runs long is sped up (at most `limit`); if it still runs long it pushes the next
      one a little later (never earlier than its own time), so nothing is cut off or overlaps.
    - A line that comes out SHORT is slowed down (at most down to `min_speed`) to fill its slot.
    - A silence longer than a natural breath (0.35 s) is closed by starting the next line early,
      but never more than `max_early` seconds before its original time, so the dub stays close to
      the speaker. max_early = 0 keeps every line at its exact start.
    - A pause that is already there in the ORIGINAL (longer than `keep_pause`: an intro, a jingle,
      a demo with no talking) is deliberate and kept exactly: the line after it starts on time."""
    out = array.array("h", bytes(2 * int(total_seconds * RATE)))
    cursor, prev_end = 0.0, 0.0
    for x in lines:
        src = folder / "dub" / f"line_{x['n']}.wav"
        if not src.is_file():
            continue
        slot = max(x["slot"], 0.2)
        spoken = wav_seconds(src)
        speed = fit_speed(spoken, slot, limit)
        if speed == 1.0:
            speed = fill_speed(spoken, slot, min_speed)
        if speed > 1.02 or speed < 0.98:
            changed = src.with_suffix(".fast.wav")
            speed_up(src, changed, speed)
            src = changed
        samples = read_wav(src)
        breath = min(max(x["start"] - prev_end, 0.0), 0.35)
        natural = cursor + breath
        early = 0.0 if x["start"] - prev_end > keep_pause else max_early
        at = max(max(x["start"] - early, 0.0), min(natural, max(x["start"], cursor)))
        begin = int(at * RATE)
        if begin + len(samples) > len(out):
            out.extend(array.array("h", bytes(2 * (begin + len(samples) - len(out)))))
        for i, v in enumerate(samples):
            out[begin + i] = v
        cursor = at + len(samples) / RATE + 0.05
        if report is not None:
            report.append(
                {"n": x["n"], "start": x["start"], "slot": slot, "at": round(at, 2),
                 "end": round(at + len(samples) / RATE, 2), "speed": round(speed, 2),
                 "spoken": round(spoken, 2)}
            )  # fmt: skip
        prev_end = x["start"] + slot
        if at - x["start"] > 1.0:
            say(f"line {x['n']} starts {at - x['start']:.1f}s late (the line before it ran long)")
    target = folder / "dub.en.wav"
    with wave.open(str(target), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(out.tobytes())
    return target


WORDS_PER_SECOND = 2.6  # how fast the cloned voice speaks, by default, at speed 1.0


def sync_problems(
    report: list[dict], lines: list[dict], limit: float, min_speed: float
) -> list[dict]:
    """The lines whose dub does not match the video, and why.

    late    starts more than half a second after the speaker
    early   starts more than half a second before the speaker
    long    even sped up to the limit it runs past its slot: the English must be shorter
    slow    stretched so much that the voice may sound drunk (near the slowest allowed)"""
    text = {x["n"]: x.get("text", "") for x in lines}
    found = []
    for r in report:
        why = []
        if r["at"] - r["start"] > 0.5:
            why.append("late")
        if r["start"] - r["at"] > 0.5:
            why.append("early")
        if r["end"] - (r["start"] + r["slot"]) > 0.3 and r["speed"] >= limit - 0.01:
            why.append("long")
        if r["speed"] < 1.0 and r["speed"] <= min_speed + 0.02:
            why.append("slow")
        if not why:
            continue
        words = len(text.get(r["n"], "").split())
        fit = max(1, int(r["slot"] * limit * WORDS_PER_SECOND)) if "long" in why else None
        found.append(
            {
                **r,
                "why": why,
                "text": text.get(r["n"], ""),
                "words": words,
                "fit_words": fit,
                "off": round(r["at"] - r["start"], 2),
            }  # fmt: skip
        )
    return found


def sync_report(folder: Path) -> dict | None:
    path = folder / "dub" / "sync.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def media_seconds(path: Path | None) -> float:
    if not path or not path.is_file() or not shutil.which("ffprobe"):
        return 0.0
    run = subprocess.run(  # noqa: S603
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    try:
        return float(run.stdout.strip())
    except ValueError:
        return 0.0


def mux(media: Path, dub: Path, target: Path, background: int) -> None:
    """A copy of the video with the English audio. `background` = how loud the original sound
    stays under it, in percent (0 = only the English)."""
    if background > 0:
        vol = background / 100
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(media), "-i", str(dub),
               "-filter_complex",
               f"[0:a]volume={vol}[o];[o][1:a]amix=inputs=2:duration=longest:normalize=0[a]",
               "-map", "0:v:0", "-map", "[a]"]  # fmt: skip
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(media), "-i", str(dub),
               "-map", "0:v:0", "-map", "1:a:0"]  # fmt: skip
    cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(target)]
    run = subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603
    if run.returncode != 0:
        raise SawtakError(f"could not make the video: {run.stderr.strip()[-300:]}")


# ---- the job ---------------------------------------------------------------------------------
def english_srt(folder: Path) -> Path:
    for name in ("en.reviewed.srt", "en.auto.srt"):
        if (folder / name).is_file():
            return folder / name
    raise SawtakError("translate to English first (Stage 2)")


def _continues(prev: srt.Cue, nxt: srt.Cue, joined: str) -> bool:
    """Does `nxt` carry on the sentence that `prev` started? (Sawtak writes a continuing line
    in lowercase, and a new sentence with a capital.)"""
    first = next((ch for ch in nxt.text if ch.isalpha()), "a")
    return (
        not prev.text.rstrip().endswith((".", "!", "?"))
        and not first.isupper()
        and nxt.start - prev.end < 1.0
        and len(joined) + len(nxt.text) < 150
    )


def lines_of(path: Path, said: dict[str, str] | None = None, join: bool = True) -> list[dict]:
    """What to speak: whole sentences (lines joined) or, with join=False, one line at a time.
    `n` is the number of the first subtitle of the piece; `start`/`slot` come from its cues."""
    everything = srt.parse(path.read_text(encoding="utf-8"))
    numbers = {id(c): i + 1 for i, c in enumerate(everything)}
    cues = [c for c in everything if c.text.strip()]
    groups: list[list[srt.Cue]] = []
    for c in cues:
        if join and groups and _continues(groups[-1][-1], c, " ".join(x.text for x in groups[-1])):
            groups[-1].append(c)
        else:
            groups.append([c])
    out = []
    for i, g in enumerate(groups):
        text = " ".join(" ".join(x.text for x in g).split())
        if join and not text.endswith((".", "!", "?", ",")):
            text += "."  # a full stop makes the voice finish the thought
        start, end = g[0].start, g[-1].end
        nxt = groups[i + 1][0].start if i + 1 < len(groups) else end + 1.0
        slot = max(end - start, min(nxt - start, (end - start) * 1.25))
        out.append({"n": numbers.get(id(g[0]), i + 1), "last": numbers.get(id(g[-1]), i + 1),
                    "text": text,
                    "say": pronounce.spoken(text, said or {}), "start": start,
                    "slot": round(slot, 3)})  # fmt: skip
    return out


# ---- remembering every spoken line, so only what changed is spoken again ---------------------
def voice_id(home: Path, settings: settings_mod.Settings, model: str) -> str:
    """Everything that changes how a line SOUNDS (not what it says): your voice sample, the model,
    the voice settings and the speaking code itself. A remembered line is reused only while this
    stays the same, so a new model or a tweak re-speaks everything by itself."""
    ref = reference(home)
    sample = hashlib.sha256(ref.read_bytes()).hexdigest() if ref.is_file() else ""
    code = hashlib.sha256(WORKER.read_bytes()).hexdigest()
    parts = [sample, settings.voice_text, Path(model).name if model else "",
             settings.tts_dtype, str(settings.tts_temperature), code]  # fmt: skip
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()


def line_key(voice: str, line: dict) -> str:
    """The name of a remembered line: the voice plus the exact words that are spoken."""
    return hashlib.sha256(f"{voice}\x00{line.get('say') or line['text']}".encode()).hexdigest()[:24]


def plan(home: Path, folder: Path, settings: settings_mod.Settings, roots: list[Path]) -> dict:
    """Which spoken pieces are already remembered (`cached`) and which a dub would speak."""
    lines = lines_of(english_srt(folder), pronounce.load(home), settings.dub_join)
    model = find_tts_model(roots, settings.tts_model)
    voice = voice_id(home, settings, str(model or ""))
    cache = folder / "dub" / "cache"
    have = {p.stem for p in cache.glob("*.wav")} if cache.is_dir() else set()
    pieces = [{"n": x["n"], "last": x["last"], "cached": line_key(voice, x) in have}
              for x in lines]  # fmt: skip
    return {"lines": pieces, "total": len(pieces), "dubbed": bool(have),
            "todo": sum(not x["cached"] for x in pieces)}  # fmt: skip


def _speak(
    store: JobStore,
    job_id: str,
    info: dict,
    settings: settings_mod.Settings,
    home: Path,
    folder: Path,
) -> None:
    """Run the voice engine on the lines that still have no audio file."""
    cmd = [info["python"], str(WORKER), "--model", info["model"], "--ref", str(reference(home)),
           "--ref-text", settings.voice_text, "--lines", str(folder / "dub" / "lines.json"),
           "--out", str(folder / "dub"), "--threads", str(settings.threads),
           "--batch", str(settings.tts_batch), "--dtype", settings.tts_dtype,
           "--temperature", str(settings.tts_temperature)]  # fmt: skip
    store.log(job_id, "--- dubbing: " + " ".join(cmd))
    store.update(job_id, dub={**store.get(job_id)["dub"], "note": "loading"})
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "TOKENIZERS_PARALLELISM": "false"}
    with (folder / "log.txt").open("a", encoding="utf-8") as log:
        proc = subprocess.Popen(  # noqa: S603
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            errors="replace", env=env,
        )  # fmt: skip
        first = None
        for raw in proc.stdout:  # type: ignore[union-attr]
            log.write(raw)
            log.flush()
            if raw.startswith("PROGRESS "):
                _, done, total = raw.split()
                done, total = int(done), int(total)
                first = first or (time.time(), done)
                gone = time.time() - first[0]
                moved = done - first[1]
                eta = round(gone / moved * (total - done)) if moved > 0 else None
                now = store.get(job_id)["dub"]
                store.update(
                    job_id,
                    dub={**now, "pct": round(100 * done / total), "note": f"{done}/{total}",
                         "eta": eta},
                )  # fmt: skip
        code = proc.wait()
    if code != 0:
        tail = "\n".join((folder / "log.txt").read_text(encoding="utf-8").splitlines()[-6:])
        why = ""
        if code == -9:  # killed by the system: on a board with little memory this means it ran out
            why = (
                f"The system stopped the voice engine, most likely because it ran out of memory "
                f"(model {Path(info['model']).name}, {settings.tts_dtype}, "
                f"{settings.tts_batch} line(s) at a time). Try a batch of 1, the bfloat16 type, "
                f"or the smaller model; the MEMORY lines below show how much it held.\n"
            )
        raise SawtakError(f"{why}the voice engine stopped (exit code {code}):\n{tail}")


def run_dub(
    store: JobStore, job_id: str, settings: settings_mod.Settings, roots: list[Path]
) -> None:
    home, folder = store.home, store.dir(job_id)
    started = time.time()
    request = (store.get(job_id).get("dub") or {}).get("request") or {}
    store.update(job_id, dub={"status": "running", "pct": 0, "note": "", "error": "",
                              "started_at": started})  # fmt: skip
    try:
        info = status(home, settings, roots)
        if not info["ready"]:
            needs = (
                ("a voice sample", info["reference"]),
                ("the voice environment (Python with PyTorch)", info["python"]),
                ("the voice model", info["model"]),
                ("ffmpeg", info["ffmpeg"]),
            )
            missing = [k for k, v in needs if not v]
            raise SawtakError("Stage 3 needs " + ", ".join(missing) + ". See Settings.")
        lines = lines_of(english_srt(folder), pronounce.load(home), settings.dub_join)
        if not lines:
            raise SawtakError("the English subtitles are empty")
        work = folder / "dub"
        cache = work / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        voice = voice_id(home, settings, info["model"])
        keys = {x["n"]: line_key(voice, x) for x in lines}
        if request.get("mode") == "all":  # forget everything, speak every line again
            for old in cache.glob("*.wav"):
                old.unlink()
        for n in request.get("lines") or []:  # speak these lines again, same words
            if n in keys:
                (cache / f"{keys[n]}.wav").unlink(missing_ok=True)
        for old in [*work.glob("line_*.wav"), work / "finished"]:
            old.unlink(missing_ok=True)
        fresh = []  # the pieces that have to be spoken now
        for x in lines:
            hit = cache / f"{keys[x['n']]}.wav"
            if hit.is_file():
                shutil.copyfile(hit, work / f"line_{x['n']}.wav")
            else:
                fresh.append(x["n"])
        reused = len(lines) - len(fresh)
        (work / "lines.json").write_text(json.dumps(lines), encoding="utf-8")
        store.log(job_id, f"dub: {len(fresh)} piece(s) to speak, {reused} remembered")
        try:
            if fresh:
                _speak(store, job_id, info, settings, home, folder)
        finally:  # keep every finished line, even from a run that was stopped half way
            for x in lines:
                src, dst = work / f"line_{x['n']}.wav", cache / f"{keys[x['n']]}.wav"
                if src.is_file() and not dst.exists():
                    try:
                        if wav_seconds(src) > 0:
                            shutil.copyfile(src, dst)
                    except (wave.Error, EOFError, OSError):
                        src.unlink(missing_ok=True)
        store.update(job_id, dub={**store.get(job_id)["dub"], "note": "assembling", "eta": None})
        state = store.get(job_id)
        media = folder / state["media"] if state.get("media") else None
        last = max(x["start"] + x["slot"] for x in lines)
        total = max(last, media_seconds(media)) + 0.5
        report: list[dict] = []
        wav = assemble(
            lines, folder, total, settings.dub_max_speed, lambda m: store.log(job_id, m),
            settings.dub_min_speed, settings.dub_max_early, settings.dub_keep_pause, report,
        )  # fmt: skip
        problems = sync_problems(report, lines, settings.dub_max_speed, settings.dub_min_speed)
        ended = max((r["end"] for r in report), default=0.0)
        (folder / "dub" / "sync.json").write_text(
            json.dumps({"lines": len(report), "problems": problems, "dub_end": ended,
                        "media_end": round(total - 0.5, 2)}), encoding="utf-8")  # fmt: skip
        store.log(
            job_id,
            f"timing: {len(problems)} of {len(report)} pieces off "
            f"(dub ends {ended:.1f}s, video {total - 0.5:.1f}s)",
        )
        has_video = bool(media and media.is_file() and media.suffix.lower() in VIDEO_EXT)
        if has_video:
            mux(media, wav, folder / "dub.mp4", settings.dub_background)
        spoken = sum(wav_seconds(work / f"line_{n}.wav") for n in fresh
                     if (work / f"line_{n}.wav").is_file())  # fmt: skip
        took = time.time() - started
        (folder / "dub" / "finished").write_text("done")
        factor = took / max(spoken, 1)
        store.log(
            job_id,
            f"dub done in {took:.0f}s: {spoken:.0f}s of new speech ({len(fresh)} pieces, "
            f"{reused} remembered), {settings.tts_dtype}, batch {settings.tts_batch}, "
            f"real-time factor {factor:.1f}",
        )
        store.update(
            job_id,
            dub={"status": "done", "pct": 100, "note": "", "error": "", "video": has_video,
                 "seconds": round(time.time() - started), "spoken": len(fresh),
                 "reused": reused},
        )  # fmt: skip
        if fresh:  # a run that spoke nothing says nothing about the voice engine's speed
            runlog.record(
                home, "dub", job_id, took, spoken, settings, {"tts": info["model"]},
                {"pieces spoken": len(fresh), "pieces remembered": reused,
                 "speech seconds": round(spoken)},
                bench=bool(store.get(job_id).get("bench")),
            )  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - shown on the card, never kills the worker
        store.log(job_id, f"DUB FAILED: {exc}")
        now = store.get(job_id).get("dub") or {}
        store.update(job_id, dub={**now, "status": "error", "error": str(exc)})
