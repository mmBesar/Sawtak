# SPDX-License-Identifier: AGPL-3.0-or-later
"""Redo single lines from the editor: listen again, translate again."""

from __future__ import annotations

from pathlib import Path

import pytest

from sawtak import lineredo, srt, transcribe, translate
from sawtak.errors import SawtakError
from sawtak.jobs import JobStore


def _store(tmp_path, with_media=True):
    store = JobStore(tmp_path)
    job = store.create("talk.mp3")["id"]
    folder = store.dir(job)
    if with_media:
        (folder / "media.mp3").write_bytes(b"x")
        store.update(job, media="media.mp3")
    cues = [srt.Cue(i * 2.0, i * 2.0 + 1.8, t) for i, t in enumerate(["أ", "ب", "ج", "د"])]
    (folder / "ar.auto.srt").write_text(srt.format(cues), encoding="utf-8")
    return store, job, folder


def _engines(tmp_path):
    model = tmp_path / "m.bin"
    model.write_bytes(b"x")
    return transcribe.Engines(whisper_bin=Path("whisper"), whisper_model=model)


def test_listen_again_gives_each_way_once(tmp_path, monkeypatch):
    store, job, folder = _store(tmp_path)

    class Done:
        returncode = 0

    def fake_run(cmd, **kw):  # the cut: just make the clip exist
        Path(cmd[-1]).write_bytes(b"w")
        return Done()

    seen = []

    def fake_listen(store_, job_, engines, clip, folder_):
        seen.append(engines.extra)
        return lambda a, b, label: [
            srt.Cue(0, 1, "فيدورا" if "--prompt" in engines.extra else "دورة")
        ]

    monkeypatch.setattr(lineredo.subprocess, "run", fake_run)
    monkeypatch.setattr(transcribe, "_listen_again", fake_listen)
    monkeypatch.setattr(transcribe, "choose_models", lambda e, s: (e.whisper_model, None))
    out = lineredo.listen_again(store, job, _engines(tmp_path), [(2.0, 3.8)])
    assert [s["variant"] for s in out[0]["suggestions"]] == ["plain", "hint"]
    assert out[0]["suggestions"][1]["text"] == "فيدورا"
    assert not (folder / "again0.wav").exists()  # the clip is cleaned up


def test_listen_again_needs_the_original_file(tmp_path):
    store, job, _ = _store(tmp_path, with_media=False)
    with pytest.raises(SawtakError, match="original file"):
        lineredo.listen_again(store, job, _engines(tmp_path), [(0.0, 1.0)])


def test_translate_again_uses_the_arabic_under_the_line(tmp_path, monkeypatch):
    store, job, _ = _store(tmp_path)
    got = []

    def fake_translate(cues, chat, glossary, description, max_chars):
        got.append([c.text for c in cues])
        return [srt.Cue(c.start, c.end, f"en-{c.text}") for c in cues], []

    monkeypatch.setattr(translate, "translate_cues", fake_translate)
    monkeypatch.setattr(translate, "with_model", lambda *a, **k: a[4](None))
    out = lineredo.translate_again(store, job, [(4.0, 5.8)], [])
    assert out[0]["suggestions"] == [{"variant": "again", "text": "en-ج"}]
    assert "ج" in got[0] and len(got[0]) > 1  # the lines around it come along as context


def test_translate_again_with_no_arabic_under_it_says_so(tmp_path):
    store, job, _ = _store(tmp_path)
    with pytest.raises(SawtakError, match="no Arabic line"):
        lineredo.translate_again(store, job, [(100.0, 101.0)], [])
