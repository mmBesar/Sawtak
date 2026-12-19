# SPDX-License-Identifier: AGPL-3.0-or-later
"""'Continue by itself': the next stage starts when the one before ended well."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from sawtak import dub as dub_mod
from sawtak import settings as settings_mod
from sawtak.jobs import JobStore
from sawtak.server import App
from sawtak.transcribe import Worker


def _wait(cond, seconds=10):
    end = time.time() + seconds
    while time.time() < end and not cond():
        time.sleep(0.05)
    return cond()


def test_the_default_is_off_and_bad_values_fall_back():
    assert settings_mod.Settings().auto_continue == "off"
    assert settings_mod.Settings(auto_continue="nonsense").clean().auto_continue == "off"
    assert settings_mod.Settings(auto_continue="dub").clean().auto_continue == "dub"


def test_worker_calls_after_for_a_finished_stage_but_not_a_cancelled_one(tmp_path):
    store = JobStore(tmp_path)
    ok, cancelled = store.create("a.mp3")["id"], store.create("b.mp3")["id"]
    seen, started, release = [], threading.Event(), threading.Event()

    def dub(job_id):
        if job_id == cancelled:
            started.set()
            release.wait(5)

    worker = Worker(store, lambda: None, dub=dub, after=lambda j, k: seen.append((j, k)))
    worker.submit(ok, "dub")
    assert _wait(lambda: (ok, "dub") in seen)
    worker.submit(cancelled, "dub")
    assert started.wait(5)
    worker.cancel(cancelled)
    release.set()
    assert _wait(lambda: not worker.busy())
    time.sleep(0.2)
    assert seen == [(ok, "dub")]


def _app(tmp_path, mode):
    settings_mod.save(tmp_path, {"auto_continue": mode})
    store = JobStore(tmp_path)
    submitted = []
    app = SimpleNamespace(
        home=tmp_path,
        store=store,
        worker=SimpleNamespace(submit=lambda j, k: submitted.append((j, k))),
        search_roots=lambda: [],
    )
    return app, store, submitted


def test_chain_does_nothing_when_off(tmp_path):
    app, store, submitted = _app(tmp_path, "off")
    job = store.create("a.mp3")["id"]
    store.update(job, status="done")
    App._chain(app, job, "transcribe")
    assert submitted == []


def test_chain_goes_from_stage_1_to_2_then_stops_when_set_to_translate(tmp_path):
    app, store, submitted = _app(tmp_path, "translate")
    job = store.create("a.mp3")["id"]
    (store.dir(job) / "ar.auto.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nمرحبا\n")
    store.update(job, status="done")
    App._chain(app, job, "transcribe")
    assert submitted == [(job, "translate")]
    assert store.get(job)["en"]["status"] == "queued"
    store.update(job, en={"status": "done"})
    App._chain(app, job, "translate")
    assert submitted == [(job, "translate")]  # translate-only mode does not dub


def test_chain_does_not_start_a_stage_that_already_ran_or_after_an_error(tmp_path):
    app, store, submitted = _app(tmp_path, "dub")
    job = store.create("a.mp3")["id"]
    (store.dir(job) / "ar.auto.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nمرحبا\n")
    store.update(job, status="error", error="boom")
    App._chain(app, job, "transcribe")
    store.update(job, status="done", en={"status": "done"})
    App._chain(app, job, "transcribe")  # a re-run of stage 1 must not redo stage 2
    assert submitted == []


def test_chain_dubs_only_when_the_voice_is_ready(tmp_path, monkeypatch):
    app, store, submitted = _app(tmp_path, "dub")
    job = store.create("a.mp3")["id"]
    store.update(job, en={"status": "done"})
    monkeypatch.setattr(dub_mod, "status", lambda *a: {"ready": False})
    App._chain(app, job, "translate")
    assert submitted == []
    monkeypatch.setattr(dub_mod, "status", lambda *a: {"ready": True})
    App._chain(app, job, "translate")
    assert submitted == [(job, "dub")]
    assert store.get(job)["dub"]["request"] == {"mode": "all", "lines": []}
