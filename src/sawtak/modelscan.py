# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find the models in your folders and say what each one is, and whether its licence is safe.

Nothing is downloaded, copied or moved: we only look. For each file we work out:

  role     speech (Whisper)  |  vad (voice detection)  |  llm (translation)  |  other
  licence  one of four states, shown as a coloured badge in the web page:
             verified     a human checked the model page; the licence is on our allowlist
             declared     the file itself says its licence and it is on our allowlist
             unverified   we do not know: check the model page before using it on the channel
             custom       the model has its own terms (not on the allowlist): read them first

GGUF files carry their own description in the first bytes of the file, so we read that
(architecture, name, size label and, when the maker wrote it, the licence).
"""

from __future__ import annotations

import os
import re
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import licences

# ---- reading the start of a GGUF file ---------------------------------------------

_FIXED = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_UNPACK = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q",
           11: "<q", 12: "<d"}  # fmt: skip
_FILE_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1",
               10: "Q2_K", 11: "Q3_K_S", 12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M",
               16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K", 32: "BF16"}  # fmt: skip


def _read_value(fh, vtype: int):
    if vtype == 8:  # string
        (n,) = struct.unpack("<Q", fh.read(8))
        return fh.read(n).decode("utf-8", errors="replace") if n < 1 << 20 else None
    if vtype in _FIXED:
        return struct.unpack(_UNPACK[vtype], fh.read(_FIXED[vtype]))[0]
    return None  # arrays and unknown types: not needed


def read_gguf_header(path: Path) -> dict:
    """The `general.*` entries of a GGUF file ({} if it is not GGUF). Reads a few KB only."""
    out: dict = {}
    try:
        with path.open("rb") as fh:
            if fh.read(4) != b"GGUF":
                return {}
            _version, _tensors, count = struct.unpack("<IQQ", fh.read(20))
            for _ in range(min(count, 200)):
                (klen,) = struct.unpack("<Q", fh.read(8))
                if klen > 512:
                    break
                key = fh.read(klen).decode("utf-8", errors="replace")
                if not key.startswith("general."):
                    break  # makers write general.* first; the rest is big and not needed
                (vtype,) = struct.unpack("<I", fh.read(4))
                value = _read_value(fh, vtype)
                if value is None:
                    break
                out[key] = value
    except (OSError, struct.error):
        return out
    return out


# ---- what we know about licences -------------------------------------------------


@dataclass(frozen=True)
class Known:
    pattern: str  # matched against the lower-case file name
    state: str
    spdx: str
    note: str


# "verified" is only written here when a human (or this project) read the model page.
KNOWN = [
    Known(r"silero", "verified", "MIT", "Silero VAD"),
    Known(r"^ggml-(tiny|base|small|medium|large)", "verified", "MIT / Apache-2.0",
          "OpenAI Whisper (large-v3 is Apache-2.0, turbo and older are MIT)"),
    Known(r"gemma-?4", "verified", "Apache-2.0", "Gemma 4 is Apache-2.0 (Google, April 2026)"),
    Known(r"qwen3", "verified", "Apache-2.0", "Qwen3 and Qwen3.5 model pages say apache-2.0"),
    Known(r"qwen2\.?5-coder-7b", "verified", "Apache-2.0", "Qwen2.5-Coder-7B"),
    Known(r"gemma-?[123](?!\d)", "custom", "Gemma Terms of Use",
          "Gemma 1-3 use Google's own terms, not Apache"),
    Known(r"nemotron", "custom", "NVIDIA Open Model License", "NVIDIA's own licence: read it"),
]  # fmt: skip


def licence_for(name: str, header: dict) -> dict:
    """{'state', 'spdx', 'note'} for a model file, from our list, else from the file itself."""
    low = name.lower()
    for known in KNOWN:
        if re.search(known.pattern, low):
            return {"state": known.state, "spdx": known.spdx, "note": known.note}
    declared = str(header.get("general.license") or "").strip()
    if declared:
        verdict = licences.check(declared)
        state = "declared" if verdict.ok else "custom"
        return {"state": state, "spdx": declared, "note": "stated inside the model file"}
    return {"state": "unverified", "spdx": "", "note": "unknown: check the model page"}


# ---- the scan --------------------------------------------------------------------


@dataclass
class ModelInfo:
    path: str
    name: str
    role: str
    size: int
    detail: str = ""  # e.g. "gemma4 · E4B · Q6_K"
    licence: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


_QUANT = re.compile(r"(IQ\d_\w+|Q\d_K_[SML]|Q\d_K|Q\d_\d|BF16|F16|F32)", re.IGNORECASE)
_HELPERS = ("mmproj", "mtp-", "-mtp", "vocab", "draft")


def classify(path: Path) -> ModelInfo | None:
    """Describe one file, or None if it is not a model we can use."""
    name, low = path.name, path.name.lower()
    try:
        size = path.stat().st_size
    except OSError:
        return None
    suffix = path.suffix.lower()
    if suffix == ".bin":
        if "silero" in low and low.startswith(("ggml-", "for-tests-")) and size > 100_000:
            # the Silero voice detector is under 1 MB; whisper.cpp ships it as "for-tests-silero-…"
            variant = low.removeprefix("for-tests-").removeprefix("ggml-")[: -len(".bin")]
            return ModelInfo(str(path), name, "vad", size, variant, licence_for(name, {}))
        if size < 5_000_000 or not low.startswith("ggml-"):
            return None  # tiny test models shipped with whisper.cpp
        variant = low[len("ggml-") : -len(".bin")]
        return ModelInfo(str(path), name, "speech", size, variant, licence_for(name, {}))
    if suffix == ".gguf":
        header = read_gguf_header(path)
        arch = str(header.get("general.architecture", ""))
        if not header or arch in ("clip", "mmproj") or any(h in low for h in _HELPERS):
            return None  # helper files (vision projectors, draft models) are not chosen by hand
        quant = (m.group(1).upper() if (m := _QUANT.search(name)) else "") or _FILE_TYPES.get(
            int(header.get("general.file_type", -1)), ""
        )
        bits = [arch, str(header.get("general.size_label", "")), quant]
        role = "llm"
        if "asr" in arch or "whisper" in arch:
            role = "other"
        return ModelInfo(str(path), name, role, size, " · ".join(b for b in bits if b),
                         licence_for(name, header))  # fmt: skip
    return None


def scan(folders: list[str | Path], max_depth: int = 3) -> list[ModelInfo]:
    """All usable models under the folders, biggest role groups first, sorted by name."""
    found: dict[str, ModelInfo] = {}
    for folder in folders:
        root = Path(folder).expanduser()
        if not root.is_dir():
            continue
        base = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            if len(Path(dirpath).parts) - base >= max_depth:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fname in filenames:
                if fname.lower().endswith((".bin", ".gguf")):
                    info = classify(Path(dirpath) / fname)
                    if info:
                        found[info.path] = info
    order = {"speech": 0, "vad": 1, "llm": 2, "other": 3}
    return sorted(found.values(), key=lambda m: (order.get(m.role, 9), m.name.lower()))


def default_pick(models: list[ModelInfo], role: str) -> ModelInfo | None:
    """The model used when you have not chosen one: verified first, then the best-known name."""
    mine = [m for m in models if m.role == role]
    if not mine:
        return None
    prefer = {"speech": ("large-v3-turbo", "large-v3"), "llm": ("gemma-4-e4b", "qwen3.5", "qwen3")}

    def quant_rank(m: ModelInfo) -> int:
        # Whisper: the 8-bit file of a model is about 2.8x faster to encode on the Orange Pi 6 with
        # the same text (measured), so it wins; the full-size file comes next; other sizes last.
        if role != "speech":
            return 0
        low = m.name.lower()
        return 0 if "-q8_0" in low else (1 if not re.search(r"-q\d", low) else 2)

    def rank(m: ModelInfo):
        state_rank = 0 if m.licence.get("state") in ("verified", "declared") else 1
        words = prefer.get(role, ())
        name_rank = next((i for i, w in enumerate(words) if w in m.name.lower()), len(words))
        return (state_rank, name_rank, quant_rank(m), m.size)

    return min(mine, key=rank)
