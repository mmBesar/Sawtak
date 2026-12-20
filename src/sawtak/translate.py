# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 2: Arabic subtitles -> English subtitles, with a local model (llama.cpp).

Input is ANY Arabic SRT (from stage 1, from your audit, or a file you bring). Quality comes from
what we tell the model, not from a bigger model:

  * a glossary (Arabic as spoken = the real English term), only the entries a batch needs
  * a short description of the video, written by you
  * a few lines of context before each batch (the Arabic AND our English for them)
  * small batches, strict `N: text` format, and a retry line by line if something is missing

The model comes from a running server you point us to (`llm_url`, any OpenAI-compatible one such
as llama-server) or, by default, Sawtak starts `llama-server` itself with the model you chose and
stops it afterwards, so it does not eat RAM while you do other things.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import modelscan, runlog, srt, subsplit
from . import settings as settings_mod
from .asrbench import _walk, runs_on_this_machine
from .errors import SawtakError
from .jobs import JobStore

GLOSSARY_DEFAULT = Path(__file__).with_name("glossary.default.txt")
_LINE = re.compile(r"^\s*(\d+)\s*[:.)\-]\s*(.+?)\s*$")
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


# ---- glossary -------------------------------------------------------------------------------
def load_glossary(home: Path) -> str:
    path = home / "glossary.txt"
    if not path.is_file():
        home.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(GLOSSARY_DEFAULT, path)
    return path.read_text(encoding="utf-8")


def effective_glossary(home: Path) -> list[tuple[str, str]]:
    """The built-in entries (new ones arrive with every update) overlaid by YOUR glossary file."""
    pairs = dict(parse_glossary(GLOSSARY_DEFAULT.read_text(encoding="utf-8")))
    pairs.update(dict(parse_glossary(load_glossary(home))))
    return list(pairs.items())


def parse_glossary(text: str) -> list[tuple[str, str]]:
    pairs = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            ar, en = (p.strip() for p in line.split("=", 1))
            if ar and en:
                pairs.append((ar, en))
    return pairs


_TOPICS = (
    "Topics of the channel: Linux distributions and the kernel, file systems, containers, "
    "NAS and self-hosting, single-board computers (Orange Pi, Raspberry Pi, Radxa, RK3588), "
    "mini PCs, networking, local AI and open-source software. Every Arabic word that has a "
    "technical meaning gets its technical English sense, never its everyday one: for example "
    "إهمال is deprecation (deprecated), not neglect; نواة is the kernel; وضع is a mode; "
    "حزمة is a package; مستودع is a repository; أداء is performance; إصدار is a release or "
    "version. Names of products, file systems and commands stay in Latin letters exactly "
    "as written (Btrfs, EXT4, ZFS, systemd, DNF)."
)
_R_COMMANDS = (
    "- Command and program names keep their real spelling (cp, mv, rm, uutils, systemd), "
    "not capitals.",
)
_R_TERMS = (
    "- Technical terms are spoken in Arabic letters (for example أر بي إم is RPM). "
    "Write the real English term or product name with its correct spelling and capitals.",
)
_R_NUMBERS = (
    "- Write numbers, versions and dates with digits (Fedora 45, version 26.10, January 2028), "
    "even when the Arabic spells them out in words.",
)
_R_NAMES = (
    "- Never replace a product or project named in the Arabic with a different one; if a "
    "name is unclear, keep it as written.",
    "- Translate only what is said; do not add explanations.",
)


# ---- the prompt -----------------------------------------------------------------------------
def build_prompt(
    batch: list[srt.Cue],
    numbers: list[int],
    glossary: list[tuple[str, str]],
    description: str = "",
    context: list[tuple[str, str]] | None = None,
    max_chars: int = 42,
    ahead: list[str] | None = None,
) -> str:
    text = " ".join(c.text for c in batch)
    used = [f"{a} = {e}" for a, e in glossary if a in text]
    parts = [
        "You translate subtitles for an Arabic (Egyptian dialect) Linux and technology "
        "YouTube channel into natural, concise English.",
        _TOPICS,
        "Rules:",
        "- Output exactly one line per input line, in the form `N: English text`, "
        "using the same numbers. No notes, no extra lines.",
        "- Never merge, drop or reorder lines. Each line must carry the meaning of its own "
        "Arabic line, but a sentence often runs over several lines: read the lines before and "
        "after, keep the same subject across them, and write each line as a natural part of "
        "the whole sentence.",
        "- Subtitle style: a line that continues the previous sentence starts with a lowercase "
        "letter and the previous line has no full stop; a new sentence starts with a capital.",
        *_R_COMMANDS,
        *_R_TERMS,
        f"- Keep each line short, about {max_chars} characters or fewer when possible.",
        *_R_NUMBERS,
        *_R_NAMES,
    ]
    if description.strip():
        parts.append(f"\nAbout this video: {description.strip()}")
    if used:
        parts.append("\nGlossary (always use these):\n" + "\n".join(used))
    if context:
        parts.append(
            "\nPrevious lines, for context only (do not translate again):\n"
            + "\n".join(f"{ar}  ->  {en}" for ar, en in context)
        )
    if ahead:
        parts.append(
            "\nLines that come next, for context only (do not translate):\n" + "\n".join(ahead)
        )
    parts.append(
        "\nTranslate these lines:\n"
        + "\n".join(f"{n}: {c.text}" for n, c in zip(numbers, batch, strict=True))
    )
    return "\n".join(parts)


