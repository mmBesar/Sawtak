# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where your files are, how much space they use, and how to keep, trim or clean them.

Everything for one video lives in one folder, <home>/jobs/<id>/ (see jobs.py). Inside it:

    always kept      ar.raw.srt  ar.auto.srt  ar.reviewed.srt  changes.json  state.json  log.txt
    "audio"          audio.16k.wav   what Whisper heard; safe to delete, only needed while running
    "preview"        preview.mp4     the browser-friendly copy for the editor's video player
    "media"          media.<ext>     YOUR ORIGINAL upload (a copy; the biggest file by far)

A job that is *pinned* is never touched by cleanup. Running and waiting jobs are never touched.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import settings as settings_mod
from . import srt
from .errors import SawtakError
from .jobs import JobStore

TEMP_FILES = {"audio": ["audio.16k.wav"], "preview": ["preview.mp4", "preview.tmp.mp4"]}
DAY = 86400


def folder_size(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def media_files(folder: Path) -> list[Path]:
    return sorted(folder.glob("media.*"))


def files_of(folder: Path) -> list[dict]:
    """Every file in a job folder, biggest first, with the group it belongs to."""
    out = []
    for p in folder.iterdir():
        if not p.is_file():
            continue
        group = ("audio" if p.name in TEMP_FILES["audio"] else
                 "preview" if p.name in TEMP_FILES["preview"] else
                 "media" if p.name.startswith("media.") else "keep")  # fmt: skip
        out.append({"name": p.name, "size": p.stat().st_size, "group": group})
    return sorted(out, key=lambda f: -f["size"])


def usage(store: JobStore) -> dict:
    """Disk use of the whole Sawtak folder and of every job."""
    jobs = []
    for job in store.list():
        folder = store.dir(job["id"])
        files = files_of(folder)
        jobs.append({
            "id": job["id"], "name": job["name"], "status": job["status"],
            "created": job["created"], "pinned": bool(job.get("pinned")),
            "size": sum(f["size"] for f in files), "files": files,
        })  # fmt: skip
    disk = shutil.disk_usage(store.home)
    return {
        "home": str(store.home),
        "jobs_dir": str(store.root),
        "total": sum(j["size"] for j in jobs),
        "disk_free": disk.free,
        "disk_total": disk.total,
        "jobs": jobs,
    }


def trim(store: JobStore, job_id: str, what: list[str]) -> int:
    """Delete some files of ONE finished job. `what` is any of audio, preview, media."""
    state = store.get(job_id)
    if state["status"] not in ("done", "error"):
        raise ValueError("this job is still running or waiting")
    folder, freed, changes = store.dir(job_id), 0, {}
    for group in what:
        names = (
            media_files(folder)
            if group == "media"
            else [folder / n for n in TEMP_FILES.get(group, [])]
        )
        for p in names:
            if p.is_file():
                freed += p.stat().st_size
                p.unlink()
        if group == "media":
            changes["media"] = ""  # the original is gone: the editor then has no player
        if group in ("preview", "media"):
            changes["preview"] = ""
    if changes:
        store.update(job_id, **changes)
    return freed


@dataclass
class Rules:
    """What a cleanup should remove. Pinned jobs are always skipped."""

    failed: bool = False  # jobs that ended in an error
    older_than_days: int = 0  # finished jobs older than this (0 = off)
    temp: bool = False  # audio.16k.wav of every finished job
    originals: bool = False  # the uploaded original + preview of finished jobs (keeps subtitles)


@dataclass
class Plan:
    delete_jobs: list[dict] = field(default_factory=list)  # {"id","name","size"}
    delete_files: list[dict] = field(default_factory=list)  # {"id","name","file","size"}
    bytes: int = 0

    def as_dict(self) -> dict:
        return {
            "delete_jobs": self.delete_jobs,
            "delete_files": self.delete_files,
            "bytes": self.bytes,
        }


def plan(store: JobStore, rules: Rules, now: float | None = None) -> Plan:
    """Work out what a cleanup WOULD remove, without removing anything."""
    now = now or time.time()
    result = Plan()
    for job in store.list():
        if job["status"] not in ("done", "error") or job.get("pinned"):
            continue  # running, waiting or pinned: hands off
        folder = store.dir(job["id"])
        size = sum(f["size"] for f in files_of(folder))
        old = rules.older_than_days > 0 and now - job["created"] > rules.older_than_days * DAY
        if (rules.failed and job["status"] == "error") or old:
            result.delete_jobs.append({"id": job["id"], "name": job["name"], "size": size})
            result.bytes += size
            continue
        if job["status"] != "done":
            continue
        groups = (["audio"] if rules.temp else []) + (
            ["media", "preview"] if rules.originals else []
        )
        for f in files_of(folder):
            if f["group"] in groups:
                result.delete_files.append(
                    {"id": job["id"], "name": job["name"], "file": f["name"], "size": f["size"]}
                )
                result.bytes += f["size"]
    return result


def execute(store: JobStore, plan_: Plan) -> int:
    """Carry out a plan; returns the bytes freed. Missing files are fine (already gone)."""
    freed = 0
    for j in plan_.delete_jobs:
        store.delete(j["id"])
        freed += j["size"]
    by_job: dict[str, list[str]] = {}
    for f in plan_.delete_files:
        by_job.setdefault(f["id"], []).append(f["file"])
    for job_id, names in by_job.items():
        folder = store.dir(job_id)
        changes = {}
        for name in names:
            p = folder / name
            if p.is_file():
                freed += p.stat().st_size
                p.unlink()
            if name.startswith("media."):
                changes["media"] = ""
            if name.startswith("media.") or name.startswith("preview"):
                changes["preview"] = ""
        if changes:
            store.update(job_id, **changes)
    return freed


def export_srt(store: JobStore, job_id: str, export_dir: str) -> Path | None:
    """Copy the best subtitles (your reviewed version if there is one) into your own folder."""
    if not export_dir:
        return None
    folder = store.dir(job_id)
    src = folder / "ar.reviewed.srt"
    if not src.is_file():
        src = folder / "ar.auto.srt"
    if not src.is_file():
        return None
    target_dir = Path(export_dir).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(store.get(job_id)["name"]).stem or job_id
    target = target_dir / f"{stem}.ar.srt"
    shutil.copyfile(src, target)
    return target


def bundle(store: JobStore, job_id: str) -> tuple[Path, list[str]]:
    """Everything the job has, in one ZIP: Arabic and English subtitles (your edited version if
    there is one), the original Arabic audio and the English dub. Returns (zip path, names).

    The Arabic audio is taken out of the original file once (AAC, small) and kept for next time.
    The dubbed video is not included, because it can be very large; it has its own download.
    """
    import re
    import subprocess
    import zipfile

    folder = store.dir(job_id)
    state = store.get(job_id)
    stem = re.sub(r"[^\w .-]+", "_", Path(state["name"]).stem).strip(" _") or job_id
    parts: list[tuple[Path, str]] = []
    for lang in ("ar", "en"):
        for name in (f"{lang}.reviewed.srt", f"{lang}.auto.srt"):
            if (folder / name).is_file():
                parts.append((folder / name, f"{stem}.{lang}.srt"))
                break
    media = folder / state["media"] if state.get("media") else None
    audio = folder / "ar.audio.m4a"
    if media and media.is_file() and not audio.is_file() and shutil.which("ffmpeg"):
        tmp = folder / "ar.audio.tmp.m4a"
        done = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(media), "-vn",
             "-c:a", "aac", "-b:a", "128k", str(tmp)],
            capture_output=True, text=True, check=False, timeout=1800,
        )  # fmt: skip
        if done.returncode == 0 and tmp.is_file():
            tmp.replace(audio)
        tmp.unlink(missing_ok=True)
    if audio.is_file():
        parts.append((audio, f"{stem}.ar.m4a"))
    if (folder / "dub.en.wav").is_file():
        parts.append((folder / "dub.en.wav", f"{stem}.en.wav"))
    if not parts:
        raise SawtakError("nothing to download yet")
    target = folder / "bundle.zip"
    conf = settings_mod.load(store.home)
    with zipfile.ZipFile(target, "w") as z:
        for path, arcname in parts:
            if path.suffix == ".srt":  # laid out on balanced lines, as set in Settings
                text = srt.laid_out(
                    srt.decode(path.read_bytes()), conf.max_chars, conf.lines_per_block
                )
                z.writestr(arcname, text.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            else:
                z.write(path, arcname, compress_type=zipfile.ZIP_STORED)
    return target, [n for _, n in parts]
