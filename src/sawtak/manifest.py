# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading models.toml (what we MAY download) and models.lock.json (what we pinned)."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import SawtakError

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


@dataclass(frozen=True)
class ModelSpec:
    """One model we are allowed to download."""

    id: str  # our short name, e.g. "asr-qwencleo"
    repo: str  # Hugging Face repo, e.g. "owner/name"
    purpose: str  # what it is for, in plain words
    license: str  # SPDX name we expect (checked against the model page)
    license_source: str  # the page where a human read the licence
    stage: int  # first pipeline stage that needs it
    revision: str = "main"  # branch or commit; the lock pins it to a commit
    optional: bool = False  # only fetched when asked (bake-off candidates)
    verified: str = ""  # date a human read the licence; "" = not yet
    include: tuple[str, ...] = ("*",)  # files to download (glob patterns)
    exclude: tuple[str, ...] = ()  # files to skip (duplicates, old formats)
    notes: str = ""


def load_specs(path: Path) -> list[ModelSpec]:
    """Read and validate models.toml."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SawtakError(f"cannot read manifest {path}: {exc}") from exc

    specs: list[ModelSpec] = []
    seen: set[str] = set()
    for entry in data.get("model", []):
        for key in ("id", "repo", "purpose", "license", "license_source", "stage"):
            if key not in entry:
                raise SawtakError(f"manifest entry {entry.get('id', '?')}: missing '{key}'")
        mid = entry["id"]
        if not _ID_RE.match(mid):
            raise SawtakError(f"bad model id '{mid}' (use lowercase letters, digits, . _ -)")
        if mid in seen:
            raise SawtakError(f"duplicate model id '{mid}'")
        if "/" not in entry["repo"]:
            raise SawtakError(f"{mid}: repo must look like 'owner/name'")
        seen.add(mid)
        specs.append(
            ModelSpec(
                id=mid,
                repo=entry["repo"],
                purpose=entry["purpose"],
                license=entry["license"],
                license_source=entry["license_source"],
                stage=int(entry["stage"]),
                revision=entry.get("revision", "main"),
                optional=bool(entry.get("optional", False)),
                verified=entry.get("verified", ""),
                include=tuple(entry.get("include", ["*"])),
                exclude=tuple(entry.get("exclude", [])),
                notes=entry.get("notes", ""),
            )
        )
    return specs


def select(
    specs: list[ModelSpec],
    ids: list[str] | None = None,
    stage: int | None = None,
    with_optional: bool = False,
) -> list[ModelSpec]:
    """Pick which models a command works on.

    - ids given: exactly those (optional or not).
    - otherwise: everything up to `stage`, skipping optional ones unless asked.
    """
    if ids:
        by_id = {s.id: s for s in specs}
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise SawtakError(f"unknown model id(s): {', '.join(unknown)}")
        return [by_id[i] for i in ids]
    chosen = [s for s in specs if stage is None or s.stage <= stage]
    return [s for s in chosen if with_optional or not s.optional]


class Lock:
    """models.lock.json: the exact commit and file hashes of every model we fetched.

    Commit this file. On another machine it makes sure you get the SAME bytes,
    and lets Sawtak recognise a model that is already on a shared disk.
    """

    def __init__(self, path: Path, models: dict[str, dict] | None = None):
        self.path = path
        self.models: dict[str, dict] = models or {}

    @classmethod
    def load(cls, path: Path) -> Lock:
        if not path.is_file():
            return cls(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SawtakError(f"cannot read lock file {path}: {exc}") from exc
        return cls(path, data.get("models", {}))

    def revision(self, model_id: str) -> str | None:
        entry = self.models.get(model_id)
        return entry["revision"] if entry else None

    def files(self, model_id: str) -> dict[str, dict]:
        return self.models.get(model_id, {}).get("files", {})

    def set(self, model_id: str, repo: str, revision: str, licence: str, files: dict) -> None:
        """Record (or extend) the pin for one model."""
        old = self.models.get(model_id, {})
        merged = dict(old.get("files", {})) if old.get("revision") == revision else {}
        merged.update(files)
        self.models[model_id] = {
            "repo": repo,
            "revision": revision,
            "license": licence,
            "files": dict(sorted(merged.items())),
        }

    def save(self) -> None:
        payload = {"schema": 1, "models": dict(sorted(self.models.items()))}
        self.path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
