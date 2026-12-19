# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `sawtak` command line.

sawtak doctor                      what can this machine do?
sawtak models check                is every model in the manifest licence-safe? (offline)
sawtak models list                 what is on disk
sawtak models plan [--files]       what WOULD be downloaded, and how big (no download)
sawtak models fetch                download, after showing the size and asking you
sawtak models verify               check files on disk against their hashes (offline)
sawtak models path ID              folder of an installed model (offline)
sawtak models status               disk use and data-plan bookkeeping (offline)
sawtak models export DIR / import DIR   copy models to/from a USB disk or NAS (offline)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
from pathlib import Path

from . import (
    __version__,
    asrbench,
    doctor,
    licences,
    manifest,
    modelscan,
    netguard,
    portable,
    runlog,
    server,
    transcribe,
    vocab,
)
from . import config as config_mod
from . import settings as settings_mod
from .backends import Backend, HFBackend
from .errors import SawtakError
from .fetch import GIB, PlanItem, build_plan, run_fetch, sync
from .jobs import JobStore, default_home
from .store import Store, default_root


def make_backend() -> Backend:
    """The real download source. Tests replace this with a fake."""
    return HFBackend()


def _size(n: int) -> str:
    return f"{n / GIB:.2f} GiB" if n >= GIB // 10 else f"{n / 1024**2:.1f} MiB"


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join(
        "  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip() for r in rows
    )


def _store(args: argparse.Namespace) -> Store:
    return Store(Path(args.models_dir).expanduser() if args.models_dir else default_root())


def _load(args: argparse.Namespace):
    path = Path(args.manifest or os.environ.get("SAWTAK_MANIFEST") or "models.toml")
    if not path.is_file():
        raise SawtakError(
            f"manifest not found: {path} (run from the repo folder or use --manifest)"
        )
    return manifest.load_specs(path), manifest.Lock.load(path.with_suffix(".lock.json"))


def _chosen(args: argparse.Namespace, specs: list[manifest.ModelSpec]) -> list[manifest.ModelSpec]:
    chosen = manifest.select(specs, args.ids, args.stage, args.with_optional)
    if not chosen:
        raise SawtakError("no models selected (optional models need --with-optional or their id)")
    return chosen


# ---- commands --------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    report = doctor.collect(_store(args).root, Path.cwd())
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(doctor.render(report))
    return 1 if any(level == "error" for level, _ in doctor.advise(report)) else 0


def cmd_check(args: argparse.Namespace) -> int:
    specs, _ = _load(args)
    rows = [["ID", "LICENCE", "GATE", "READ BY HAND", "NOTE"]]
    bad = 0
    for s in specs:
        v = licences.check(s.license)
        bad += not v.ok
        note = v.reason if not v.ok else ("credit the author" if v.needs_attribution else "")
        rows.append([s.id, s.license, "pass" if v.ok else "BLOCKED", s.verified or "not yet", note])
    print(_table(rows))
    print(f"\n{len(specs) - bad} of {len(specs)} pass the licence gate.")
    return 1 if bad else 0


def cmd_list(args: argparse.Namespace) -> int:
    specs, lock = _load(args)
    store = _store(args)
    rows = [["ID", "STAGE", "ON DISK", "SIZE", "OPTIONAL", "PURPOSE"]]
    for s in specs:
        rec = store.find(s.id, lock.revision(s.id))
        rows.append(
            [
                s.id,
                str(s.stage),
                "yes" if rec else "no",
                _size(rec.size_bytes()) if rec else "-",
                "yes" if s.optional else "",
                s.purpose,
            ]
        )
    print(_table(rows))
    return 0


def _print_plan(items: list[PlanItem], show_files: bool) -> None:
    rows = [["ID", "STATUS", "TO DOWNLOAD", "MODEL SIZE", "NOTE"]]
    for i in items:
        rows.append(
            [
                i.spec.id,
                i.status.upper() if i.status == "blocked" else i.status,
                _size(i.need_bytes) if i.status == "download" else "-",
                _size(i.total_bytes) if i.total_bytes else "-",
                i.reason,
            ]
        )
    print(_table(rows))
    if show_files:
        for i in items:
            if i.files:
                print(f"\nFiles for {i.spec.id}  (commit {i.revision[:12]}):")
                for f in sorted(i.files, key=lambda x: -x.size):
                    print(f"  {_size(f.size):>10}  {f.path}")
    credit = [i.spec.id for i in items if i.needs_attribution]
    if credit:
        print(f"\nCredit the author in your video description for: {', '.join(credit)}")
    total = sum(i.need_bytes for i in items if i.status == "download")
    print(f"\nTotal to download: {_size(total)}")


