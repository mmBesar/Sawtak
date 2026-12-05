# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where model bytes come from.

`Backend` is a tiny interface so tests can use a fake one (no internet needed).
The real one talks to Hugging Face. It refuses to run while the network lock is on.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from . import netguard
from .errors import OfflineError, SawtakError


@dataclass(frozen=True)
class RemoteFile:
    path: str
    size: int  # bytes (0 if the server did not say)


@dataclass(frozen=True)
class RepoInfo:
    sha: str  # the exact commit we will download
    license: str | None  # what the model page says (None = it says nothing)
    files: list[RemoteFile]


class Backend(Protocol):
    def info(self, repo: str, revision: str) -> RepoInfo: ...

    def download(self, repo: str, sha: str, paths: list[str], dest: Path) -> None: ...


class HFBackend:
    """Hugging Face Hub. Downloads resume automatically if the line drops."""

    def _hub(self):
        if netguard.is_locked():
            raise OfflineError(
                "the network lock is on. Models are downloaded only by "
                "'sawtak models fetch' with SAWTAK_OFFLINE=0 and HF_HUB_OFFLINE=0."
            )
        try:
            import huggingface_hub
        except ImportError as exc:
            raise SawtakError(
                "the Hugging Face client is not installed: pip install 'sawtak[hf]'"
            ) from exc
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        return huggingface_hub

    def info(self, repo: str, revision: str) -> RepoInfo:
        hub = self._hub()
        try:
            model = hub.HfApi().model_info(repo, revision=revision, files_metadata=True)
        except Exception as exc:  # network, auth, missing repo...
            raise SawtakError(f"cannot read {repo}@{revision} from Hugging Face: {exc}") from exc
        card = getattr(model, "card_data", None)
        licence = getattr(card, "license", None) if card else None
        if isinstance(licence, list):
            licence = licence[0] if len(licence) == 1 else "multiple"
        if not licence:  # fall back to the "license:xyz" tag
            licence = next(
                (t.split(":", 1)[1] for t in (model.tags or []) if t.startswith("license:")),
                None,
            )
        files = [RemoteFile(s.rfilename, int(s.size or 0)) for s in (model.siblings or [])]
        return RepoInfo(sha=model.sha, license=licence, files=files)

    def download(self, repo: str, sha: str, paths: list[str], dest: Path) -> None:
        hub = self._hub()
        for rel in paths:
            try:
                hub.hf_hub_download(repo_id=repo, filename=rel, revision=sha, local_dir=str(dest))
            except Exception as exc:
                raise SawtakError(
                    f"download of {repo}/{rel} stopped: {exc}\n"
                    "Run the same command again: it resumes where it stopped."
                ) from exc
