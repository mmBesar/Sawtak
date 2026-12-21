# SPDX-License-Identifier: AGPL-3.0-or-later
"""Speaks English lines in your voice. Runs INSIDE the voice environment (the one with PyTorch).

Sawtak itself needs no PyTorch: it starts this file with the voice environment's Python:

    <voice python> voice_worker.py --model DIR --ref ref.wav --ref-text "..." \
        --lines lines.json --out DIR

lines.json is [{"n": 1, "text": "Hello", "slot": 2.5}, ...]. It writes <out>/line_<n>.wav and
prints "PROGRESS <done> <total>" after every batch, so the web page can show a progress bar.
This file imports nothing from Sawtak on purpose.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

TOKENS_PER_SECOND = 12  # Qwen3-TTS 12Hz: one audio step is 1/12 s
CHARS_PER_SECOND = 12  # a slow, safe estimate of speech speed, for the safety cap


def cap_for(texts: list[str]) -> int:
    """Stop a batch after this many audio steps (a safety net against a never-ending line)."""
    longest = max(len(t) for t in texts) / CHARS_PER_SECOND
    return min(900, max(60, int(longest * 1.8 * TOKENS_PER_SECOND) + 24))


def memory() -> str:
    """How much memory this engine holds now, its peak, and what the board still has free."""
    got: dict[str, int] = {}
    for path in ("/proc/self/status", "/proc/meminfo"):
        try:
            for line in Path(path).read_text().splitlines():
                key, _, rest = line.partition(":")
                if key in ("VmRSS", "VmHWM", "MemAvailable"):
                    got[key] = int(rest.split()[0]) // 1024
        except (OSError, ValueError):
            pass
    return (
        f"MEMORY now {got.get('VmRSS', '?')} MB, peak {got.get('VmHWM', '?')} MB, "
        f"board free {got.get('MemAvailable', '?')} MB"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--ref-text", default="")
    ap.add_argument("--lines", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--dtype", default="float32")
    ap.add_argument("--temperature", type=float, default=0.7)
    args = ap.parse_args()

    lines = json.loads(Path(args.lines).read_text(encoding="utf-8"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    todo = [x for x in lines if not (out / f"line_{x['n']}.wav").is_file()]  # resume after a stop

    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    torch.set_num_threads(args.threads)
    t0 = time.time()
    model = Qwen3TTSModel.from_pretrained(
        args.model, device_map="cpu", dtype=getattr(torch, args.dtype)
    )
    print(f"model loaded in {time.time() - t0:.0f}s", flush=True)
    print(memory(), flush=True)
    kw = {"ref_text": args.ref_text} if args.ref_text else {"x_vector_only_mode": True}
    prompt = model.create_voice_clone_prompt(ref_audio=args.ref, **kw)  # the voice, prepared once
    total, done = len(lines), len(lines) - len(todo)
    print(f"PROGRESS {done} {total}", flush=True)
    for i in range(0, len(todo), args.batch):
        batch = todo[i : i + args.batch]
        texts = [x.get("say") or x["text"] for x in batch]
        print(f"speaking lines {batch[0]['n']}-{batch[-1]['n']}: {memory()}", flush=True)
        wavs, sr = model.generate_voice_clone(
            text=texts, language="English", voice_clone_prompt=prompt,
            max_new_tokens=cap_for(texts), temperature=args.temperature,
            subtalker_temperature=args.temperature,
        )  # fmt: skip
        for x, w in zip(batch, wavs, strict=True):
            sf.write(out / f"line_{x['n']}.wav", w, sr)
        done += len(batch)
        print(memory(), flush=True)
        print(f"PROGRESS {done} {total}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
