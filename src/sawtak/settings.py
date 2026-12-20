# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings you can change from the web page (saved in <home>/settings.json)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

# How subtitles look on the video player (shared by every browser that opens the page).
STYLE_DEFAULT = {
    "size": 2.4,  # text size, as % of the player's width
    "bottom": 10,  # distance from the bottom, as % of the player's height
    "color": "#ffffff",
    "weight": 700,
    "shadow": "outline",  # none | soft | strong | outline
    "bg": "none",  # none | box (rounded box behind the text) | bar (full-width bar)
    "bg_opacity": 55,  # 0-100
}


def clean_style(raw: dict | None) -> dict:
    """Keep only known keys, each inside its allowed range; fill the rest from the defaults."""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(STYLE_DEFAULT)

    def num(key, low, high):
        try:
            out[key] = min(max(float(raw[key]), low), high)
        except (KeyError, TypeError, ValueError):
            pass

    num("size", 1.0, 6.0)
    num("bottom", 2, 40)
    num("bg_opacity", 0, 100)
    if raw.get("weight") in (400, 600, 700, 800):
        out["weight"] = raw["weight"]
    if raw.get("shadow") in ("none", "soft", "strong", "outline"):
        out["shadow"] = raw["shadow"]
    if raw.get("bg") in ("none", "box", "bar"):
        out["bg"] = raw["bg"]
    if isinstance(raw.get("color"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", raw["color"]):
        out["color"] = raw["color"].lower()
    return out


@dataclass
class Settings:
    threads: int = 8  # CPU threads for Whisper (the Orange Pi 6 has 12: 8 fast + 4 small)
    beam_size: int = 5  # whisper beam search: weighs this many candidates (measured: 5 beats 1)
    timing: str = "words"  # "words": time each subtitle from its words (exact); "classic": old way
    auto_continue: str = (
        "off"  # after a stage ends: "off", "translate" (1 -> 2) or "dub" (1 -> 2 -> 3)
    )
    max_chars: int = 42  # longest LINE of a subtitle, in characters
    lines_per_block: int = 2  # lines in one subtitle block; a longer text becomes more blocks
    translate_mode: str = "sentences"  # "sentences" (whole passages, best timing) or "lines"
    model_dirs: list[str] = field(default_factory=list)  # folders to look for models in
    whisper_model: str = ""  # chosen speech model (path); empty = automatic
    vad_model: str = ""  # chosen voice-detection model; empty = automatic
    llm_model: str = ""  # chosen translation model; empty = automatic (Stage 2)
    llm_bin: str = ""  # path of llama-server (empty = find it in your folders)
    llm_args: str = "-ngl 0 -np 1"  # extra llama-server options (CPU only, one slot)
    llm_url: str = ""  # use an already-running OpenAI-compatible server instead of starting one
    tts_python: str = ""  # Python of the voice environment (PyTorch); empty = automatic
    tts_model: str = ""  # Qwen3-TTS Base model folder; empty = automatic
    voice_text: str = ""  # exactly what is said in your voice sample
    whisper_prompt: bool = (
        True  # give Whisper the channel vocabulary so it spells technical names right
    )
    tts_dtype: str = "float32"  # float32 (safest) or bfloat16 (may be faster on this CPU)
    tts_temperature: float = 0.7  # lower = steadier voice and accent, higher = more varied
    dub_join: bool = True  # speak whole sentences (True) or one subtitle line at a time
    tts_batch: int = 4  # lines spoken together (faster, uses more RAM)
    dub_max_speed: float = 1.3  # a long line may be sped up at most this much
    dub_min_speed: float = 0.85  # a short line may be slowed down to this speed to fill its slot
    dub_max_early: float = 2.0  # seconds a line may start early to close a silence (0 = exact)
    dub_keep_pause: float = 1.5  # a pause in the original longer than this (intro, jingle) is kept
    dub_background: int = 0  # how loud the original sound stays under the dub, percent
    confirmed_models: list[str] = field(default_factory=list)  # unverified ones you accepted
    sub_style: dict = field(default_factory=lambda: dict(STYLE_DEFAULT))  # subtitle look
    auto_clean_days: int = 0  # remove finished, unpinned jobs older than this many days (0 = never)
    auto_delete_audio: bool = True  # delete the temporary audio.16k.wav when a job finishes
    export_dir: str = ""  # also copy every finished SRT into this folder (empty = off)

    def clean(self) -> Settings:
        """Keep every value inside a sensible range and of the right type."""
        cpus = os.cpu_count() or 4
        self.threads = min(max(int(self.threads), 1), cpus)
        self.max_chars = min(max(int(self.max_chars), 20), 120)
        self.lines_per_block = min(max(int(self.lines_per_block), 1), 3)
        self.beam_size = min(max(int(self.beam_size), 1), 10)
        self.translate_mode = (
            self.translate_mode if self.translate_mode in ("sentences", "lines") else "sentences"
        )
        if self.auto_continue not in ("off", "translate", "dub"):
            self.auto_continue = "off"
        self.timing = self.timing if self.timing in ("words", "classic") else "words"
        self.model_dirs = [str(d).strip() for d in self.model_dirs if str(d).strip()]
        self.confirmed_models = [str(m) for m in self.confirmed_models]
        self.sub_style = clean_style(self.sub_style)
        self.auto_clean_days = min(max(int(self.auto_clean_days), 0), 3650)
        self.auto_delete_audio = bool(self.auto_delete_audio)
        self.export_dir = str(self.export_dir or "").strip()
        self.tts_dtype = self.tts_dtype if self.tts_dtype in ("float32", "bfloat16") else "float32"
        self.tts_temperature = min(max(float(self.tts_temperature), 0.1), 1.0)
        self.dub_join = bool(self.dub_join)
        self.whisper_prompt = bool(self.whisper_prompt)
        self.tts_batch = min(max(int(self.tts_batch), 1), 16)
        self.dub_max_speed = min(max(float(self.dub_max_speed), 1.0), 1.6)
        self.dub_min_speed = min(max(float(self.dub_min_speed), 0.6), 1.0)
        self.dub_max_early = min(max(float(self.dub_max_early), 0.0), 6.0)
        self.dub_keep_pause = min(max(float(self.dub_keep_pause), 0.5), 30.0)
        self.dub_background = min(max(int(self.dub_background), 0), 100)
        for name in ("tts_python", "tts_model", "voice_text"):
            setattr(self, name, str(getattr(self, name) or "").strip())
        for name in ("whisper_model", "vad_model", "llm_model", "llm_url", "llm_bin", "llm_args"):
            setattr(self, name, str(getattr(self, name) or "").strip())
        return self


def load(home: Path) -> Settings:
    try:
        raw = json.loads((home / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    known = {k: v for k, v in raw.items() if k in Settings.__dataclass_fields__}
    try:
        return Settings(**known).clean()
    except (TypeError, ValueError):
        return Settings().clean()


def save(home: Path, data: dict) -> Settings:
    current = asdict(load(home))
    current.update({k: v for k, v in data.items() if k in Settings.__dataclass_fields__})
    new = Settings(**current).clean()
    home.mkdir(parents=True, exist_ok=True)
    (home / "settings.json").write_text(json.dumps(asdict(new), indent=1), encoding="utf-8")
    return new