_ARABIC = re.compile("[\u0600-\u06ff]")


_EASTERN = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text.translate(_EASTERN)))


def fragment_prompt(before: str, line: str, after: str, description: str = "") -> str:
    """Last try for a stubborn line: it is a PIECE of a sentence, say so, show its neighbours."""
    return (
        "Translate ONE subtitle from Egyptian Arabic to English. It is only a piece of a longer "
        "sentence, so a short, incomplete English phrase is correct. Keep technical names "
        "(Btrfs, EXT4, Linux commands) exactly as written and keep every number. "
        "Reply with the English only: no Arabic, no explanation, no numbering.\n"
        + (f"Video: {description}\n" if description else "")
        + f"Arabic before (context only): {before or '-'}\n"
        + f"Arabic after (context only): {after or '-'}\n"
        + f"Translate this piece:\n{line}"
    )


def clean_single(reply: str) -> str:
    reply = _THINK.sub("", reply).replace("```", "").strip()
    for line in reply.splitlines():
        line = re.sub(r"^\s*\d+\s*[:.)-]\s*", "", line).strip().strip('"')
        if line:
            return line
    return ""


def looks_bad(english: str, arabic: str) -> bool:
    """A translation that cannot be right: empty, still Arabic, stuck repeating, or far too long."""
    if not english.strip() or _ARABIC.search(english):
        return True
    words = re.findall(r"[a-z0-9']+", english.lower())
    if len(words) >= 6:
        for n, limit in ((2, 3), (3, 2)):  # a phrase said again and again = the model is stuck
            grams = [tuple(words[i : i + n]) for i in range(len(words) - n + 1)]
            if max(grams.count(g) for g in set(grams)) >= limit:
                return True
    if _numbers(arabic) - _numbers(english):
        return True  # a number was lost or changed (2028 -> 208)
    return len(english) > 4 * len(arabic) + 40


def parse_reply(reply: str, numbers: list[int]) -> dict[int, str]:
    """`N: text` lines -> {N: text}. Thinking blocks, code fences and chatter are ignored.

    A model sometimes wraps one item over two lines (`8: the war ... OnlyOffice,` then `but as
    usual ...`). The second line has no number but it is part of item 8, so it is joined to it;
    a blank line ends the item, so chatter after the list is not glued on."""
    reply = _THINK.sub("", reply).replace("```", "")
    found: dict[int, str] = {}
    current: int | None = None
    for line in reply.splitlines():
        if not line.strip():
            current = None
            continue
        m = _LINE.match(line)
        if m and int(m.group(1)) in numbers:
            n = int(m.group(1))
            if n in found:  # a repeated number: ignore it, as before
                current = None
            else:
                found[n] = m.group(2).strip().strip('"')
                current = n
        elif m and re.match(r"^\s*\d+\s*[:)]", line):  # a numbered line we did not ask for
            current = None
        elif current is not None:  # no item number: the rest of the item above
            found[current] = (found[current] + " " + line.strip().strip('"')).strip()
    return found


