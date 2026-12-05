# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bandwidth and safety promises of the model manager."""

import json

import pytest

from conftest import SHA, FakeBackend, make_repo, make_spec
from sawtak import fetch
from sawtak.errors import ModelNotInstalled, SawtakError
from sawtak.store import Store


def plan(store, backend, lock, **spec_kw):
    return fetch.build_plan([make_spec(**spec_kw)], store, backend, lock)


def test_licence_mismatch_with_model_page_is_blocked(store, lock):
    backend = FakeBackend({"acme/asr-test": make_repo(licence="cc-by-nc-4.0")})
    [item] = plan(store, backend, lock)
    assert item.status == "blocked"
    assert "cc-by-nc-4.0" in item.reason


def test_declared_non_commercial_licence_never_reaches_the_network(store, lock, backend):
    [item] = plan(store, backend, lock, license="CC-BY-NC-4.0")
    assert item.status == "blocked"
    assert backend.info_calls == 0


def test_page_without_licence_needs_hand_verification(store, lock):
    backend = FakeBackend({"acme/asr-test": make_repo(licence=None)})
    assert plan(store, backend, lock, verified="")[0].status == "blocked"
    assert plan(store, backend, lock, verified="2026-12-05")[0].status == "download"


def test_plan_skips_duplicate_formats_and_keeps_licence_files(store, lock, backend):
    [item] = plan(store, backend, lock)
    names = {f.path for f in item.files}
    assert names == {"README.md", "LICENSE", "model.safetensors"}
    assert item.need_bytes == len(b"# model card") + len(b"licence text") + 2048


def test_fetch_installs_verifies_and_pins(store, lock, backend):
    items = plan(store, backend, lock)
    assert fetch.run_fetch(items, store, backend, lock, log=lambda _: None) == 1
    rec = store.find("asr-test")
    assert rec.revision == SHA
    assert not (rec.path / "pytorch_model.bin").exists()
    assert (rec.path / "LICENSE").read_bytes() == b"licence text"
    assert store.verify(rec) == []
    assert lock.revision("asr-test") == SHA
    assert store.downloaded_total() > 0


def test_second_run_uses_zero_network(store, lock, backend):
    fetch.run_fetch(plan(store, backend, lock), store, backend, lock, log=lambda _: None)
    infos, downloads = backend.info_calls, backend.download_calls

    [item] = plan(store, backend, lock)
    assert item.status == "installed"
    assert fetch.run_fetch([item], store, backend, lock, log=lambda _: None) == 0
    assert (backend.info_calls, backend.download_calls) == (infos, downloads)


def test_model_found_on_a_shared_disk_is_adopted_without_network(store, lock, backend, tmp_path):
    fetch.run_fetch(plan(store, backend, lock), store, backend, lock, log=lambda _: None)
    infos = backend.info_calls

    # A second machine: same store (e.g. a NAS), but a fresh, empty lock file.
    from sawtak.manifest import Lock

    fresh = Lock(tmp_path / "other.lock.json")
    [item] = plan(store, backend, fresh)
    assert item.status == "installed"
    assert fresh.revision("asr-test") == SHA
    assert backend.info_calls == infos


def test_resume_counts_files_already_downloaded(store, lock, backend):
    partial = store.partial_dir("asr-test", SHA)
    partial.mkdir(parents=True)
    (partial / "model.safetensors").write_bytes(b"w" * 2048)
    [item] = plan(store, backend, lock)
    assert item.need_bytes == len(b"# model card") + len(b"licence text")


def test_hash_that_differs_from_the_lock_is_refused(store, lock, backend, tmp_path):
    fetch.run_fetch(plan(store, backend, lock), store, backend, lock, log=lambda _: None)

    # Someone changes the file upstream (same commit id, different bytes).
    backend.repos["acme/asr-test"]["files"]["model.safetensors"] = b"X" * 2048
    other = Store(tmp_path / "second-store")
    [item] = plan(other, backend, lock)
    with pytest.raises(SawtakError, match="hash in the lock"):
        fetch.run_fetch([item], other, backend, lock, log=lambda _: None)
    assert other.find("asr-test") is None  # nothing bad was installed


def test_not_enough_disk_space_is_refused(store, lock, backend, monkeypatch):
    monkeypatch.setattr(Store, "free_bytes", lambda self: 0)
    with pytest.raises(SawtakError, match="not enough disk space"):
        fetch.run_fetch(plan(store, backend, lock), store, backend, lock, log=lambda _: None)


def test_verify_detects_damage(store, lock, backend):
    fetch.run_fetch(plan(store, backend, lock), store, backend, lock, log=lambda _: None)
    rec = store.find("asr-test")
    (rec.path / "model.safetensors").write_bytes(b"Z" * 2048)  # same size, new content
    assert store.verify(rec, quick=True) == []  # quick check cannot see it
    assert "hash mismatch" in store.verify(rec)[0]
    (rec.path / "model.safetensors").write_bytes(b"short")
    assert "size changed" in store.verify(rec, quick=True)[0]


def test_resolve_never_downloads(store):
    with pytest.raises(ModelNotInstalled, match="sawtak models fetch"):
        store.resolve("asr-test")


def test_copy_between_stores_verifies_and_regates(store, lock, backend, tmp_path):
    fetch.run_fetch(plan(store, backend, lock), store, backend, lock, log=lambda _: None)
    usb = Store(tmp_path / "usb")
    assert fetch.sync(store, usb, log=lambda _: None) == 1
    assert usb.find("asr-test", SHA) is not None
    assert fetch.sync(store, usb, log=lambda _: None) == 0  # already there

    # A damaged source is never copied.
    other = Store(tmp_path / "other")
    (store.find("asr-test").path / "model.safetensors").write_bytes(b"bad")
    with pytest.raises(SawtakError, match="damaged"):
        fetch.sync(store, other, log=lambda _: None)


def test_copy_skips_records_with_a_disallowed_licence(store, lock, backend, tmp_path):
    fetch.run_fetch(plan(store, backend, lock), store, backend, lock, log=lambda _: None)
    rec = store.find("asr-test")
    # Rewrite the record in place to simulate a tampered/non-commercial model.
    record = rec.to_dict() | {"license": "CC-BY-NC-4.0"}
    (rec.path / "sawtak-model.json").write_text(json.dumps(record))
    other = Store(tmp_path / "other")
    assert fetch.sync(store, other, log=lambda _: None) == 0
    assert other.find("asr-test") is None
