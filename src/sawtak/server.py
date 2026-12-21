# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Sawtak web page and its small JSON API (Python standard library only).

Open it from any device on your network. There is NO password: use it on a trusted
network only (or put a reverse proxy with login in front of it).

    GET  /                        the page
    GET  /api/info                version, engines, folders
    GET  /api/jobs                all jobs            POST /api/jobs?name=x.mp4  (file as body)
    GET  /api/jobs/<id>           one job             DELETE /api/jobs/<id>
    GET  /api/jobs/<id>/events    live progress (server-sent events)
    GET  /api/jobs/<id>/media     the original file (supports seeking)
    GET  /api/jobs/<id>/cues      subtitles + automatic changes   PUT = save your edits
    GET  /api/jobs/<id>/srt       download the subtitles
    GET  /api/jobs/<id>/levels    loudness of the original (for missing-speech marks)
    GET  /api/terms               the dictionary text             PUT = replace it
    POST /api/terms/add           {"before": ..., "after": ...}   add one rule
"""

from __future__ import annotations

import difflib
import json
import mimetypes
import os
import re
import subprocess
import threading
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import (
    __version__,
    dub,
    lineredo,
    loudness,
    modelscan,
    repair,
    runlog,
    srt,
    storage,
    terms,
    transcribe,
    translate,
    vocab,
    wordtime,
)
from . import settings as settings_mod
from .errors import SawtakError
from .jobs import JobStore
from .transcribe import PREVIEW, Worker, load_terms

WEB = Path(__file__).parent / "web"
MAX_JSON = 4 * 1024 * 1024  # edits and dictionary are small text
CHUNK = 1024 * 1024


def _norm(text: str) -> str:
    return " ".join(text.split())


def add_rule(path: Path, before: str, after: str) -> bool:
    """Add "before = after" to the dictionary file. Nothing is added twice; a rule for the same
    word replaces the old one. Returns False if the rule was already there."""
    before, after = _norm(before), _norm(after)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    out, found = [], False
    for line in lines:
        wrong, sep, right = line.partition("=")
        if sep and not line.lstrip().startswith("#") and _norm(wrong) == before:
            if _norm(right) == after and not found:
                return False
            if not found:
                out.append(f"{before} = {after}")
                found = True
            continue  # an older, different rule for the same word is replaced
        out.append(line)
    if not found:
        out.append(f"{before} = {after}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return True


def known_rule(home: Path, before: str, after: str) -> bool:
    """Is this exact correction already in the dictionary (yours or the built-in one)?"""
    pairs = terms.parse_rules(terms.default_text())
    mine = home / "terms.txt"
    if mine.is_file():
        pairs += terms.parse_rules(mine.read_text(encoding="utf-8"))
    return (_norm(before), _norm(after)) in {(_norm(a), _norm(b)) for a, b in pairs}


def suggestions(auto: str, reviewed: str) -> list[dict]:
    """Word swaps you made (e.g. "فدورة" -> "فيدورا"), offered as new dictionary rules."""
    a, b = auto.split(), reviewed.split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "replace" and 0 < i2 - i1 <= 3 and 0 < j2 - j1 <= 3:
            out.append({"before": " ".join(a[i1:i2]), "after": " ".join(b[j1:j2])})
    return out


class App:
    """Everything the request handlers share."""

    def __init__(self, home: Path, engines_getter, host: str, port: int):
        self.home = home
        self.store = JobStore(home)
        self.engines_getter = engines_getter
        self.worker = Worker(
            self.store, engines_getter, self._translate_job, self._dub_job, self._chain
        )
        self.host, self.port = host, port
        self._fail_interrupted()
        threading.Thread(target=self._auto_clean_loop, daemon=True).start()

    def search_roots(self) -> list[Path]:
        """Folders to look in for llama-server and models: your model folders + --search."""
        cfg = settings_mod.load(self.home)
        roots = [Path(d) for d in cfg.model_dirs]
        roots += [Path(p) for p in os.environ.get("SAWTAK_SEARCH", "").split(os.pathsep) if p]
        try:
            roots += list(self.engines_getter().search)
        except SawtakError:
            pass
        return roots

    def _translate_job(self, job_id: str) -> None:
        translate.run_translate(
            self.store, job_id, settings_mod.load(self.home), self.search_roots()
        )

    def _dub_job(self, job_id: str) -> None:
        dub.run_dub(self.store, job_id, settings_mod.load(self.home), self.search_roots())

    def _chain(self, job_id: str, kind: str) -> None:
        """ "Continue by itself": when a stage ends well, queue the next one that has not run yet.
        Off by default (a dub takes hours); a stage you cancelled never continues."""
        mode = settings_mod.load(self.home).auto_continue
        if mode == "off":
            return
        state = self.store.get(job_id)
        if (
            kind == "transcribe"
            and state.get("status") == "done"
            and not (state.get("en") or {}).get("status")
        ):
            translate.source_srt(self.store, job_id)
            self.store.update(job_id, en={"status": "queued", "pct": 0, "note": "", "error": "",
                                          "model": ""})  # fmt: skip
            self.worker.submit(job_id, "translate")
        elif (
            kind == "translate"
            and mode == "dub"
            and (state.get("en") or {}).get("status") == "done"
            and not (state.get("dub") or {}).get("status")
        ):
            if not dub.status(self.home, settings_mod.load(self.home), self.search_roots())[
                "ready"
            ]:
                self.store.log(job_id, "auto-continue: the voice is not set up, so no dub")
                return
            self.store.update(job_id, dub={"status": "queued", "pct": 0, "note": "", "error": "",
                                           "request": {"mode": "all", "lines": []}})  # fmt: skip
            self.worker.submit(job_id, "dub")

    def _fail_interrupted(self) -> None:
        """A job that was running when the server stopped cannot be resumed: say so."""
        for job in self.store.list():
            if job["status"] in ("running", "queued"):
                self.store.update(job["id"], status="error", error="interrupted by a restart")
            if (job.get("en") or {}).get("status") in ("running", "queued"):
                self.store.update(job["id"], en={**job["en"], "status": "error",
                                                 "error": "interrupted by a restart"})  # fmt: skip
            if (job.get("dub") or {}).get("status") in ("running", "queued"):
                self.store.update(job["id"], dub={**job["dub"], "status": "error",
                                                  "error": "interrupted by a restart"})  # fmt: skip

    def _auto_clean_loop(self) -> None:
        """If you set "remove jobs older than N days", do it at start and every 6 hours."""
        while True:
            days = settings_mod.load(self.home).auto_clean_days
            if days > 0:
                try:
                    storage.execute(
                        self.store, storage.plan(self.store, storage.Rules(older_than_days=days))
                    )
                except Exception as exc:  # noqa: BLE001 - never let cleaning stop the server
                    print(f"auto-clean failed: {exc!r}")
            time.sleep(6 * 3600)

    def models(self) -> dict:
        """Models found in your folders, your choices, and what 'automatic' would pick."""
        cfg = settings_mod.load(self.home)
        roots = list(cfg.model_dirs)
        try:
            roots += [str(p) for p in self.engines_getter().search]
        except SawtakError:
            pass
        found = modelscan.scan(roots)
        auto = {r: modelscan.default_pick(found, r) for r in ("speech", "vad", "llm")}
        return {
            "dirs": cfg.model_dirs,
            "models": [m.as_dict() for m in found],
            "chosen": {"speech": cfg.whisper_model, "vad": cfg.vad_model, "llm": cfg.llm_model},
            "auto": {k: (v.path if v else "") for k, v in auto.items()},
            "confirmed": cfg.confirmed_models,
        }

    def engines_info(self) -> dict:
        try:
            return {"ok": True, **self.engines_getter().describe()}
        except SawtakError as exc:
            return {"ok": False, "error": str(exc)}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"Sawtak/{__version__}"
        protocol_version = "HTTP/1.1"

        # ---- small helpers ----
        def log_message(self, fmt, *args):  # quiet by default
            pass

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, code: int = 200) -> None:
            for item in data if isinstance(data, list) else [data]:
                if isinstance(item, dict) and "id" in item and "status" in item:
                    item["now"] = time.time()  # the board's clock, so timers need no synced clocks
            self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json")

        def _error(self, code: int, message: str) -> None:
            self._json({"error": message}, code)

        def _body(self) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_JSON:
                raise SawtakError("request too large")
            return self.rfile.read(n)

        def _job(self, job_id: str) -> dict:
            return app.store.get(job_id)

        # ---- routing ----
        def do_GET(self):
            try:
                self._get()
            except SawtakError as exc:
                self._error(404, str(exc))
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:  # noqa: BLE001 - one bad request must not spam the console
                print(f"error while answering {self.path}: {exc!r}")
                try:
                    self._error(500, "internal error")
                except OSError:
                    pass

        def do_POST(self):
            try:
                self._post()
            except SawtakError as exc:
                self._error(400, str(exc))
            except (ValueError, KeyError) as exc:
                self._error(400, f"bad request: {exc}")

        def do_PUT(self):
            try:
                self._put()
            except SawtakError as exc:
                self._error(400, str(exc))
            except (ValueError, KeyError) as exc:
                self._error(400, f"bad request: {exc}")

        def do_DELETE(self):
            try:
                m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})", urlparse(self.path).path)
                if not m:
                    return self._error(404, "not found")
                app.store.delete(m.group(1))
                self._json({"ok": True})
            except SawtakError as exc:
                self._error(400, str(exc))

        def _get(self) -> None:
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(unquote(path[len("/static/") :]))
            if path == "/api/info":
                return self._json({
                    "version": __version__, "home": str(app.home), "cpus": os.cpu_count() or 4,
                    "engines": app.engines_info(),
                    "settings": asdict(settings_mod.load(app.home)),
                })  # fmt: skip
            if path == "/api/settings":
                return self._json(asdict(settings_mod.load(app.home)))
            if path == "/api/models":
                return self._json(app.models())
            if path == "/api/storage":
                return self._json(storage.usage(app.store))
            if path == "/favicon.ico":
                return self._static("icon-192.png")
            if path == "/api/jobs":
                return self._json(app.store.list())
            if path == "/api/voice/sample":
                sample = dub.reference(app.home)
                if not sample.is_file():
                    return self._error(404, "no voice sample")
                return self._send(200, sample.read_bytes(), "audio/wav")
            if path == "/api/voice":
                return self._json(
                    dub.status(app.home, settings_mod.load(app.home), app.search_roots())
                )
            if path == "/api/runs":
                return self._json({"runs": runlog.annotate(runlog.load(app.home))[-200:]})
            if path == "/api/glossary":
                text = translate.load_glossary(app.home)
                return self._send(200, text.encode(), "text/plain; charset=utf-8")
            if path == "/api/terms":
                load_terms(app.home)  # makes the file on first use
                text = (app.home / "terms.txt").read_text(encoding="utf-8")
                return self._send(200, text.encode(), "text/plain; charset=utf-8")
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})(?:/(\w+))?", path)
            if not m:
                return self._error(404, "not found")
            job_id, what = m.groups()
            state = self._job(job_id)
            if what is None:
                return self._json(state)
            if what == "events":
                return self._events(job_id)
            if what == "media":
                return self._media(job_id, state)
            if what == "cues":
                lang = parse_qs(urlparse(self.path).query).get("lang", ["ar"])[0]
                return self._json(self._cues(job_id, "en" if lang == "en" else "ar"))
            if what == "log":
                tail = int(parse_qs(urlparse(self.path).query).get("tail", ["300"])[0])
                text = app.store.read_log(job_id, max(10, min(tail, 5000)))
                return self._send(200, text.encode(), "text/plain; charset=utf-8")
            if what == "dubplan":
                folder = app.store.dir(job_id)
                return self._json(dub.plan(app.home, folder, settings_mod.load(app.home),
                                           app.search_roots()))  # fmt: skip
            if what == "dubsync":
                return self._json(dub.sync_report(app.store.dir(job_id)) or {})
            if what == "dub":
                kind = parse_qs(urlparse(self.path).query).get("kind", ["wav"])[0]
                return self._dub_file(job_id, state, "mp4" if kind == "mp4" else "wav")
            if what == "bundle":
                zip_path, names = storage.bundle(app.store, job_id)
                stem = Path(names[0]).name.rsplit(".", 2)[0]
                plain = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or job_id
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(zip_path.stat().st_size))
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{plain}.zip"; '
                    f"filename*=UTF-8''{quote(stem + '.zip')}",
                )
                self.end_headers()
                with zip_path.open("rb") as fh:
                    while chunk := fh.read(CHUNK):
                        self.wfile.write(chunk)
                return None
            if what == "levels":  # how loud the original is, for "possible missing speech" marks
                folder = app.store.dir(job_id)
                media = folder / (state.get("media") or "")
                if not state.get("media") or not media.is_file():
                    raise SawtakError("the original file is not in this job any more")
                return self._json(loudness.for_job(folder, media))
            if what == "srt":
                lang = parse_qs(urlparse(self.path).query).get("lang", ["ar"])[0]
                return self._download_srt(job_id, state, "en" if lang == "en" else "ar")
            return self._error(404, "not found")

        def _post(self) -> None:
            url = urlparse(self.path)
            if url.path == "/api/jobs":
                return self._upload(parse_qs(url.query).get("name", ["media"])[0])
            if url.path == "/api/cleanup":
                data = json.loads(self._body() or b"{}")
                rules = storage.Rules(
                    failed=bool(data.get("failed")), temp=bool(data.get("temp")),
                    older_than_days=max(int(data.get("older_than_days") or 0), 0),
                    originals=bool(data.get("originals")),
                )  # fmt: skip
                found = storage.plan(app.store, rules)
                out = found.as_dict()
                if not data.get("dry_run"):
                    out["freed"] = storage.execute(app.store, found)
                return self._json(out)
            if url.path == "/api/voice":
                return self._upload_voice()
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/dub", url.path)
            if m:
                job_id = m.group(1)
                state = self._job(job_id)
                if (state.get("dub") or {}).get("status") in ("running", "queued"):
                    raise SawtakError("already dubbing")
                dub.english_srt(app.store.dir(job_id))  # fails clearly if Stage 2 is not done
                body = json.loads(self._body() or b"{}")
                mode = "all" if body.get("mode") == "all" else "changed"
                redo = [int(n) for n in body.get("lines") or []]
                app.store.update(
                    job_id,
                    dub={"status": "queued", "pct": 0, "note": "", "error": "",
                         "request": {"mode": mode, "lines": redo}},
                )  # fmt: skip
                app.worker.submit(job_id, "dub")
                return self._json(app.store.get(job_id), 202)
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/translate", url.path)
            if m:
                job_id = m.group(1)
                state = self._job(job_id)
                if (state.get("en") or {}).get("status") in ("running", "queued"):
                    raise SawtakError("already translating")
                translate.source_srt(app.store, job_id)  # fails clearly if there is no Arabic yet
                data = json.loads(self._body() or b"{}")
                old = app.store.dir(job_id) / "en.reviewed.srt"
                if old.is_file():  # a new translation replaces the old edits (kept as a backup)
                    old.replace(old.with_name("en.reviewed.backup.srt"))
                app.store.update(job_id, description=str(data.get("description", ""))[:1000],
                                 en={"status": "queued", "pct": 0, "note": "", "error": "",
                                     "model": ""})  # fmt: skip
                app.worker.submit(job_id, "translate")
                return self._json(app.store.get(job_id), 202)
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/importsrt", url.path)
            if m:
                return self._import_srt(m.group(1), parse_qs(url.query).get("lang", ["ar"])[0])
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/cancel", url.path)
            if m:
                job_id = m.group(1)
                self._job(job_id)
                if not app.worker.cancel(job_id):
                    raise SawtakError("nothing is running for this job")
                return self._json(app.store.get(job_id), 202)
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/(relisten|retranslate)", url.path)
            if m:
                job_id, what = m.groups()
                self._job(job_id)
                if app.worker.busy():
                    raise SawtakError("another stage is running; try again when it is done")
                body = json.loads(self._body() or b"{}")
                spans = [(float(a), float(b)) for a, b in body.get("spans", [])][:40]
                if not spans:
                    raise SawtakError("no lines chosen")
                if what == "relisten":
                    found = lineredo.listen_again(app.store, job_id, app.engines_getter(), spans)
                else:
                    found = lineredo.translate_again(app.store, job_id, spans, app.search_roots())
                return self._json({"results": found})
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/retranscribe", url.path)
            if m:
                job_id = m.group(1)
                state = self._job(job_id)
                if state["status"] in ("running", "queued"):
                    raise SawtakError("already running")
                folder = app.store.dir(job_id)
                if str(state.get("source", "")).startswith("srt") or not (
                    state.get("media") and (folder / state["media"]).is_file()
                ):
                    raise SawtakError(
                        "the original file is not in this job any more (it was removed to free "
                        "space, or the job was made from an SRT), so it cannot be transcribed again"
                    )
                old = folder / "ar.reviewed.srt"
                if (
                    old.is_file()
                ):  # your edits are kept as a backup, the new transcript replaces them
                    old.replace(old.with_name("ar.reviewed.backup.srt"))
                (folder / "ar.raw.first.srt").unlink(missing_ok=True)
                fresh = [
                    {**st, "status": "pending", "pct": None, "note": ""} for st in state["steps"]
                ]
                app.store.update(
                    job_id, status="queued", error="", eta_seconds=None, took=None,
                    started_at=None, steps=fresh,
                )  # fmt: skip
                app.worker.submit(job_id)
                return self._json(app.store.get(job_id), 202)
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/(pin|trim)", url.path)
            if m:
                job_id, action = m.groups()
                data = json.loads(self._body() or b"{}")
                if action == "pin":
                    app.store.update(job_id, pinned=bool(data.get("pinned")))
                    return self._json({"ok": True})
                try:
                    freed = storage.trim(app.store, job_id, [str(w) for w in data.get("what", [])])
                except ValueError as exc:
                    raise SawtakError(str(exc)) from exc
                return self._json({"ok": True, "freed": freed})
            if url.path == "/api/terms/add":
                data = json.loads(self._body())
                before, after = data["before"].strip(), data["after"].strip()
                if not before or not after or "=" in before:
                    raise SawtakError("a rule needs a wrong word and a right word")
                load_terms(app.home)
                added = add_rule(app.home / "terms.txt", before, after)
                vocab.learn(app.home, after)  # a Latin name you corrected is taught to Whisper too
                return self._json({"ok": True, "duplicate": not added})
            self._error(404, "not found")

        def _put(self) -> None:
            path = urlparse(self.path).path
            if path == "/api/settings":
                new = settings_mod.save(app.home, json.loads(self._body()))
                return self._json(asdict(new))
            if path == "/api/terms":
                (app.home).mkdir(parents=True, exist_ok=True)
                (app.home / "terms.txt").write_text(self._body().decode("utf-8"), encoding="utf-8")
                return self._json({"ok": True})
            if path == "/api/glossary":
                translate.load_glossary(app.home)
                (app.home / "glossary.txt").write_text(
                    self._body().decode("utf-8"), encoding="utf-8"
                )
                return self._json({"ok": True})
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/cues", path)
            if not m:
                return self._error(404, "not found")
            lang = parse_qs(urlparse(self.path).query).get("lang", ["ar"])[0]
            self._save_cues(m.group(1), json.loads(self._body()), "en" if lang == "en" else "ar")

        # ---- pieces ----
        def _static(self, name: str) -> None:
            target = (WEB / name).resolve()
            if WEB.resolve() not in target.parents or not target.is_file():
                return self._error(404, "not found")
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
                ctype += "; charset=utf-8"
            self._send(200, target.read_bytes(), ctype)

        def _upload(self, name: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                raise SawtakError("empty upload")
            state = app.store.create(name)
            folder = app.store.dir(state["id"])
            ext = Path(state["name"]).suffix.lower()
            ext = ext if re.fullmatch(r"\.\w{1,6}", ext) else ".bin"
            target = folder / f"media{ext}"
            try:
                left = length
                with target.open("wb") as fh:
                    while left > 0:
                        chunk = self.rfile.read(min(CHUNK, left))
                        if not chunk:
                            raise SawtakError("upload was cut off")
                        fh.write(chunk)
                        left -= len(chunk)
            except Exception:
                app.store.delete(state["id"])
                raise
            if ext == ".srt":  # Arabic subtitles you bring: skip stage 1, go straight to stage 2
                raw = target.read_bytes()
                target.unlink()
                try:
                    brought = srt.clean_import(srt.decode(raw))
                except ValueError:
                    app.store.delete(state["id"])
                    raise SawtakError("this does not look like an SRT file") from None
                done = [{**st, "status": "done"} for st in state["steps"]]
                if srt.is_arabic(brought):  # Arabic you bring: skip stage 1, go to stage 2
                    (folder / "ar.reviewed.srt").write_text(srt.format(brought), encoding="utf-8")
                    app.store.update(state["id"], status="done", steps=done, source="srt")
                else:  # English you bring: skip stages 1 and 2, go to stage 3 (the dub)
                    (folder / "en.reviewed.srt").write_text(srt.format(brought), encoding="utf-8")
                    app.store.update(
                        state["id"], status="done", steps=done, source="srt-en",
                        en={"status": "done", "pct": 100, "note": "", "error": "",
                            "model": "imported", "flagged": 0},
                    )  # fmt: skip
                return self._json(app.store.get(state["id"]), 201)
            app.store.update(state["id"], media=target.name)
            app.worker.submit(state["id"])
            self._json(app.store.get(state["id"]), 201)

        def _events(self, job_id: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            seen, idle = -1, 0
            while True:
                state = app.store.get(job_id)
                if state["version"] != seen:
                    seen, idle = state["version"], 0
                    state["now"] = time.time()
                    self.wfile.write(f"data: {json.dumps(state, ensure_ascii=False)}\n\n".encode())
                    self.wfile.flush()
                    en_busy = any(
                        (state.get(k) or {}).get("status") in ("running", "queued")
                        for k in ("en", "dub")
                    )
                    if state["status"] in ("done", "error") and not en_busy:
                        return
                else:
                    idle += 1
                    if idle % 20 == 0:  # keep the connection alive
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                time.sleep(0.5)

        def _media(self, job_id: str, state: dict) -> None:
            folder = app.store.dir(job_id)
            path = folder / state["media"]
            if (folder / PREVIEW).is_file() and state.get("preview") == "ready":
                path = folder / PREVIEW  # a copy the browser can play
            if not state["media"] or not path.is_file():
                raise SawtakError("no media")
            size = path.stat().st_size
            start, end, code = 0, size - 1, 200
            rng = self.headers.get("Range")
            if rng and (m := re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                elif m.group(2):  # last N bytes
                    start = max(size - int(m.group(2)), 0)
                end = min(end, size - 1)
                code = 206
            if start > end:
                return self._error(416, "bad range")
            self.send_response(code)
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with path.open("rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    data = fh.read(min(CHUNK, left))
                    if not data:
                        break
                    self.wfile.write(data)
                    left -= len(data)

        def _cues(self, job_id: str, lang: str = "ar") -> dict:
            folder = app.store.dir(job_id)
            reviewed, auto = folder / f"{lang}.reviewed.srt", folder / f"{lang}.auto.srt"
            source = reviewed if reviewed.is_file() else auto
            if not source.is_file():
                raise SawtakError("no subtitles yet")
            cues = srt.parse(source.read_text(encoding="utf-8"))
            changes = {}
            if lang == "ar" and (folder / "changes.json").is_file():
                changes = json.loads((folder / "changes.json").read_text(encoding="utf-8"))
            marked = set(translate.english_flags(folder)) if lang == "en" else set()
            weak = wordtime.weak_lines(folder, cues) if lang == "ar" else {}
            return {
                "source": "reviewed" if source == reviewed else "auto",
                "lang": lang,
                "cues": [
                    {"n": n, "start": c.start, "end": c.end, "text": c.text,
                     "changes": changes.get(str(n), []) if source == auto else [],
                     "bad": (n in marked) if lang == "en" else (repair.sparse(c) or n in weak),
                     "conf": weak.get(n)}
                    for n, c in enumerate(cues, 1)
                ],
            }  # fmt: skip

        def _save_cues(self, job_id: str, data: dict, lang: str = "ar") -> None:
            folder = app.store.dir(job_id)
            cues = [
                srt.Cue(max(float(c["start"]), 0.0), float(c["end"]), str(c["text"]).strip())
                for c in data["cues"]
                if str(c["text"]).strip()
            ]
            cues = [srt.Cue(c.start, max(c.end, c.start + 0.1), c.text) for c in cues]
            cues.sort(key=lambda c: c.start)  # a re-timed line moves to its place in time
            if lang == "en":  # your English edits win over the automatic translation
                (folder / "en.reviewed.srt").write_text(srt.format(cues), encoding="utf-8")
                state = app.store.get(job_id)  # the card's count follows your edits
                app.store.update(
                    job_id, en={**state["en"], "flagged": len(translate.english_flags(folder))}
                )
                return self._json({"ok": True, "suggestions": []})
            (folder / "ar.reviewed.srt").write_text(srt.format(cues), encoding="utf-8")
            try:  # keep your own export folder in step with your edits
                storage.export_srt(app.store, job_id, settings_mod.load(app.home).export_dir)
            except OSError:
                pass
            found: list[dict] = []
            auto = folder / "ar.auto.srt"
            if auto.is_file():
                before = srt.parse(auto.read_text(encoding="utf-8"))
                if len(before) == len(cues):  # same number of lines: compare line by line
                    for old, new in zip(before, cues, strict=True):
                        found += suggestions(old.text, new.text)
            seen, unique = set(), []
            for s in found:
                key = (s["before"], s["after"])
                if key not in seen and not known_rule(app.home, *key):
                    seen.add(key)  # what is already in the dictionary is not offered again
                    unique.append(s)
            self._json({"ok": True, "suggestions": unique})

        def _upload_voice(self) -> None:
            import tempfile

            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 200 * 1024 * 1024:
                raise SawtakError("choose an audio file (up to 200 MB)")
            with tempfile.NamedTemporaryFile(suffix=".upload", delete=False) as tmp:
                left = n
                while left > 0:
                    chunk = self.rfile.read(min(CHUNK, left))
                    if not chunk:
                        break
                    tmp.write(chunk)
                    left -= len(chunk)
            try:
                dub.save_reference(app.home, Path(tmp.name))
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            try:  # write down what the sample says, so nobody has to type it
                eng = app.engines_getter()
                cfg = settings_mod.load(app.home)
                model, _vad = transcribe.choose_models(eng, cfg)
                text = dub.transcribe_reference(eng.whisper_bin, model, dub.reference(app.home),
                                                cfg.threads)  # fmt: skip
                if text:
                    settings_mod.save(app.home, {"voice_text": text})
            except (SawtakError, OSError, subprocess.SubprocessError):
                pass  # the box stays empty and can be filled in by hand
            self._json(dub.status(app.home, settings_mod.load(app.home), app.search_roots()))

        def _dub_file(self, job_id: str, state: dict, kind: str) -> None:
            folder = app.store.dir(job_id)
            src = folder / ("dub.mp4" if kind == "mp4" else "dub.en.wav")
            if not src.is_file():
                raise SawtakError("no dub yet")
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(state["name"]).stem).strip("_") or "dub"
            ctype = "video/mp4" if kind == "mp4" else "audio/wav"
            size = src.stat().st_size
            rng = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            start, end = 0, size - 1
            if rng and (rng.group(1) or rng.group(2)):
                start = int(rng.group(1) or 0)
                end = min(int(rng.group(2)) if rng.group(2) else size - 1, size - 1)
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Disposition", f'inline; filename="{stem}.dub.{kind}"')
            self.end_headers()
            with src.open("rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    data = fh.read(min(CHUNK, left))
                    if not data:
                        break
                    self.wfile.write(data)
                    left -= len(data)

        def _import_srt(self, job_id: str, lang: str) -> None:
            """Take back an SRT made in another editor (new times, lines, fixes) for one language.
            What was there is kept as <lang>.reviewed.backup.srt."""
            lang = "en" if lang == "en" else "ar"
            state = self._job(job_id)
            try:
                cues = srt.clean_import(srt.decode(self._body()))
            except ValueError as exc:
                raise SawtakError(f"cannot read this file: {exc}") from None
            folder = app.store.dir(job_id)
            current = folder / f"{lang}.reviewed.srt"
            if current.is_file():
                current.replace(folder / f"{lang}.reviewed.backup.srt")
            current.write_text(srt.format(cues), encoding="utf-8")
            if lang == "en":  # English that you bring counts as a finished translation
                en = state.get("en") or {}
                app.store.update(
                    job_id,
                    en={**en, "status": "done", "pct": 100, "error": "", "note": "",
                        "model": en.get("model") or "imported",
                        "flagged": len(translate.english_flags(folder))},
                )  # fmt: skip
            else:
                try:
                    storage.export_srt(app.store, job_id, settings_mod.load(app.home).export_dir)
                except OSError:
                    pass
            self._json({"ok": True, "lines": len(cues)})

        def _download_srt(self, job_id: str, state: dict, lang: str = "ar") -> None:
            folder = app.store.dir(job_id)
            names = ["en.reviewed.srt", "en.auto.srt"] if lang == "en" else [
                "ar.reviewed.srt", "ar.auto.srt"]  # fmt: skip
            src = next((folder / n for n in names if (folder / n).is_file()), folder / names[-1])
            if not src.is_file():
                raise SawtakError("no subtitles yet")
            stem = Path(state["name"]).stem or "subtitles"
            # HTTP headers are Latin-only, so an Arabic name goes in the RFC 5987 form
            # (filename*=UTF-8''...), with a plain fallback for old browsers.
            plain = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or "subtitles"
            conf = settings_mod.load(app.home)
            body = srt.laid_out(
                srt.decode(src.read_bytes()), conf.max_chars, conf.lines_per_block
            ).encode("utf-8")
            self._send(
                200, body, "application/x-subrip; charset=utf-8",
                {"Content-Disposition": (
                    f'attachment; filename="{plain}.{lang}.srt"; '
                    f"filename*=UTF-8''{quote(stem + '.' + lang + '.srt')}"
                )},
            )  # fmt: skip

    return Handler


def free_port(host: str, wanted: int, tries: int = 50) -> int:
    """`wanted` if it is free, otherwise the next free port (and say so)."""
    import socket

    for port in range(wanted, wanted + tries):
        with socket.socket() as probe:
            # same setting as the real server: a port that is only "cooling down" after the last
            # Sawtak was stopped is free (without this, every restart moved to the next port)
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
            except OSError:
                continue
        if port != wanted:
            print(f"Port {wanted} is busy (an older Sawtak, or another program): using {port}.")
        return port
    raise SawtakError(f"no free port between {wanted} and {wanted + tries - 1}")


def serve(home: Path, engines_getter, host: str = "0.0.0.0", port: int = 8080) -> None:
    """Run the web page until Ctrl+C."""
    # Never fight another program (or an older Sawtak) for the port: use the next free one.
    port = free_port(host, port)
    app = App(home, engines_getter, host, port)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    print(f"Sawtak is running: http://{host if host != '0.0.0.0' else 'localhost'}:{port}")
    print("No password is set: use this on a trusted network only.  Ctrl+C stops it.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()


def start_in_thread(home: Path, engines_getter, host="127.0.0.1", port=0):
    """For tests: start on a free port, return (httpd, base_url, app)."""
    app = App(home, engines_getter, host, port)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://{host}:{httpd.server_address[1]}", app
