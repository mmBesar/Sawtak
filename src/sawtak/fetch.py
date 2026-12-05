# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan, download and copy models. The only module where bytes cross the network.

The order of safety is: licence gate -> already on disk? -> ask the model page ->
show the plan and the size -> (you say yes) -> download -> verify -> pin in the lock.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatch

from . import licences
from .backends import Backend, RemoteFile
from .errors import SawtakError
from .manifest import Lock, ModelSpec
from .store import Installed, Store, now_iso, sha256_file

GIB = 1024**3
SAFETY_MARGIN = 1 * GIB  # keep this much disk free after a download

# Tiny top-level files we always keep next to the weights: they are our
# proof of which licence applied on the day we downloaded.
ALWAYS = ("README.md", "LICENSE*", "LICENCE*", "NOTICE*", "COPYING*")


@dataclass
class PlanItem:
    spec: ModelSpec
    status: str  # "installed" | "download" | "blocked"
    reason: str = ""
    revision: str = ""
    files: list[RemoteFile] = field(default_factory=list)
    need_bytes: int = 0  # still to download
    total_bytes: int = 0  # whole model
    needs_attribution: bool = False


def select_files(remote: list[RemoteFile], spec: ModelSpec) -> list[RemoteFile]:
    """Apply the include/exclude patterns, always keeping the licence files."""
    chosen: list[RemoteFile] = []
    for f in remote:
        if "/" not in f.path and any(fnmatch(f.path, p) for p in ALWAYS):
            chosen.append(f)
        elif any(fnmatch(f.path, p) for p in spec.include) and not any(
            fnmatch(f.path, p) for p in spec.exclude
        ):
            chosen.append(f)
    return chosen


def _partial_bytes(store: Store, spec: ModelSpec, sha: str, files: list[RemoteFile]) -> int:
    """Bytes of this model already sitting in an interrupted download."""
    base = store.partial_dir(spec.id, sha)
    done = 0
    for f in files:
        path = base / f.path
        if path.is_file() and f.size and path.stat().st_size == f.size:
            done += f.size
    return done


def _adoptable(spec: ModelSpec, store: Store) -> Installed | None:
    """A copy already in the store (e.g. from a shared disk) that matches the manifest."""
    rec = store.find(spec.id)
    if rec and (spec.revision == "main" or rec.revision.startswith(spec.revision)):
        return rec
    return None


def _plan_one(spec: ModelSpec, store: Store, backend: Backend, lock: Lock) -> PlanItem:
    verdict = licences.check(spec.license)
    if not verdict.ok:
        return PlanItem(spec, "blocked", reason=f"licence {verdict.spdx}: {verdict.reason}")

    # Already on disk? Then we do not even ask the network.
    pinned = lock.revision(spec.id)
    have = store.find(spec.id, pinned) if pinned else _adoptable(spec, store)
    if have is not None:
        if not pinned:  # remember what we found, so the lock matches the disk
            lock.set(have.id, have.repo, have.revision, have.license, have.files)
        return PlanItem(
            spec,
            "installed",
            reason="already on disk, no network used",
            revision=have.revision,
            total_bytes=have.size_bytes(),
            needs_attribution=verdict.needs_attribution,
        )

    info = backend.info(spec.repo, pinned or spec.revision)

    # Compare the licence on the model page with what the manifest says.
    if info.license is None:
        if not spec.verified:
            return PlanItem(
                spec,
                "blocked",
                reason="model page shows no licence and the manifest entry was not read by hand",
            )
        note = f"licence from manifest (read by hand {spec.verified}); model page lists none"
    elif not licences.same(info.license, spec.license):
        return PlanItem(
            spec,
            "blocked",
            reason=f"model page says '{info.license}' but the manifest says "
            f"'{spec.license}'. Read the licence by hand, then fix the manifest.",
        )
    elif spec.verified:
        note = f"licence matches the model page (also read by hand {spec.verified})"
    else:
        note = "licence matches the model page (not yet read by hand)"

    files = select_files(info.files, spec)
    if not files:
        return PlanItem(spec, "blocked", reason="no files matched the include patterns")
    total = sum(f.size for f in files)
    need = max(total - _partial_bytes(store, spec, info.sha, files), 0)
    return PlanItem(
        spec,
        "download",
        reason=note,
        revision=info.sha,
        files=files,
        need_bytes=need,
        total_bytes=total,
        needs_attribution=verdict.needs_attribution,
    )