# ---- talking to the model -------------------------------------------------------------------
@dataclass
class LlmClient:
    """OpenAI-compatible chat endpoint (llama-server, or anything else you run)."""

    base_url: str
    model: str = ""
    timeout: int = 900

    def chat(self, prompt: str) -> str:
        body = {
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "max_tokens": 1024,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},  # no long "thinking" on Qwen3
        }
        if self.model:
            body["model"] = self.model
        req = urllib.request.Request(
            self.base_url.rstrip("/") + "/v1/chat/completions",
            json.dumps(body).encode(),
            {"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310 - local
                return json.load(r)["choices"][0]["message"]["content"] or ""
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            raise SawtakError(f"the translation model did not answer: {exc}") from exc


class LlamaServer:
    """Start `llama-server` with one model on a free local port; stop it when done."""

    def __init__(
        self, binary: Path, model: Path, threads: int, log: Path, ctx: int = 4096,
        extra: list[str] | None = None,
    ):  # fmt: skip
        self.binary, self.model, self.threads, self.ctx, self.log = binary, model, threads, ctx, log
        self.extra = list(extra) if extra is not None else ["-ngl", "0", "-np", "1"]
        # A slow or non-conformant GPU driver (like panvk on Mali) can make prompt reading
        # 20x slower even with -ngl 0, because llama.cpp still sends big batches to it.
        # So unless you choose a device yourself (-dev / --device), use the CPU only.
        if not any(a in ("-dev", "--device") for a in self.extra):
            self.extra += ["--device", "none"]
        self.proc: subprocess.Popen | None = None
        self.url = ""

    def __enter__(self) -> LlamaServer:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cmd = [
            str(self.binary), "-m", str(self.model), "-c", str(self.ctx),
            "-t", str(self.threads), "--host", "127.0.0.1", "--port", str(port),
            *self.extra,
        ]  # fmt: skip
        self._log = self.log.open("ab")
        self._log.write(("\n$ " + " ".join(cmd) + "\n").encode())
        # llama.cpp builds keep their libraries (libllama.so, libggml*.so) next to the program;
        # make sure the program can always find them, wherever it is started from.
        here = str(Path(self.binary).resolve().parent)
        self.proc = subprocess.Popen(  # noqa: S603
            cmd, stdout=self._log, stderr=subprocess.STDOUT, env=_library_env(self.binary), cwd=here
        )
        self.url = f"http://127.0.0.1:{port}"
        deadline = time.time() + 600  # loading a big model from a slow disk can take minutes
        while time.time() < deadline:
            if self.proc.poll() is not None:
                self._log.flush()
                tail = (
                    self.log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-8:]
                )
                raise SawtakError("llama-server stopped at start:\n" + "\n".join(tail))
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=2) as r:  # noqa: S310
                    if r.status == 200:
                        return self
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(1)
        raise SawtakError("llama-server did not become ready in 10 minutes")

    def crashed(self) -> str:
        """ "" while the server is alive; otherwise how it ended, with its own last messages."""
        if self.proc is None:
            return ""
        try:
            self.proc.wait(3)  # it may still be going down when the connection broke
        except subprocess.TimeoutExpired:
            return ""
        self._log.flush()
        tail = self.log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-8:]
        code = self.proc.returncode
        hint = " (killed: probably out of memory)" if code in (-9, 137) else ""
        return f"llama-server stopped while translating, exit code {code}{hint}:\n" + "\n".join(
            tail
        )

    def __exit__(self, *exc) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._log.close()


def _library_env(binary: Path) -> dict[str, str]:
    here = str(Path(binary).resolve().parent)
    return {**os.environ, "LD_LIBRARY_PATH": here + ":" + os.environ.get("LD_LIBRARY_PATH", "")}


