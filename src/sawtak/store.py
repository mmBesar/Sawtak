# SPDX-License-Identifier: AGPL-3.0-or-later
"""The model store: one folder that holds every model, downloaded once, used everywhere.

Layout (plain folders, no database, no symlinks):

    <root>/<model-id>/<revision-12>/        the model files + sawtak-model.json
    <root>/.partial/<model-id>@<rev12>/     a download in progress (kept so it can resume)
    <root>/downloads.log                    one line per download (data-plan bookkeeping)

Put <root> on a big disk, an NVMe, or a NAS share and point every machine and
container at it with the SAWTAK_MODELS environment variable.
A model only appears under <model-id>/ after it was fully downloaded and
verified, so a half-finished download can never be mistaken for a good model.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .errors import ModelNotInstalled

RECORD_NAME = "sawtak-model.json"  # what we know about an installed model
PARTIAL = ".partial"
DOWNLOAD_LOG = "downloads.log"


def default_root() -> Path:
    """Where the store lives unless told otherwise."""
    env = os.environ.get("SAWTAK_MODELS")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "sawtak" / "models"


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path, chunk: int = 8 * 1024 * 1024) -> str:
    """Hash a (possibly huge) file without loading it into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class Installed:
    """A model that is fully on disk."""

    id: str
    repo: str
    revision: str  # full commit hash
    license: str
    fetched_at: str
    files: dict[str, dict] = field(default_factory=dict)  # path -> {size, sha256}
    path: Path = Path()

    def size_bytes(self) -> int:
        return sum(meta["size"] for meta in self.files.values())

    def to_dict(self) -> dict:
        return {
            "schema": 1,
            "id": self.id,
            "repo": self.repo,
            "revision": self.revision,
            "license": self.license,
            "fetched_at": self.fetched_at,
            "files": self.files,
        }


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)

    # ---- where things live -------------------------------------------------

    def model_dir(self, model_id: str, revision: str) -> Path:
        return self.root / model_id / revision[:12]

    def partial_dir(self, model_id: str, revision: str) -> Path:
        return self.root / PARTIAL / f"{model_id}@{revision[:12]}"

    # ---- reading -----------------------------------------------------------

    def _load(self, directory: Path) -> Installed | None:
        try:
            data = json.loads((directory / RECORD_NAME).read_text(encoding="utf-8"))
            return Installed(
                id=data["id"],
                repo=data["repo"],
                revision=data["revision"],
                license=data["license"],
                fetched_at=data["fetched_at"],
                files=data["files"],
                path=directory,
            )
        except (OSError, ValueError, KeyError):
            return None

    def installed(self, model_id: str | None = None) -> list[Installed]:
        """Every fully installed model (or every revision of one model)."""
        if not self.root.is_dir():
            return []
        found: list[Installed] = []
        ids = (
            [model_id]
            if model_id
            else sorted(
                p.name for p in self.root.iterdir() if p.is_dir() and not p.name.startswith(".")
            )
        )
        for mid in ids:
            base = self.root / mid
            if not base.is_dir():
                continue
            for rev_dir in sorted(base.iterdir()):
                rec = self._load(rev_dir) if rev_dir.is_dir() else None
                if rec:
                    found.append(rec)
        return found

    def find(self, model_id: str, revision: str | None = None) -> Installed | None:
        """A specific revision, or the newest one when none is given."""
        if revision:
            return self._load(self.model_dir(model_id, revision))
        recs = self.installed(model_id)
        return max(recs, key=lambda r: r.fetched_at) if recs else None

    def resolve(self, model_id: str, revision: str | None = None) -> Path:
        """Folder of an installed model. NEVER touches the network."""
        rec = self.find(model_id, revision)
        if rec is None:
            raise ModelNotInstalled(
                f"model '{model_id}' is not in the store ({self.root}). "
                f"Download it once with: sawtak models fetch {model_id}"
            )
        return rec.path

    # ---- writing -----------------------------------------------------------

    def commit(self, record: dict, partial: Path) -> Installed:
        """Move a finished, verified download into its final place (atomic rename)."""
        (partial / RECORD_NAME).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        final = self.model_dir(record["id"], record["revision"])
        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists():  # someone else finished it first; keep theirs
            shutil.rmtree(partial, ignore_errors=True)
        else:
            os.replace(partial, final)
        rec = self._load(final)
        assert rec is not None
        return rec

    def verify(self, rec: Installed, quick: bool = False) -> list[str]:
        """Check files against the record. quick = existence and size only."""
        problems: list[str] = []
        for rel, meta in rec.files.items():
            path = rec.path / rel
            if not path.is_file():
                problems.append(f"{rel}: missing")
            elif path.stat().st_size != meta["size"]:
                problems.append(f"{rel}: size changed")
            elif not quick and sha256_file(path) != meta["sha256"]:
                problems.append(f"{rel}: content changed (hash mismatch)")
        return problems

    # ---- disk and data-plan bookkeeping --------------------------------------

    def free_bytes(self) -> int:
        probe = self.root
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        return shutil.disk_usage(probe).free

    def log_download(self, model_id: str, nbytes: int) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / DOWNLOAD_LOG).open("a", encoding="utf-8") as fh:
            fh.write(f"{now_iso()}\t{model_id}\t{nbytes}\n")

    def downloaded_total(self) -> int:
        """Approximate bytes ever downloaded into this store."""
        try:
            lines = (self.root / DOWNLOAD_LOG).read_text(encoding="utf-8").splitlines()
        except OSError:
            return 0
        return sum(int(line.split("\t")[2]) for line in lines if line.count("\t") == 2)