def build_plan(
    specs: list[ModelSpec], store: Store, backend: Backend, lock: Lock
) -> list[PlanItem]:
    """Work out what would happen, without downloading anything."""
    return [_plan_one(s, store, backend, lock) for s in specs]


def _download_one(
    item: PlanItem, store: Store, backend: Backend, lock: Lock, log: Callable[[str], None]
) -> None:
    spec = item.spec
    partial = store.partial_dir(spec.id, item.revision)
    partial.mkdir(parents=True, exist_ok=True)
    log(f"{spec.id}: downloading {len(item.files)} files from {spec.repo} ...")
    backend.download(spec.repo, item.revision, [f.path for f in item.files], partial)

    # Verify every file: present, right size, and (if the lock knows it) right hash.
    files: dict[str, dict] = {}
    pinned = lock.files(spec.id) if lock.revision(spec.id) == item.revision else {}
    for f in item.files:
        path = partial / f.path
        if not path.is_file():
            raise SawtakError(f"{spec.id}: {f.path} is missing after download")
        size = path.stat().st_size
        if f.size and size != f.size:
            path.unlink()
            raise SawtakError(
                f"{spec.id}: {f.path} has the wrong size; run again to re-download it"
            )
        digest = sha256_file(path)
        if f.path in pinned and pinned[f.path]["sha256"] != digest:
            path.unlink()
            raise SawtakError(
                f"{spec.id}: {f.path} does not match the hash in the lock file. "
                "Refusing to install it."
            )
        files[f.path] = {"size": size, "sha256": digest}

    shutil.rmtree(partial / ".cache", ignore_errors=True)  # resume bookkeeping, not model data
    record = {
        "schema": 1,
        "id": spec.id,
        "repo": spec.repo,
        "revision": item.revision,
        "license": licences.normalize(spec.license),
        "fetched_at": now_iso(),
        "files": files,
    }
    store.commit(record, partial)
    lock.set(spec.id, spec.repo, item.revision, record["license"], files)
    lock.save()  # save after EACH model, so an interrupted run keeps its progress
    store.log_download(spec.id, item.need_bytes)
    log(f"{spec.id}: done, verified and pinned.")


def run_fetch(
    items: list[PlanItem],
    store: Store,
    backend: Backend,
    lock: Lock,
    log: Callable[[str], None] = print,
) -> int:
    """Download everything marked 'download'. Returns how many models were fetched."""
    todo = [i for i in items if i.status == "download"]
    need = sum(i.need_bytes for i in todo)
    if need and need + SAFETY_MARGIN > store.free_bytes():
        raise SawtakError(
            f"not enough disk space in {store.root}: need about {need / GIB:.1f} GiB "
            f"plus {SAFETY_MARGIN / GIB:.0f} GiB spare, "
            f"have {store.free_bytes() / GIB:.1f} GiB free."
        )
    for item in todo:
        _download_one(item, store, backend, lock, log)
    return len(todo)


def sync(
    src: Store,
    dst: Store,
    ids: list[str] | None = None,
    quick: bool = False,
    log: Callable[[str], None] = print,
) -> int:
    """Copy models from one store to another (USB disk, NAS, another machine).

    No internet involved. Every file is verified first, and the licence gate
    is applied again on the way in.
    """
    wanted = set(ids or [])
    found = {r.id for r in src.installed()}
    missing = wanted - found
    if missing:
        raise SawtakError(f"not in the source store: {', '.join(sorted(missing))}")

    copied = 0
    for rec in src.installed():
        if wanted and rec.id not in wanted:
            continue
        verdict = licences.check(rec.license)
        if not verdict.ok:
            log(f"{rec.id}: skipped, licence {rec.license} is not allowed ({verdict.reason})")
            continue
        if dst.find(rec.id, rec.revision):
            log(f"{rec.id}: already in the destination")
            continue
        problems = src.verify(rec, quick=quick)
        if problems:
            raise SawtakError(f"{rec.id}: the source copy is damaged ({problems[0]}); not copying")
        if rec.size_bytes() + SAFETY_MARGIN > dst.free_bytes():
            raise SawtakError(f"{rec.id}: not enough free space in {dst.root}")
        partial = dst.partial_dir(rec.id, rec.revision)
        shutil.rmtree(partial, ignore_errors=True)
        partial.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(rec.path, partial)
        dst.commit(rec.to_dict(), partial)
        log(f"{rec.id}: copied ({rec.size_bytes() / GIB:.2f} GiB)")
        copied += 1
    return copied