def probe(binary: Path) -> str:
    """ "" if this llama-server starts on this machine, else the reason (its own first error)."""
    try:
        out = subprocess.run(  # noqa: S603
            [str(binary), "--version"], capture_output=True, text=True, timeout=30,
            env=_library_env(binary), cwd=Path(binary).resolve().parent, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if out.returncode == 0:
        return ""
    lines = (out.stderr or out.stdout).strip().splitlines()
    return lines[0] if lines else f"exit code {out.returncode}"


def build_of(binary: Path) -> int:
    """The llama.cpp build number of this program (0 if it does not say): newer is better."""
    try:
        out = subprocess.run(  # noqa: S603
            [str(binary), "--version"], capture_output=True, text=True, timeout=30,
            env=_library_env(binary), cwd=Path(binary).resolve().parent, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return 0
    m = re.search(r"version:\s*(\d+)", (out.stdout or "") + (out.stderr or ""))
    return int(m.group(1)) if m else 0


def find_llama_server(roots: list[Path], max_depth: int = 6) -> Path:
    """The first llama-server on this machine that really STARTS.

    You may have several builds (other distros, other CPUs). A build made for a newer system
    fails on load, so every candidate is tried with --version and the first good one wins.
    """
    candidates: list[Path] = []
    if on_path := shutil.which("llama-server"):
        candidates.append(Path(on_path))
    found = sorted(
        folder / "llama-server"
        for folder, files in _walk(roots, max_depth)
        if "llama-server" in files and os.access(folder / "llama-server", os.X_OK)
    )
    candidates += [p for p in found if p not in candidates]
    failures, working = [], []
    for path in candidates:
        if not runs_on_this_machine(path):
            continue
        why = probe(path)
        if not why:
            working.append(path)
        else:
            failures.append(f"{path}\n    {why}")
    if working:  # several builds work: take the newest (older ones can mishandle new models)
        return max(working, key=build_of)
    if failures:
        raise SawtakError(
            "found llama-server but none of them starts here:\n" + "\n".join(failures)
        )
    raise SawtakError("llama-server not found (use --search DIR, or set its path in Settings)")


def choose_llm(settings: settings_mod.Settings, roots: list[Path]) -> Path:
    if settings.llm_model and Path(settings.llm_model).is_file():
        return Path(settings.llm_model)
    pick = modelscan.default_pick(modelscan.scan(roots) if roots else [], "llm")
    if pick is None:
        raise SawtakError(
            "no translation model found. Add the folder with your GGUF model in "
            "Settings (Models) and choose one, or set an LLM address."
        )
    return Path(pick.path)


# ---- sentences: translate whole passages, then lay the English back on the Arabic timing -----
# Asking a model to translate line by line makes it move words from one line to the next, so the
# English slides out of place. Here the model gets whole passages (cut at real pauses) and never
# sees a line break; Sawtak then cuts the English where the Arabic words were spoken.
PAUSE = 0.7  # seconds of silence between two Arabic lines that end a passage
PASSAGE_WORDS = 40  # a passage never holds more Arabic words than this
PASSAGE_SECONDS = 16.0
BATCH_WORDS = 140  # Arabic words sent to the model in one go
_SENTENCE_END = re.compile(r"[.!?؟…]$")
_WEAK_END = frozenset(
    "a an the of to in on at for with by from and or but so that which who is are was were be "
    "as our my your his her their this these those its if than into about not we i you it they "
    "he she".split()
)
_JOIN_START = frozenset("and but so because which who when while then or that although if".split())


def passages(cues: list[srt.Cue]) -> list[list[int]]:
    """Indexes of the Arabic lines, grouped into passages spoken in one go."""
    out: list[list[int]] = []
    cur: list[int] = []
    words = 0
    for i, c in enumerate(cues):
        n = len(c.text.split())
        if cur:
            prev = cues[cur[-1]]
            if (
                c.start - prev.end >= PAUSE
                or words + n > PASSAGE_WORDS
                or c.end - cues[cur[0]].start > PASSAGE_SECONDS
                or _SENTENCE_END.search(prev.text.strip())
            ):
                out.append(cur)
                cur, words = [], 0
        cur.append(i)
        words += n
    if cur:
        out.append(cur)
    return out


def build_passage_prompt(
    items: list[str],
    numbers: list[int],
    glossary: list[tuple[str, str]],
    description: str = "",
    context: list[tuple[str, str]] | None = None,
    ahead: list[str] | None = None,
) -> str:
    text = " ".join(items)
    used = [f"{a} = {e}" for a, e in glossary if a in text]
    parts = [
        "You translate the speech of an Arabic (Egyptian dialect) Linux and technology "
        "YouTube channel into natural, fluent English.",
        _TOPICS,
        "Rules:",
        "- Each numbered item is one passage that was spoken in one go (it may hold several "
        "sentences). Translate every item completely, from its first word to its last, as one "
        "English passage on ONE line, in the form `N: English text`, using the same numbers. "
        "No notes, no extra lines.",
        "- Never merge items, never split an item, never move words from one item into "
        "another, and never leave out the end of an item. All of the Arabic of an item, and "
        "only that, goes into the English of the same item.",
        "- Write fluent English with the punctuation a person would use: full stops and "
        "commas where they belong.",
        *(
            [
                "- A | inside an item separates the lines of the original subtitle. Put a | in "
                "your English at the place where each of those lines ends: exactly as many | as "
                "in the Arabic, in the same order, so the English can be shown at the same time "
                "as the Arabic. Never put a | at the start or the end of an item, and never "
                "leave out words to make a | fit."
            ]
            if "|" in text
            else []
        ),
        *_R_COMMANDS,
        *_R_TERMS,
        *_R_NUMBERS,
        *_R_NAMES,
    ]
    if description.strip():
        parts.append(f"\nAbout this video: {description.strip()}")
    if used:
        parts.append("\nGlossary (always use these):\n" + "\n".join(used))
    if context:
        parts.append(
            "\nPrevious passages, for context only (do not translate again):\n"
            + "\n".join(f"{ar}  ->  {en}" for ar, en in context)
        )
    if ahead:
        parts.append(
            "\nThe passage that comes next, for context only (do not translate):\n"
            + "\n".join(ahead)
        )
    parts.append(
        "\nTranslate these passages:\n"
        + "\n".join(f"{n}: {t}" for n, t in zip(numbers, items, strict=True))
    )
    return "\n".join(parts)


def split_marks(english: str, lines: int) -> tuple[str, list[int] | None]:
    """The English of a passage without the | marks, and where the model put them (the number of
    words before each of the `lines - 1` marks). No hints when the marks are not usable: a wrong
    number of them, or a line with nothing in it."""
    parts = [p.strip() for p in english.split("|")]
    clean = " ".join(p for p in parts if p)
    if lines < 2 or len(parts) != lines or not all(parts):
        return clean, None
    hints, total = [], 0
    for p in parts[:-1]:
        total += len(p.split())
        hints.append(total)
    return clean, hints


def _norm(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def anchors(arabic: str) -> list[str]:
    """Latin names and numbers in an Arabic line: they must survive into its English."""
    text = arabic.translate(_EASTERN)
    return [_norm(w) for w in re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", text)] + re.findall(
        r"\d+", text
    )


def missing_anchors(arabic: str, english: str) -> list[str]:
    have = set(re.findall(r"\d+", english))
    for w in english.split():
        have.add(_norm(w))
        have.update(_norm(part) for part in re.split(r"[-/_.]", w))
    return [a for a in anchors(arabic) if a not in have]


def _bad_passage(english: str, arabic: str) -> bool:
    return looks_bad(english, arabic) or bool(missing_anchors(arabic, english))


def _cut_score(words: list[str], c: int) -> float:
    """How good is a cut after word c-1: at a full stop or comma, not after a lone 'the'."""
    last, nxt = words[c - 1], (words[c] if c < len(words) else "")
    score = 0.0
    if last[-1] in ".!?…":
        score += 3
    elif last[-1] in ",;:—":
        score += 2
    if _norm(last) in _WEAK_END:
        score -= 3
    if _norm(nxt) in _JOIN_START:
        score += 1
    return score


def lay_over(cues: list[srt.Cue], english: str, hints: list[int] | None = None) -> list[str]:
    """Cut one English passage into one piece per Arabic line, so every piece starts about when
    its Arabic line is spoken. Cuts follow how many Arabic words each line has, are pulled to
    the nearest natural place (a comma, a full stop), and a Latin name or number in an Arabic
    line keeps the English word for it inside that line's piece. `hints` (where the model said
    each Arabic line ends) replace the Arabic proportions when they are given."""
    words = english.split()
    k, m = len(cues), len(words)
    if k == 1 or m == 0:
        return [" ".join(words)] + [""] * (k - 1)
    weights = [max(len(c.text.split()), 1) for c in cues]
    total = sum(weights)
    lo_a, hi_a = [0] * (k + 1), [m] * (k + 1)  # limits that come from the names and numbers
    last_pos = 0
    for j, c in enumerate(cues):
        target = round(m * sum(weights[:j]) / total)
        for a in anchors(c.text):
            spots = [
                i
                for i, w in enumerate(words)
                if i >= last_pos and a in (_norm(w), *re.findall(r"\d+", w))
            ]
            if not spots:
                continue
            at = min(spots, key=lambda i: abs(i - target))
            if j > 0:
                hi_a[j] = min(hi_a[j], at)
            lo_a[j + 1] = max(lo_a[j + 1], at + 1)
            last_pos = at
    cut = [0] * (k + 1)
    cut[k] = m
    one = 1 if m >= k else 0
    use = hints if hints and len(hints) == k - 1 else None
    pull = 2.0 if use else 0.8  # how strongly a cut is kept near where it was aimed
    for j in range(1, k):
        target = use[j - 1] if use else round(m * sum(weights[:j]) / total)
        floor, ceil = cut[j - 1] + one, m - (k - j) * one
        lo, hi = max(floor, lo_a[j]), min(ceil, hi_a[j])  # what the names and numbers allow
        if lo > hi:  # they disagree with each other: follow the Arabic length alone
            lo = hi = min(max(target, floor), ceil)
        else:  # stay near the Arabic proportions, unless a name or number is further away
            near_lo, near_hi = max(lo, target - 4), min(hi, target + 4)
            if near_lo <= near_hi:
                lo, hi = near_lo, near_hi
        pick = max(
            range(lo, hi + 1),
            key=lambda c, t=target: (
                (_cut_score(words, c) if 0 < c < m else 0) - pull * abs(c - t),
                -abs(c - t),
            ),
        )
        cut[j] = pick
    return [" ".join(words[cut[j] : cut[j + 1]]) for j in range(k)]


def _translate_sentences(
    cues: list[srt.Cue],
    chat: Callable[[str], str],
    glossary: list[tuple[str, str]],
    description: str,
    max_chars: int,
    progress: Callable[[int, int], None] | None,
) -> tuple[list[srt.Cue], list[int]]:
    groups = passages(cues)
    texts = [" ".join(cues[i].text for i in g) for g in groups]
    marked = [" | ".join(cues[i].text for i in g) for g in groups]  # | = where a line ends
    english: dict[int, str] = {}
    hints: dict[int, list[int] | None] = {}
    flagged: list[int] = []

    def ask(idx: list[int]) -> tuple[dict[int, str], dict[int, list[int] | None]]:
        nums = [i + 1 for i in idx]
        reply = parse_reply(
            chat(
                build_passage_prompt(
                    [marked[i] for i in idx],
                    nums,
                    glossary,
                    description,
                    [
                        (texts[i], english[i + 1])
                        for i in range(max(0, idx[0] - 2), idx[0])
                        if i + 1 in english
                    ],
                    texts[idx[-1] + 1 : idx[-1] + 2],
                )
            ),
            nums,
        )
        found: dict[int, list[int] | None] = {}
        for n in list(reply):
            reply[n], found[n] = split_marks(reply[n], len(groups[n - 1]))
        return reply, found

    done, p = 0, 0
    while p < len(groups):
        q, words = p, 0
        while q < len(groups) and (q == p or words + len(texts[q].split()) <= BATCH_WORDS):
            words += len(texts[q].split())
            q += 1
        got, found = ask(list(range(p, q)))
        for n in range(p + 1, q + 1):
            ar = texts[n - 1]
            if n not in got or _bad_passage(got[n], ar):  # one more try, this passage alone
                alone, again = ask([n - 1])
                if n in alone and (n not in got or not _bad_passage(alone[n], ar)):
                    got[n], found[n] = alone[n], again[n]
                elif n not in got:
                    got[n], found[n] = alone.get(n, ""), again.get(n)
            if not got.get(n) or _bad_passage(got[n], ar):
                flagged += [i + 1 for i in groups[n - 1]]  # a human must look at this passage
                if _ARABIC.search(got.get(n, "")):
                    got[n] = ""
            english[n], hints[n] = got[n], found.get(n)
        done += sum(len(g) for g in groups[p:q])
        if progress:
            progress(min(done, len(cues)), len(cues))
        p = q
    out: list[srt.Cue] = []
    for n, g in enumerate(groups, 1):
        mine = [cues[i] for i in g]
        if not english[n]:
            out += [srt.Cue(c.start, c.end, "") for c in mine]
            continue
        pieces = lay_over(mine, english[n], hints.get(n))
        for i, c, piece in zip(g, mine, pieces, strict=True):
            if piece and missing_anchors(c.text, piece) and (i + 1) not in flagged:
                flagged.append(i + 1)  # a name or number did not land in its own line
        slots = _fill_empty([(c.start, c.end, t) for c, t in zip(mine, pieces, strict=True)])
        for start, end, text in slots:
            out += subsplit.split_cue(srt.Cue(start, end, text), max_chars)
    return out, sorted(set(flagged))


def _fill_empty(slots: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]:
    """A line that got no words joins the line next to it, so no subtitle is left empty."""
    out: list[tuple[float, float, str]] = []
    pending: float | None = None
    for start, end, text in slots:
        if not text.strip():
            if out:
                out[-1] = (out[-1][0], end, out[-1][2])
            elif pending is None:
                pending = start
            continue
        out.append((pending if pending is not None else start, end, text))
        pending = None
    return out or slots


# ---- the translation itself -----------------------------------------------------------------
def translate_cues(
    cues: list[srt.Cue],
    chat: Callable[[str], str],
    glossary: list[tuple[str, str]],
    description: str = "",
    batch_size: int = 10,
    context_lines: int = 3,
    look_ahead: int = 2,
    max_chars: int = 42,
    progress: Callable[[int, int], None] | None = None,
    mode: str = "lines",
) -> tuple[list[srt.Cue], list[int]]:
    """Returns (English cues with the same timing, numbers of lines that need a human look).

    mode "sentences": whole passages are translated and laid back on the Arabic timing (no line
    can drift). mode "lines": the older way, line by line."""
    if mode == "sentences":
        return _translate_sentences(cues, chat, glossary, description, max_chars, progress)
    english: dict[int, str] = {}
    flagged: list[int] = []
    for start in range(0, len(cues), batch_size):
        idx = list(range(start, min(start + batch_size, len(cues))))
        batch = [cues[i] for i in idx]
        numbers = [i + 1 for i in idx]
        recent = range(max(0, start - context_lines), start)
        context = [(cues[i].text, english[i + 1]) for i in recent if (i + 1) in english]
        end = idx[-1] + 1
        ahead = [c.text for c in cues[end : end + look_ahead]]
        prompt = build_prompt(batch, numbers, glossary, description, context, max_chars, ahead)
        got = parse_reply(chat(prompt), numbers)
        for n, c in zip(
            numbers, batch, strict=True
        ):  # whatever is missing: ask again, one line alone
            if n not in got or looks_bad(got[n], c.text):
                alone = parse_reply(
                    chat(build_prompt([c], [n], glossary, description, None, max_chars)), [n]
                )
                if n in alone and (n not in got or not looks_bad(alone[n], c.text)):
                    got[n] = alone[n]
                elif n not in got:
                    got[n] = alone.get(n, "")
            if not got.get(n) or looks_bad(got[n], c.text):
                i = n - 1  # the stubborn line: show it with its neighbours as a fragment
                before = cues[i - 1].text if i > 0 else ""
                after = cues[i + 1].text if i + 1 < len(cues) else ""
                last = clean_single(chat(fragment_prompt(before, c.text, after, description)))
                if last and not looks_bad(last, c.text):
                    got[n] = last
            if not got.get(n) or looks_bad(got[n], c.text):
                flagged.append(n)  # a human must look at this one (it is shown in the editor)
                if _ARABIC.search(got.get(n, "")):
                    got[n] = ""
            english[n] = got[n]
        if progress:
            progress(min(start + batch_size, len(cues)), len(cues))
    for i, c in enumerate(cues, 1):  # a name or number that is not in its own line: look at it
        if english[i] and missing_anchors(c.text, english[i]) and i not in flagged:
            flagged.append(i)
    out: list[srt.Cue] = []
    for i, c in enumerate(cues, 1):
        out += (
            subsplit.split_cue(srt.Cue(c.start, c.end, english[i]), max_chars)
            if english[i]
            else [srt.Cue(c.start, c.end, "")]
        )
    return out, sorted(set(flagged))


def with_model(
    store: JobStore,
    job_id: str,
    settings: settings_mod.Settings,
    roots: list[Path],
    work: Callable[[Callable[[str], str]], None],
    log: Path,
) -> None:
    """Start the translation model (or use your own server), call work(chat), shut it down."""
    if settings.llm_url:
        work(LlmClient(settings.llm_url).chat)
        return
    chosen = settings.llm_bin or os.environ.get("SAWTAK_LLAMA_SERVER", "")
    binary = Path(chosen) if chosen else find_llama_server(roots)
    if chosen and not binary.is_file():
        raise SawtakError(f"llama-server not found at {chosen}")
    model = choose_llm(settings, roots)
    store.log(job_id, f"translating a few lines again with {model.name}")
    with LlamaServer(binary, model, settings.threads, log, extra=settings.llm_args.split()) as srv:
        client = LlmClient(srv.url)

        def guarded(prompt: str) -> str:
            try:
                return client.chat(prompt)
            except SawtakError as exc:
                if why := srv.crashed():
                    raise SawtakError(why) from exc
                raise

        work(guarded)


def mem_available_mb() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError):
        pass
    return -1


def source_srt(store: JobStore, job_id: str) -> Path:
    folder = store.dir(job_id)
    for name in ("ar.reviewed.srt", "ar.auto.srt"):
        if (folder / name).is_file():
            return folder / name
    raise SawtakError("this job has no Arabic subtitles yet")


def run_translate(
    store: JobStore,
    job_id: str,
    settings: settings_mod.Settings,
    roots: list[Path],
    client: LlmClient | None = None,
    description: str | None = None,
) -> None:
    """Translate one job's Arabic subtitles into en.auto.srt, reporting progress in its state."""
    home, folder = store.home, store.dir(job_id)
    started = time.time()
    store.update(job_id, en={"status": "running", "pct": 0, "note": "", "error": "", "model": "",
                             "started_at": started})  # fmt: skip
    try:
        cues = srt.parse(source_srt(store, job_id).read_text(encoding="utf-8"))
        if not cues:
            raise SawtakError("the Arabic subtitles are empty")
        desc = description if description is not None else store.get(job_id).get("description", "")
        glossary = effective_glossary(home)
        store.log(
            job_id,
            f"--- translating {len(cues)} subtitles; free RAM {mem_available_mb()} MB; "
            f"threads {settings.threads}; line {settings.max_chars} x {settings.lines_per_block}",
        )

        last = [started]

        def progress(done: int, total: int) -> None:
            now = time.time()
            store.log(job_id, f"translated {done}/{total} lines, last batch {now - last[0]:.1f}s, "
                              f"free RAM {mem_available_mb()} MB")  # fmt: skip
            last[0] = now
            left = (time.time() - started) / max(done, 1) * (total - done)
            store.update(job_id, en={**store.get(job_id)["en"], "pct": round(100 * done / total),
                                     "note": f"{done}/{total}", "eta": round(left)})  # fmt: skip

        def work(llm: LlmClient, label: str) -> None:
            store.update(job_id, en={**store.get(job_id)["en"], "model": label, "note": "ready"})

            raw = folder / "en.raw.txt"  # exactly what the model said, to look at when in doubt
            raw.write_text("", encoding="utf-8")

            def logged_chat(prompt: str) -> str:
                t0 = time.time()
                store.log(job_id, f"asking the model ({len(prompt)} characters) ...")
                reply = llm.chat(prompt)
                store.log(
                    job_id, f"model answered in {time.time() - t0:.1f}s ({len(reply)} characters)"
                )
                with raw.open("a", encoding="utf-8") as f:
                    f.write(f"=== question ({len(prompt)} characters)\n{prompt}\n")
                    f.write(f"=== answer ({len(reply)} characters)\n{reply}\n\n")
                return reply

            english, flagged = translate_cues(
                cues,
                logged_chat,
                glossary,
                desc,
                max_chars=settings.max_chars * settings.lines_per_block,
                progress=progress,
                mode=settings.translate_mode,
            )
            (folder / "en.auto.srt").write_text(srt.format(english), encoding="utf-8")
            (folder / "en.flags.json").write_text(json.dumps(flagged), encoding="utf-8")

        if client is not None:
            work(client, client.model or "custom")
        elif settings.llm_url:
            work(LlmClient(settings.llm_url), settings.llm_url)
        else:
            chosen = settings.llm_bin or os.environ.get("SAWTAK_LLAMA_SERVER", "")
            if chosen:
                binary = Path(chosen)
                if not binary.is_file():
                    raise SawtakError(f"llama-server not found at {chosen}")
            else:
                binary = find_llama_server(roots)
            model = choose_llm(settings, roots)
            store.log(job_id, f"llama-server: {binary}")
            store.log(job_id, f"model: {model} ({model.stat().st_size / 2**30:.1f} GiB)")
            store.log(job_id, f"options: {settings.llm_args or '(none)'}")
            store.update(job_id, en={**store.get(job_id)["en"], "note": "loading"})
            with LlamaServer(
                Path(binary), model, settings.threads, folder / "log.txt",
                extra=settings.llm_args.split(),
            ) as server:  # fmt: skip
                client = LlmClient(server.url)

                def guarded(prompt: str, _chat=client.chat, _server=server) -> str:
                    try:
                        return _chat(prompt)
                    except SawtakError as exc:
                        if why := _server.crashed():
                            raise SawtakError(why) from exc
                        raise

                client.chat = guarded  # type: ignore[method-assign]
                work(client, model.name)
        store.log(job_id, f"done in {time.time() - started:.0f}s")
        store.update(job_id, en={**store.get(job_id)["en"], "status": "done", "pct": 100,
                                 "note": "", "eta": 0, "flagged": len(english_flags(folder)),
                                 "seconds": round(time.time() - started)})  # fmt: skip
        state = store.get(job_id)
        runlog.record(
            home, "translate", job_id, time.time() - started, cues[-1].end if cues else 0,
            settings, {"llm": state["en"].get("model", "")},
            {"subtitles": len(cues), "flagged": len(english_flags(folder))},
            bench=bool(state.get("bench")),
        )  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - shown on the card, never kills the worker
        store.log(job_id, f"FAILED: {exc}")
        store.update(
            job_id, en={**store.get(job_id).get("en", {}), "status": "error", "error": str(exc)}
        )


def _repeats(recent: list[str], text: str) -> bool:
    """The line says again what one of the last lines said: it starts with the words the line
    before ended with, or begins exactly like one of the last three lines (4 words or more)."""
    words = re.findall(r"[a-z0-9']+", text.lower())
    seen = [re.findall(r"[a-z0-9']+", t.lower()) for t in recent[-3:]]
    if seen and any(
        seen[-1][-k:] == words[:k] for k in range(min(len(seen[-1]), len(words), 8), 2, -1)
    ):
        return True
    return len(words) >= 4 and any(old[:4] == words[:4] for old in seen)


def english_flags(folder: Path) -> list[int]:
    """Numbers of the English lines that need a look, as the editor shows them.

    A line counts when it cannot be right on its own (empty, still Arabic, stuck repeating,
    saying again what the line before said) or when the translation step flagged the Arabic
    line it belongs to, as long as you have not edited it since."""

    def read(name: str) -> list[srt.Cue]:
        path = folder / name
        return srt.parse(path.read_text(encoding="utf-8")) if path.is_file() else []

    arabic = read("ar.reviewed.srt") or read("ar.auto.srt")
    auto, reviewed = read("en.auto.srt"), read("en.reviewed.srt")
    shown = reviewed or auto
    untouched = {(round(c.start, 2), round(c.end, 2), c.text) for c in auto} if reviewed else None
    spans = [(arabic[n - 1].start, arabic[n - 1].end) for n in flagged_of(folder)
             if 0 < n <= len(arabic)]  # fmt: skip
    out, recent = [], []
    for n, c in enumerate(shown, 1):
        mid = (c.start + c.end) / 2
        bad = looks_bad(c.text, c.text) or _repeats(recent, c.text)
        if not bad and any(a <= mid <= b for a, b in spans):
            bad = untouched is None or (round(c.start, 2), round(c.end, 2), c.text) in untouched
        if bad:
            out.append(n)
        recent.append(c.text)
    return out


def flagged_of(folder: Path) -> list[int]:
    try:
        return json.loads((folder / "en.flags.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
