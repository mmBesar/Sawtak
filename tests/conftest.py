# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared test helpers. No test here uses the internet."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from sawtak.backends import RemoteFile, RepoInfo
from sawtak.manifest import Lock, ModelSpec
from sawtak.store import Store

SHA = "a" * 40


class FakeBackend:
    """Pretends to be Hugging Face and counts how often it was used."""

    def __init__(self, repos: dict):
        self.repos = repos
        self.info_calls = 0
        self.download_calls = 0

    def info(self, repo: str, revision: str) -> RepoInfo:
        self.info_calls += 1
        r = self.repos[repo]
        files = [RemoteFile(p, len(b)) for p, b in r["files"].items()]
        return RepoInfo(sha=r["sha"], license=r["license"], files=files)

    def download(self, repo: str, sha: str, paths: list[str], dest: Path) -> None:
        self.download_calls += 1
        for p in paths:
            out = dest / p
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(self.repos[repo]["files"][p])


def make_repo(licence: str | None = "apache-2.0", sha: str = SHA) -> dict:
    return {
        "sha": sha,
        "license": licence,
        "files": {
            "README.md": b"# model card",
            "LICENSE": b"licence text",
            "model.safetensors": b"w" * 2048,
            "pytorch_model.bin": b"d" * 4096,  # duplicate format we must NOT download
        },
    }


def make_spec(**kw) -> ModelSpec:
    base = dict(
        id="asr-test",
        repo="acme/asr-test",
        purpose="test model",
        license="Apache-2.0",
        license_source="https://example.invalid",
        stage=1,
        verified="2026-12-05",
        exclude=("*.bin",),
    )
    base.update(kw)
    return ModelSpec(**base)


@pytest.fixture(autouse=True)
def clean_env():
    """cli.main() turns the network lock on; undo that after every test."""
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "store")


@pytest.fixture
def lock(tmp_path) -> Lock:
    return Lock(tmp_path / "models.lock.json")


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend({"acme/asr-test": make_repo()})
