# SPDX-License-Identifier: AGPL-3.0-or-later
"""Redo single lines from the editor: hear a stretch again, or translate lines again.

Both give back suggestions; nothing is written until you choose one in the editor."""

from __future__ import annotations

import dataclasses
import subprocess
from pathlib import Path

from . import settings as settings_mod
from . import srt, transcribe, translate, vocab
from .errors import SawtakError
from .jobs import JobStore

PAD = 0.4  # seconds of sound kept on each side of a stretch, so words at the edge are not cut


def listen_again(
    store: JobStore, job_id: str, engines: transcribe.Engines, spans: list[tuple[float, float]]
) -> list[dict]:
    """Run Whisper again on each stretch of the saved original, two ways, and return the texts:
    `plain` (no silence filter, no starting words) and `hint` (your vocabulary as a starting
    text, no silence filter). A stretch is never cut from the audio that was deleted after stage 1:
    it is cut from the original file."""
    folder, state = store.dir(job_id), store.get(job_id)
    media = folder / (state.get("media") or "")
    if not state.get("media") or not media.is_file():
        raise SawtakError(
            "the original file is not in this job any more, so it cannot be heard again"
        )
    settings = settings_mod.load(store.home)
    engines = dataclasses.replace(engines, threads=settings.threads, beam=settings.beam_size)
    model, _ = transcribe.choose_models(engines, settings)
    plain = dataclasses.replace(engines, whisper_model=model, vad_model=None)
    start_text = vocab.prompt(store.home)
    hint = dataclasses.replace(plain, extra=[*plain.extra, "--prompt", start_text])
    out = []
    for i, (start, end) in enumerate(spans):
        begin = max(0.0, start - PAD)
        clip = folder / f"again{i}.wav"
        cut = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{begin:.3f}", "-t", f"{end - begin + PAD:.3f}",
             "-i", str(media), "-vn", "-ar", "16000", "-ac", "1", str(clip)],
            capture_output=True, text=True, check=False, timeout=300,
        )  # fmt: skip
        if cut.returncode != 0 or not clip.is_file():
            raise SawtakError("could not cut that part from the original file")
        heard = []
        try:
            for label, eng in (("plain", plain), ("hint", hint)):
                again = transcribe._listen_again(store, job_id, eng, clip, folder)
                length = end - begin + PAD
                text = " ".join(c.text.strip() for c in again(0.0, length, label) if c.text.strip())
                if text and text not in [h["text"] for h in heard]:
                    heard.append({"variant": label, "text": text})
        finally:
            clip.unlink(missing_ok=True)
        out.append({"start": start, "end": end, "suggestions": heard})
    return out


def translate_again(
    store: JobStore, job_id: str, spans: list[tuple[float, float]], roots: list[Path]
) -> list[dict]:
    """Translate again the Arabic lines that sit under each stretch of the English, with the lines
    around them as context. Returns one text per stretch."""
    folder = store.dir(job_id)
    settings = settings_mod.load(store.home)
    arabic = srt.parse(translate.source_srt(store, job_id).read_text(encoding="utf-8"))
    glossary = translate.effective_glossary(store.home)
    description = store.get(job_id).get("description", "")
    wanted: list[tuple[int, int]] = []  # first and last Arabic line under each stretch
    for start, end in spans:
        inside = [
            i for i, c in enumerate(arabic) if start - 0.05 <= (c.start + c.end) / 2 <= end + 0.05
        ]
        if not inside:
            raise SawtakError("no Arabic line sits under that English line")
        wanted.append((inside[0], inside[-1]))
    result: list[dict] = []

    def work(chat) -> None:
        for (start, end), (first, last) in zip(spans, wanted, strict=True):
            lo, hi = max(0, first - 2), min(len(arabic), last + 3)
            english, _ = translate.translate_cues(
                arabic[lo:hi],
                chat,
                glossary,
                description,
                max_chars=settings.max_chars * settings.lines_per_block,
                mode=settings.translate_mode,
            )
            a, b = arabic[first].start, arabic[last].end
            mine = [
                c.text.strip() for c in english if a - 0.05 <= (c.start + c.end) / 2 <= b + 0.05
            ]
            text = " ".join(t for t in mine if t)
            result.append({"start": start, "end": end,
                           "suggestions": [{"variant": "again", "text": text}]})  # fmt: skip

    translate.with_model(store, job_id, settings, roots, work, folder / "log.txt")
    return result
