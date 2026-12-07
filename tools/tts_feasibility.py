#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 3 feasibility test: can THIS board clone your voice with Qwen3-TTS, and how fast?

This is a one-off test, kept apart from Sawtak, in its own virtual environment so nothing else
is touched.  It answers three questions: does it sound like you, how long does it take
(real-time factor: seconds of work per second of speech), and how much RAM does it need.

Set up once (the models, 2.5-5 GB, are downloaded once into HF_HOME):

    python3 -m venv /mnt/data/ai/tts-test/.venv && . /mnt/data/ai/tts-test/.venv/bin/activate
    pip install -U qwen-tts soundfile
    export HF_HOME=/mnt/data/ai/tts-test/hf-cache

Use a piece of your OWN voice, cut from a video you already have (no new recording needed):

    python /mnt/data/ai/Sawtak/tools/tts_feasibility.py \
        --media /mnt/data/ai/whisper/samples/fedora-99sec.wav \
        --srt   /mnt/data/ai/whisper/samples/fedora-99sec-ar-reviewed.srt \
        --start 0 --end 15 --out /mnt/data/ai/tts-test/out

Or give a ready clip and what it says:  --ref my.wav --ref-text "what I say in it"
Add --model Qwen/Qwen3-TTS-12Hz-1.7B-Base for the bigger, better model (default is 0.6B).
"""

from __future__ import annotations

import argparse
import re
import resource
import subprocess
import sys
import time
from pathlib import Path

SENTENCES = [  # real subtitle-style lines, short to long
    "The LXQt team announced version 2.5 on November 5th.",
    "The goal of this step is to reduce memory errors, "
    "and thus a class of security vulnerabilities.",
    "But if you have scripts that depend on precise details in the behavior of copy, move and "
    "delete commands, it is best to test them with the new versions before relying on them.",
]


def srt_text(path: Path, start: float, end: float) -> str:
    """The words spoken between two times, from an SRT file."""
    out = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = block.strip().splitlines()
        stamp = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+) --> (\d+):(\d+):(\d+)[,.](\d+)")
        m = next((stamp.match(x) for x in lines if "-->" in x), None)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        a, b = (
            g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000,
            g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000,
        )
        if a >= start - 0.05 and b <= end + 0.05:
            out.append(" ".join(lines[lines.index(next(x for x in lines if "-->" in x)) + 1 :]))
    return " ".join(out).strip()


def spoken_chunks(path: Path, groups: int = 3, per_group: int = 4) -> list[str]:
    """The first few sentences-worth of an English SRT: every `per_group` subtitles joined."""
    texts = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = block.strip().splitlines()
        at = next((i for i, x in enumerate(lines) if "-->" in x), None)
        if at is not None:
            texts.append(" ".join(lines[at + 1 :]).strip())
    chunks = [" ".join(texts[i : i + per_group]) for i in range(0, len(texts), per_group)]
    return [c for c in chunks if c][:groups]


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--media", help="audio/video with your voice")
    ap.add_argument("--srt", help="subtitles of that media (to know what you say)")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=15.0)
    ap.add_argument("--ref", help="a ready reference clip (instead of --media)")
    ap.add_argument("--ref-text", default="", help="exactly what is said in the reference clip")
    ap.add_argument(
        "--no-ref-text", action="store_true", help="clone from the voice only (lower quality)"
    )
    ap.add_argument("--model", default="Qwen/Qwen3-TTS-12Hz-0.6B-Base")
    ap.add_argument("--dtype", default="float32", choices=["float32", "bfloat16", "float16"])
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--say", help="an ENGLISH .srt made by Sawtak: speak its first lines")
    ap.add_argument(
        "--text", action="append", help="a COMPLETE English sentence to speak (repeatable)"
    )
    ap.add_argument("--groups", type=int, default=3, help="how many chunks of --say to speak")
    ap.add_argument(
        "--batch",
        action="store_true",
        help="speak ALL sentences in one go (reference prepared once): usually much faster",
    )
    ap.add_argument(
        "--max-new-tokens",
        type=int,
        default=600,
        help="stop a sentence after this many audio steps (12 per second); a safety cap",
    )
    ap.add_argument("--out", default="tts-out")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ref, ref_text = args.ref, args.ref_text
    if args.media:
        ref = str(out / "reference.wav")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", str(args.start), "-to", str(args.end),
             "-i", args.media, "-ac", "1", "-ar", "24000", ref],
            check=True,
        )  # fmt: skip
        if args.srt:
            ref_text = srt_text(Path(args.srt), args.start, args.end)
        print(f"reference clip: {ref}\nwhat it says:   {ref_text or '(nothing given)'}")
    if not ref:
        sys.exit("give --media (+ --srt) or --ref (+ --ref-text)")
    if not ref_text and not args.no_ref_text:
        sys.exit(
            "I need the words of the reference clip (--srt or --ref-text), or use --no-ref-text"
        )

    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    torch.set_num_threads(args.threads)
    t0 = time.time()
    model = Qwen3TTSModel.from_pretrained(
        args.model, device_map="cpu", dtype=getattr(torch, args.dtype)
    )
    took = time.time() - t0
    print(f"model loaded in {took:.0f}s ({args.model}, {args.dtype}, {args.threads} threads)")

    if args.text:
        sentences = args.text
    else:
        sentences = spoken_chunks(Path(args.say), args.groups) if args.say else SENTENCES
    ref_kw = {"x_vector_only_mode": True} if args.no_ref_text else {"ref_text": ref_text}
    cap = {"max_new_tokens": args.max_new_tokens}
    if args.batch:
        t = time.time()
        prompt = model.create_voice_clone_prompt(ref_audio=ref, **ref_kw)
        print(f"reference prepared once in {time.time() - t:.1f}s")
        for i, text in enumerate(sentences, 1):
            print(f"line {i} says: {text}")
        t = time.time()
        wavs, sr = model.generate_voice_clone(
            text=sentences, language="English", voice_clone_prompt=prompt, **cap
        )
        took, secs = time.time() - t, sum(len(w) for w in wavs) / sr
        for i, w in enumerate(wavs, 1):
            sf.write(out / f"line{i}.wav", w, sr)
            print(f"line {i}: {len(w) / sr:.1f}s of speech")
        print(
            f"ALL {len(wavs)} lines: {secs:.1f}s of speech in {took:.1f}s -> real-time factor "
            f"{took / secs:.2f}  (below 1.0 = faster than real time)"
        )
    else:
        for i, text in enumerate(sentences, 1):
            print(f"line {i} says: {text}")
            t = time.time()
            wavs, sr = model.generate_voice_clone(
                text=text, language="English", ref_audio=ref, **ref_kw, **cap
            )
            took, secs = time.time() - t, len(wavs[0]) / sr
            sf.write(out / f"line{i}.wav", wavs[0], sr)
            print(
                f"line {i}: {secs:.1f}s of speech in {took:.1f}s -> real-time factor "
                f"{took / secs:.2f}  (below 1.0 = faster than real time)"
            )
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(
        f"peak RAM used by this test: {peak:.0f} MB\nListen to: {out}/line1.wav line2.wav line3.wav"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
