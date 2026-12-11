# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cancel a running or waiting stage."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

from sawtak.jobs import JobStore
from sawtak.transcribe import Worker


def _wait(cond, seconds=10):
    end = time.time() + seconds
    while time.time() < end and not cond():
        time.sleep(0.05)
    return cond()


def test_cancelling_a_running_stage_stops_its_program(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("a.mp3")["id"]
    started = threading.Event()
    child = {}

    def slow_dub(job_id):  # a stage that waits for a program, like the voice program does
        child["p"] = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        started.set()
        child["p"].wait()
        return  # the stage ends by itself, as the real ones do

    worker = Worker(store, lambda: None, dub=slow_dub)
    store.update(job, dub={"status": "running"})
    worker.submit(job, "dub")
    assert started.wait(5)
    assert worker.cancel(job) is True
    assert _wait(lambda: not worker.busy())
    assert child["p"].poll() is not None  # the program is gone
    assert store.get(job)["dub"]["status"] == "error"
    assert store.get(job)["dub"]["error"] == "Cancelled by you."


def test_a_waiting_stage_is_skipped_and_shown_cancelled_at_once(tmp_path):
    store = JobStore(tmp_path)
    first, second = store.create("a.mp3")["id"], store.create("b.mp3")["id"]
    release, ran = threading.Event(), []

    def dub(job_id):
        ran.append(job_id)
        release.wait(10)

    worker = Worker(store, lambda: None, dub=dub)
    store.update(second, dub={"status": "queued"})
    worker.submit(first, "dub")
    assert _wait(lambda: ran == [first])
    worker.submit(second, "dub")
    assert worker.cancel(second) is True
    assert (
        store.get(second)["dub"]["error"] == "Cancelled by you."
    )  # at once, not when its turn comes
    release.set()
    assert _wait(lambda: not worker.busy())
    assert ran == [first]  # the cancelled one never ran


def test_nothing_to_cancel(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("a.mp3")["id"]
    assert Worker(store, lambda: None).cancel(job) is False