def cmd_plan(args: argparse.Namespace) -> int:
    specs, lock = _load(args)
    items = build_plan(_chosen(args, specs), _store(args), make_backend(), lock)
    _print_plan(items, args.files)
    return 2 if any(i.status == "blocked" for i in items) else 0


def cmd_fetch(args: argparse.Namespace) -> int:
    specs, lock = _load(args)
    store, backend = _store(args), make_backend()
    items = build_plan(_chosen(args, specs), store, backend, lock)
    _print_plan(items, False)
    blocked = [i for i in items if i.status == "blocked"]
    if blocked:
        print("\nNothing was downloaded: fix the blocked entries first.", file=sys.stderr)
        return 2
    need = sum(i.need_bytes for i in items if i.status == "download")
    if need == 0:
        lock.save()  # records anything we adopted from a shared disk
        print("\nEverything is already on disk. No network was used.")
        return 0
    if args.max_gb is not None and need > args.max_gb * GIB:
        raise SawtakError(
            f"{_size(need)} is more than your --max-gb {args.max_gb} limit; nothing downloaded"
        )
    if not args.yes:
        if not sys.stdin.isatty():
            raise SawtakError("this would download data; add --yes to confirm")
        if input(f"\nDownload {_size(need)} now? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Cancelled. Nothing was downloaded.")
            return 0
    count = run_fetch(items, store, backend, lock)
    print(f"\nFetched {count} model(s) into {store.root}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    store = _store(args)
    recs = [r for r in store.installed() if not args.ids or r.id in args.ids]
    if not recs:
        raise SawtakError("no installed models to verify")
    failed = 0
    for rec in recs:
        problems = store.verify(rec, quick=args.quick)
        failed += bool(problems)
        print(f"{rec.id}@{rec.revision[:12]}: " + ("OK" if not problems else "; ".join(problems)))
    return 1 if failed else 0


def cmd_path(args: argparse.Namespace) -> int:
    _, lock = _load(args)
    store = _store(args)
    pinned = lock.revision(args.id)
    rev = pinned if pinned and store.find(args.id, pinned) else None
    print(store.resolve(args.id, rev))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    store = _store(args)
    recs = store.installed()
    print(f"Store      : {store.root}")
    print(f"Models     : {len(recs)} installed, {_size(sum(r.size_bytes() for r in recs))} on disk")
    print(f"Free space : {_size(store.free_bytes())}")
    print(f"Downloaded : about {_size(store.downloaded_total())} through this store, ever")
    state = "ON" if netguard.was_locked_at_start() else "off (only 'models fetch' may download)"
    print(f"Net lock   : {state} in your environment")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    n = sync(_store(args), Store(Path(args.path)), args.ids or None, args.quick)
    print(f"Copied {n} model(s) to {args.path}")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    n = sync(Store(Path(args.path)), _store(args), args.ids or None, args.quick)
    print(f"Copied {n} model(s) from {args.path}")
    return 0


def cmd_asr_bench(args: argparse.Namespace) -> int:
    clip = asrbench.parse_clip(args.clip) if args.clip else None
    if args.rescore:
        if not args.ref:
            raise SawtakError("--rescore needs --ref (the answer key to score against)")
        report = asrbench.rescore(Path(args.rescore), Path(args.ref), clip)
        print(f"\nReport written to {report}")
        return 0
    if not args.audio:
        raise SawtakError("give at least one audio or video file (or --rescore FOLDER)")
    vocab_text = ""
    if args.vocab_prompt:
        vocab_text = vocab.prompt(default_home())
        if not vocab_text:
            raise SawtakError("--vocab-prompt: your vocabulary list is empty")
    report = asrbench.run(
        [Path(a) for a in args.audio],
        Path(args.out),
        # the folder of the sawtak.toml in use (the portable folder) holds engines/ and models/
        search=[Path(s) for s in args.search]
        + ([Path(args.config).expanduser().resolve().parent] if args.config else []),
        whisper_bin=Path(args.whisper_bin) if args.whisper_bin else None,
        whisper_model=[Path(m) for m in args.whisper_model] or None,
        audiocpp_bin=Path(args.audiocpp_bin) if args.audiocpp_bin else None,
        qwencleo_dir=Path(args.qwencleo_dir) if args.qwencleo_dir else None,
        threads=[int(t) for t in args.threads.split(",")],
        backends=args.audiocpp_backends.split(","),
        glossary=args.glossary,
        extra_whisper=args.extra_whisper,
        extra_audiocpp=args.extra_audiocpp,
        timeout=args.timeout,
        ref_dir=Path(args.ref_dir) if args.ref_dir else None,
        only=args.only,
        vocab_text=vocab_text,
        ref_file=Path(args.ref) if args.ref else None,
        clip=clip,
        beams=[int(b) for b in args.beams.split(",")] if args.beams else None,
    )
    print(f"\nReport written to {report}")
    return 0


def _engines_getter(args: argparse.Namespace):
    """Find whisper once it is first needed, then remember it (searching the disk is slow)."""
    search = [Path(s) for s in args.search]
    search += [Path(s) for s in os.environ.get("SAWTAK_SEARCH", "").split(os.pathsep) if s]
    cache: list[transcribe.Engines] = []

    def get() -> transcribe.Engines:
        if not cache:
            cache.append(
                transcribe.Engines.find(
                    search,
                    whisper_bin=Path(args.whisper_bin or os.environ.get("SAWTAK_WHISPER_CLI", ""))
                    if (args.whisper_bin or os.environ.get("SAWTAK_WHISPER_CLI"))
                    else None,
                    whisper_model=Path(args.whisper_model) if args.whisper_model else None,
                    vad_model=Path(args.vad_model) if args.vad_model else None,
                    threads=args.threads or 8,
                    extra=args.extra_whisper.split(),
                )
            )
        return cache[0]

    return get


def cmd_transcribe(args: argparse.Namespace) -> int:
    """Stage 1 from the command line: one file in, <file>.ar.srt out."""
    src = Path(args.media)
    if not src.is_file():
        raise SawtakError(f"file not found: {src}")
    engines = _engines_getter(args)()
    home = Path(args.home) if args.home else default_home()
    store = JobStore(home)
    job_id = transcribe.add_media(store, src)
    print(f"Transcribing {src.name} (job {job_id}) ... this can take a while.")
    last = ""
    options = settings_mod.load(home)
    if args.threads:  # a number given on the command line wins for this run
        options.threads = args.threads
    thread = threading.Thread(target=transcribe.run_job, args=(store, job_id, engines, options))
    thread.start()
    while thread.is_alive():
        job = store.get(job_id)
        running = [s for s in job["steps"] if s["status"] == "running"]
        if running:
            s = running[0]
            pct = f" {s['pct']}%" if s["pct"] is not None else ""
            eta = f", about {job['eta_seconds']} s left" if job.get("eta_seconds") else ""
            line = f"  {s['label']}{pct} {s['note']}{eta}".rstrip()
            if line != last:
                print(line)
                last = line
        thread.join(2)
    job = store.get(job_id)
    if job["status"] != "done":
        raise SawtakError(job["error"] or "transcription failed")
    out = Path(args.out) if args.out else src.with_suffix(".ar.srt")
    shutil.copyfile(store.dir(job_id) / "ar.auto.srt", out)
    fixes = store.dir(job_id) / "changes.json"
    print(f"Done in {job.get('took', 0)} s: {out}")
    print(f"Automatic term fixes are listed in {fixes}")
    return 0


def cmd_translate(args: argparse.Namespace) -> int:
    from . import translate

    src = Path(args.file)
    if not src.is_file():
        raise SawtakError(f"file not found: {src}")
    home = Path(args.home) if args.home else default_home()
    store = JobStore(home)
    state = store.create(src.name)
    jid = state["id"]
    (store.dir(jid) / "ar.reviewed.srt").write_text(
        src.read_text(encoding="utf-8-sig"), encoding="utf-8"
    )
    store.update(jid, status="done", source="srt")
    options = settings_mod.load(home)
    if args.llm_url:
        options.llm_url = args.llm_url
    if args.llm_model:
        options.llm_model = args.llm_model
    roots = [Path(d) for d in options.model_dirs] + [Path(s) for s in args.search]
    roots += [Path(s) for s in os.environ.get("SAWTAK_SEARCH", "").split(os.pathsep) if s]
    print(f"Translating {src.name} (job {jid}) ...")
    thread = threading.Thread(
        target=translate.run_translate, args=(store, jid, options, roots, None, args.description)
    )
    thread.start()
    last = ""
    while thread.is_alive():
        en = store.get(jid)["en"]
        line = f"  {en.get('note', '')} {en.get('pct') or 0}% {en.get('model', '')}".strip()
        if line != last:
            print(line)
            last = line
        thread.join(2)
    en = store.get(jid)["en"]
    if en["status"] != "done":
        raise SawtakError(en.get("error") or "translation failed")
    out = Path(args.out) if args.out else src.with_name(src.stem.removesuffix(".ar") + ".en.srt")
    out.write_text((store.dir(jid) / "en.auto.srt").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Done: {out}  ({en.get('flagged', 0)} line(s) need a look)")
    return 0


def cmd_runs(args: argparse.Namespace) -> int:
    """The run history: what each finished stage took and what changed since the run before."""
    home = Path(args.home) if args.home else default_home()
    print(runlog.report(runlog.load(home), args.stage, args.last))
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    """Run every stage on a short clip and print how long each took, next to the earlier runs.

    Use any short audio or video (one or two minutes is enough). Change one thing between two
    runs (a setting, a model) and the report shows what it did to the time and the output. The
    test job is removed afterwards unless you pass --keep."""
    from . import dub, translate

    src = Path(args.media)
    if not src.is_file():
        raise SawtakError(f"file not found: {src}")
    engines = _engines_getter(args)()
    home = Path(args.home) if args.home else default_home()
    store = JobStore(home)
    options = settings_mod.load(home)
    if args.threads:
        options.threads = args.threads
    roots = [Path(d) for d in options.model_dirs] + [Path(s) for s in args.search]
    roots += [Path(s) for s in os.environ.get("SAWTAK_SEARCH", "").split(os.pathsep) if s]
    job_id = transcribe.add_media(store, src)
    store.update(job_id, bench=True)
    try:
        print("1/3 Arabic subtitles ...")
        transcribe.run_job(store, job_id, engines, options)
        if store.get(job_id)["status"] != "done":
            raise SawtakError(store.get(job_id)["error"] or "transcription failed")
        print("2/3 English subtitles ...")
        translate.run_translate(store, job_id, options, roots, None, args.description)
        if store.get(job_id)["en"]["status"] != "done":
            raise SawtakError(store.get(job_id)["en"].get("error") or "translation failed")
        if dub.status(home, options, roots)["ready"]:
            print("3/3 English dub ...")
            dub.run_dub(store, job_id, options, roots)
            if store.get(job_id)["dub"]["status"] != "done":
                raise SawtakError(store.get(job_id)["dub"].get("error") or "dubbing failed")
        else:
            print("3/3 English dub skipped (no voice sample or voice environment yet).")
    finally:
        if not args.keep:
            store.delete(job_id)
    print()
    print(runlog.report(runlog.load(home), last=args.last))
    return 0


def _need_config(args: argparse.Namespace) -> config_mod.Config:
    cfg = getattr(args, "_cfg", None)
    if cfg is None:
        raise SawtakError(
            "no sawtak.toml found. Create the portable folder first: sawtak setup FOLDER"
        )
    return cfg


def cmd_setup(args: argparse.Namespace) -> int:
    search = [Path(s) for s in args.search] + [
        Path(s) for s in os.environ.get("SAWTAK_SEARCH", "").split(os.pathsep) if s
    ]
    cfg = portable.setup(
        Path(args.root), search, [Path(m) for m in args.models] or None,
        Path(args.data) if args.data else None, args.whisper, args.llama,
        args.with_vulkan, Path(args.import_data) if args.import_data else None, args.force,
        [Path(m) for m in args.model],
    )  # fmt: skip
    print(f"\nDone. Start it with:  {cfg.root}/sawtak start     (stop: ./sawtak stop)")
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    portable.start(_need_config(args))
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    portable.stop(_need_config(args))
    return 0


def cmd_restart(args: argparse.Namespace) -> int:
    cfg = _need_config(args)
    portable.stop(cfg)
    portable.start(cfg)
    return 0


def cmd_app_status(args: argparse.Namespace) -> int:
    portable.status(_need_config(args))
    return 0


def cmd_service(args: argparse.Namespace) -> int:
    if args.action == "install":
        portable.service_install(_need_config(args), args.enable)
    else:
        portable.service_uninstall()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    home = Path(args.home) if args.home else default_home()
    cfg = getattr(args, "_cfg", None)
    host = args.host or (cfg.host if cfg else "0.0.0.0")
    port = args.port or (cfg.port if cfg else 8080)
    server.serve(home, _engines_getter(args), host, port)
    return 0


def cmd_models_scan(args: argparse.Namespace) -> int:
    """List the models found in your folders, with role, size and licence state."""
    home = Path(args.home) if args.home else default_home()
    folders = list(args.dir) + settings_mod.load(home).model_dirs
    folders += [s for s in os.environ.get("SAWTAK_SEARCH", "").split(os.pathsep) if s]
    if not folders:
        raise SawtakError("no folders: use --dir FOLDER, or add model folders in the web Settings")
    found = modelscan.scan(folders)
    if not found:
        print("no models found in:", ", ".join(folders))
        return 0
    marks = {"verified": "OK ", "declared": "OK*", "unverified": "?  ", "custom": "!  "}
    print("licence: OK verified, OK* stated in the file, ? unknown (check the page), ! own terms\n")
    for m in found:
        lic = m.licence
        print(f"{marks.get(lic['state'], '?  ')} {m.role:6} {m.size / 2**30:6.2f} GiB  {m.name}")
        print(f"      {m.detail}   {lic['spdx'] or 'licence unknown'}   {m.path}")
    return 0


def _engine_options(sp: argparse.ArgumentParser) -> None:
    """Options shared by every command that runs the speech engine."""
    sp.add_argument("--home", help="where jobs and the dictionary live (default: $SAWTAK_HOME)")
    sp.add_argument(
        "--search", action="append", default=[], metavar="DIR",
        help="folder to look for whisper-cli and models (repeatable; or $SAWTAK_SEARCH)",
    )  # fmt: skip
    sp.add_argument("--whisper-bin", help="path to whisper-cli")
    sp.add_argument("--whisper-model", help="path to ggml-large-v3-turbo.bin")
    sp.add_argument("--vad-model", help="path to the Silero VAD model (found automatically)")
    sp.add_argument(
        "--threads", type=int, help="CPU threads for Whisper (default: the Settings value, 8)"
    )
    sp.add_argument("--extra-whisper", default="", help="extra whisper-cli flags, in quotes")


# ---- argument parsing ------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sawtak", description="Arabic video -> English dub, locally.")
    p.add_argument("--version", action="version", version=f"sawtak {__version__}")
    p.add_argument("--config", help="the sawtak.toml to use (default: found automatically)")
    p.add_argument(
        "--models-dir",
        help="model store folder (default: $SAWTAK_MODELS or ~/.local/share/sawtak/models)",
    )
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("doctor", help="check this machine")
    d.add_argument("--json", action="store_true", help="print the report as JSON")
    d.set_defaults(func=cmd_doctor, network=False)

    b = sub.add_parser(
        "asr-bench",
        help="compare speech engines (whisper.cpp, QwenCleo via audio.cpp) on your audio",
    )
    b.add_argument("audio", nargs="*", help="audio or video files to transcribe")
    b.add_argument("--out", default="asr-bench-out", help="folder for the report and raw outputs")
    b.add_argument(
        "--search",
        action="append",
        default=[],
        help="folder to look for programs/models in (repeatable)",
    )
    b.add_argument("--whisper-bin", help="path to whisper-cli")
    b.add_argument(
        "--whisper-model",
        action="append",
        default=[],
        help="a ggml model file; repeat it to compare several (e.g. turbo and the full large-v3)",
    )
    b.add_argument(
        "--ref",
        help="the right answer for the audio: an .srt or .sbv (e.g. YouTube's captions) or a .txt",
    )
    b.add_argument(
        "--clip",
        help="only use this part of the audio, START,LENGTH (seconds or mm:ss), e.g. 2:00,3:00",
    )
    b.add_argument("--beams", help="whisper beam sizes to try, e.g. 1,5")
    b.add_argument(
        "--vocab-prompt",
        action="store_true",
        help="also run whisper with your vocabulary list as its hint (what Sawtak does)",
    )
    b.add_argument(
        "--rescore",
        metavar="FOLDER",
        help="score an earlier run's transcripts against another --ref, without running anything",
    )
    b.add_argument("--audiocpp-bin", help="path to audiocpp_cli")
    b.add_argument("--qwencleo-dir", help="folder that contains qwencleo-asr-q8_0.gguf")
    b.add_argument("--threads", default="8", help="whisper thread counts to try, e.g. 8 or 4,8,12")
    b.add_argument(
        "--audiocpp-backends",
        default="cpu",
        help="audio.cpp backends to try, e.g. cpu or cpu,vulkan",
    )
    b.add_argument(
        "--glossary", action="store_true", help="also run whisper with a Linux-terms prompt"
    )
    b.add_argument("--extra-whisper", default="", help="extra arguments for whisper-cli (quoted)")
    b.add_argument("--extra-audiocpp", default="", help="extra arguments for audiocpp_cli (quoted)")
    b.add_argument("--timeout", type=float, default=3600, help="seconds before one run is stopped")
    b.add_argument("--ref-dir", help="folder with <audio name>.ref.txt corrected transcripts")
    b.add_argument(
        "--only",
        choices=["both", "whisper", "qwencleo"],
        default="both",
        help="run just one engine",
    )
    b.set_defaults(func=cmd_asr_bench, network=False)

    t = sub.add_parser("transcribe", help="stage 1: audio or video -> Arabic subtitles (.ar.srt)")
    t.add_argument("media", help="audio or video file")
    t.add_argument("--out", help="where to write the SRT (default: next to the media)")
    _engine_options(t)
    t.set_defaults(func=cmd_transcribe, network=False)

    rn = sub.add_parser("runs", help="the run history: times, settings and what changed")
    rn.add_argument("--home", help="Sawtak data folder")
    rn.add_argument("--stage", choices=["transcribe", "translate", "dub"], default="")
    rn.add_argument("--last", type=int, default=20, help="how many runs to show (0 = all)")
    rn.set_defaults(func=cmd_runs, network=False)

    bn = sub.add_parser("bench", help="run all stages on a short clip and compare with past runs")
    bn.add_argument("media", help="a short audio or video file")
    bn.add_argument("--description", default="", help="one line about the clip")
    bn.add_argument("--keep", action="store_true", help="keep the test job when done")
    bn.add_argument("--last", type=int, default=9, help="how many runs to show in the report")
    _engine_options(bn)
    bn.set_defaults(func=cmd_bench, network=False)

    tr = sub.add_parser("translate", help="stage 2: Arabic .srt -> English .srt (local model)")
    tr.add_argument("file", help="an Arabic SRT file")
    tr.add_argument("--out", help="where to write the English SRT (default: next to the input)")
    tr.add_argument("--description", default="", help="one line about the video, helps the model")
    tr.add_argument("--llm-url", default="", help="use a running OpenAI-compatible server")
    tr.add_argument(
        "--llm-model", default="", help="a GGUF file (default: your choice in Settings)"
    )
    tr.add_argument("--home", help="Sawtak data folder")
    tr.add_argument("--search", action="append", default=[], help="folder to look in (repeatable)")
    tr.set_defaults(func=cmd_translate, network=False)

    sv = sub.add_parser("serve", help="the web page (upload, live progress, audit editor)")
    sv.add_argument("--host", help="address to listen on (default: sawtak.toml, else 0.0.0.0)")
    sv.add_argument("--port", type=int, help="port (default: sawtak.toml, else 8080)")
    _engine_options(sv)
    sv.set_defaults(func=cmd_serve, network=False)

    su = sub.add_parser("setup", help="build the portable folder: config, engines, app, launcher")
    su.add_argument("root", help="the folder to create or update, e.g. /opt/sawtak-portable")
    su.add_argument(
        "--search", action="append", default=[], help="where to look for engines/models"
    )
    su.add_argument(
        "--models", action="append", default=[], help="a models folder to point at (repeatable)"
    )
    su.add_argument(
        "--model",
        action="append",
        default=[],
        help="a model file (or voice-model folder) to put INSIDE the folder (repeatable)",
    )
    su.add_argument("--data", help="your personal data folder (default: ROOT/data)")
    su.add_argument("--whisper", default="", help="path of whisper-cli (default: find one)")
    su.add_argument("--llama", default="", help="path of llama-server (default: find one)")
    su.add_argument("--with-vulkan", action="store_true", help="also copy the Vulkan GPU libraries")
    su.add_argument("--import-data", help="copy an existing Sawtak data folder (jobs, settings)")
    su.add_argument("--force", action="store_true", help="rewrite sawtak.toml")
    su.set_defaults(func=cmd_setup, network=False)
    for name, fn, text in (
        ("start", cmd_start, "start Sawtak in the background"),
        ("stop", cmd_stop, "stop it"),
        ("restart", cmd_restart, "stop and start"),
        ("status", cmd_app_status, "is it running, where, and are the engines and models in place"),
    ):
        sub.add_parser(name, help=text).set_defaults(func=fn, network=False)
    sv2 = sub.add_parser("service", help="start Sawtak at boot (systemd, no root needed)")
    sv2.add_argument("action", choices=["install", "uninstall"])
    sv2.add_argument("--enable", action="store_true", help="also enable and start it now")
    sv2.set_defaults(func=cmd_service, network=False)

    m = sub.add_parser("models", help="manage the model store").add_subparsers(
        dest="action", required=True
    )

    def add(name: str, func, helptext: str, network: bool = False):
        sp = m.add_parser(name, help=helptext)
        sp.add_argument("--manifest", help="path to models.toml (default: ./models.toml)")
        sp.set_defaults(func=func, network=network)
        return sp

    def selectors(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("ids", nargs="*", help="model ids (default: everything up to --stage)")
        sp.add_argument("--stage", type=int, help="only models needed up to this pipeline stage")
        sp.add_argument(
            "--with-optional", action="store_true", help="include optional (bake-off) models"
        )

    add("check", cmd_check, "licence gate over the manifest (offline)")
    add("list", cmd_list, "list manifest models and what is on disk")
    pl = add("plan", cmd_plan, "show what would be downloaded (no download)", network=True)
    selectors(pl)
    pl.add_argument("--files", action="store_true", help="list every file and its size")
    ft = add("fetch", cmd_fetch, "download models (asks first)", network=True)
    selectors(ft)
    ft.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ft.add_argument("--max-gb", type=float, help="refuse if the download is bigger than this")
    vf = add("verify", cmd_verify, "re-check files on disk (offline)")
    vf.add_argument("ids", nargs="*")
    vf.add_argument("--quick", action="store_true", help="check sizes only, skip hashing")
    pa = add("path", cmd_path, "print the folder of an installed model (offline)")
    pa.add_argument("id")
    sc = add("scan", cmd_models_scan, "list models found in folders, with licence state (offline)")
    sc.add_argument("--dir", action="append", default=[], help="folder to scan (repeatable)")
    sc.add_argument("--home", help="where Sawtak keeps its settings")
    add("status", cmd_status, "store location, disk use, data-plan bookkeeping (offline)")
    ex = add("export", cmd_export, "copy models to another store, e.g. a USB disk (offline)")
    ex.add_argument("path")
    ex.add_argument("ids", nargs="*")
    ex.add_argument("--quick", action="store_true")
    im = add("import", cmd_import, "copy models in from another store (offline)")
    im.add_argument("path")
    im.add_argument("ids", nargs="*")
    im.add_argument("--quick", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg_path = None if args.command == "setup" else config_mod.find(args.config)
        args._cfg = config_mod.load(cfg_path) if cfg_path else None
    except SawtakError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args._cfg:
        config_mod.apply(args._cfg)
    if not args.network:  # only plan/fetch may ever use the network
        netguard.lock_network()
    try:
        return args.func(args)
    except SawtakError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "\ninterrupted. Downloads resume where they stopped if you run the same command.",
            file=sys.stderr,
        )
        return 130
