# SPDX-License-Identifier: AGPL-3.0-or-later
"""Jobs: one folder per video, with a small state file that the web page (and you) can read.

    <home>/jobs/<id>/
        state.json        what step we are on, progress, errors
        media.<ext>       your original file (never changed)
        audio.16k.wav     what the speech engine hears
        ar.raw.srt        exactly what Whisper wrote
        ar.auto.srt       after the term dictionary
        ar.reviewed.srt   after YOUR edits in the audit editor (this one wins)
        changes.json      every automatic dictionary change, per subtitle number
        log.txt           the engine's own messages

Because everything is a plain file, a job survives a restart and can be resumed or inspected.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from .errors import SawtakError


def default_home() -> Path:
    """Where Sawtak keeps jobs, the dictionary and settings: $SAWTAK_HOME or the XDG data dir."""
    if os.environ.get("SAWTAK_HOME"):
        return Path(os.environ["SAWTAK_HOME"]).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "sawtak"


STAGE1_STEPS = [
    ("prepare", "Prepare audio"),
    ("transcribe", "Transcribe"),
    ("repair", "Check for missing speech"),
    ("terms", "Fix terms"),
    ("write", "Write subtitles"),
]


def safe_name(name: str) -> str:
    """A file name that is safe to store: no folders, no odd characters."""
    base = Path(name.replace("\\", "/")).name
    base = re.sub(r"[^\w.\- ]", "_", base, flags=re.UNICODE).strip(" .") or "media"
    return base[:150]


class JobStore:
    """Creates jobs and keeps their state files. Safe to use from several threads."""

    def __init__(self, home: Path):
        self.home = home
        self.root = home / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    # ---- paths ----
    def dir(self, job_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{12}", job_id):
            raise SawtakError("bad job id")
        return self.root / job_id

    # ---- creating and reading ----
    def create(self, name: str, steps=STAGE1_STEPS) -> dict:
        job_id = secrets.token_hex(6)
        folder = self.dir(job_id)
        folder.mkdir(parents=True)
        state = {
            "id": job_id,
            "name": safe_name(name),
            "stage": "transcribe",
            "status": "queued",
            "created": time.time(),
            "error": "",
            "media": "",
            "duration": 0.0,
            "eta_seconds": None,
            "pinned": False,  # a pinned job is never removed by cleanup
            "description": "",  # a line about the video, used by the translator
            "en": {"status": "", "pct": None, "note": "", "error": "", "model": ""},  # stage 2
            "preview": "",  # "", "building", "ready" or "failed": the browser-playable copy
            "steps": [
                {"key": k, "label": label, "status": "pending", "pct": None, "note": ""}
                for k, label in steps
            ],
            "version": 0,
        }
        self._write(job_id, state)
        return state

    def get(self, job_id: str) -> dict:
        try:
            return json.loads((self.dir(job_id) / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SawtakError(f"unknown job {job_id}") from exc

    def list(self) -> list[dict]:
        jobs = []
        for p in self.root.iterdir():
            try:
                jobs.append(self.get(p.name))
            except SawtakError:
                continue
        return sorted(jobs, key=lambda j: -j["created"])

    # ---- changing ----
    def update(self, job_id: str, **fields) -> dict:
        with self._lock:
            state = self.get(job_id)
            state.update(fields)
            state["version"] += 1
            self._write(job_id, state)
            return state

    def step(self, job_id: str, key: str, **fields) -> dict:
        """Change one step, e.g. step(id, "transcribe", status="running", pct=40)."""
        with self._lock:
            state = self.get(job_id)
            for s in state["steps"]:
                if s["key"] == key:
                    s.update(fields)
            state["version"] += 1
            self._write(job_id, state)
            return state

    def log(self, job_id: str, message: str) -> None:
        """One timestamped line in the job's log.txt (the page shows it under "Log")."""
        stamp = time.strftime("%H:%M:%S")
        try:
            with (self.dir(job_id) / "log.txt").open("a", encoding="utf-8") as fh:
                fh.write(f"[{stamp}] {message}\n")
        except (OSError, SawtakError):
            pass  # logging must never break a job

    def read_log(self, job_id: str, tail: int = 300) -> str:
        try:
            text = (self.dir(job_id) / "log.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        lines = text.splitlines()
        cut = len(lines) - tail
        head = f"... ({cut} earlier lines hidden)\n" if cut > 0 else ""
        return head + "\n".join(lines[-tail:])

    def delete(self, job_id: str) -> None:
        import shutil

        shutil.rmtree(self.dir(job_id), ignore_errors=True)

    def _write(self, job_id: str, state: dict) -> None:
        path = self.dir(job_id) / "state.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)  # atomic: a reader never sees half a file
