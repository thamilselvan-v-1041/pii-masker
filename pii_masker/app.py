"""Local web app (FastAPI). Binds to 127.0.0.1 only.

Protection for a localhost app:
  * Host header must be localhost/127.0.0.1 (blocks DNS-rebinding).
  * Every /api call needs the X-PII-Token header (a random per-run secret
    embedded in the page). Other websites cannot read it or send the header
    without a CORS pre-flight, which this server never approves.
"""

from __future__ import annotations

import os
import platform
import re
import json
import secrets
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .detect.engine import Settings, get_nlp
from .formats import SUPPORTED, handler_for
from .archive import expand
from .store import KINDS, Store, StoreError, ai_prompt

WEB = Path(__file__).parent / "web"
MAX_UPLOAD = int(os.environ.get("PII_MASKER_MAX_MB", "200")) * 1024 * 1024


class ProjectIn(BaseModel):
    name: str | None = None
    description: str | None = None
    settings: dict | None = None


class KeepIn(BaseModel):
    tokens: list[str]


class TermsIn(BaseModel):
    terms: list[dict]


class BoxIn(BaseModel):
    page: int
    x0: float
    y0: float
    x1: float
    y1: float


class DictIn(BaseModel):
    deny: list[dict] = []
    allow: list[str] = []


class ReviewIn(BaseModel):
    decision: str
    version_id: str | None = None


class ShareIn(BaseModel):
    version_ids: list[str]


def create_app(data_dir: str | Path, port: int = 8765) -> FastAPI:
    store = Store(data_dir)
    token = secrets.token_urlsafe(32)
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost", "testserver"}
    app = FastAPI(title="PII Masker", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.state.token = token

    # warm the NER model in the background so the first upload is fast
    threading.Thread(target=lambda: get_nlp(Settings().ner_model), daemon=True).start()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host", "") not in allowed_hosts:
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)
        path = request.url.path
        if path.startswith("/api/v1/"):
            auth = request.headers.get("authorization", "")
            given = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
            if not given or not secrets.compare_digest(given, app.state.api_key):
                return JSONResponse({"detail": "Missing or invalid API key"}, status_code=401)
        elif path == "/internal/shutdown":
            # Only stop.sh / stop.ps1 / uninstall know this key (data/.stop_key); the Claude plugin never gets it.
            key = getattr(app.state, "stop_key", "")
            if not key or not secrets.compare_digest(request.headers.get("x-stop-key", ""), key):
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
        elif path.startswith("/api/") and not secrets.compare_digest(request.headers.get("x-pii-token", ""), token):
            return JSONResponse({"detail": "Missing or invalid app token"}, status_code=401)
        resp = await call_next(request)
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                                   "connect-src 'self'; frame-ancestors 'none'")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/internal/shutdown")
    def shutdown():
        """Graceful stop: finish requests and masking jobs in progress, then exit (see __main__)."""
        server = getattr(app.state, "server", None)
        if server is None:
            raise StoreError("Not running under the PII Masker launcher.")
        server.should_exit = True
        return {"stopping": True, "busy": bool(app.state.busy())}

    from .api_v1 import register as register_api_v1

    app.state.reviews = {}  # document id -> masked file held back until the user confirms it (Claude review flow)
    register_api_v1(app, store, store.dir, _run)

    @app.exception_handler(StoreError)
    async def store_error(_: Request, e: StoreError):
        return JSONResponse({"detail": str(e)}, status_code=400)

    @app.exception_handler(ValueError)
    async def value_error(_: Request, e: ValueError):
        return JSONResponse({"detail": str(e)}, status_code=400)

    # ------------------------------------------------------------------ page
    @app.get("/", response_class=HTMLResponse)
    def index():
        html = (WEB / "index.html").read_text(encoding="utf-8")
        return html.replace("__APP_TOKEN__", token).replace("__VERSION__", __version__)

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    # ------------------------------------------------------------------ meta
    @app.get("/api/meta")
    def meta():
        from .detect import engine  # status only: never block on model loading here

        status = (f"en_core_web_{engine._NLP.meta.get('name', '').split('_')[-1]}" if engine._NLP is not None
                  else ("unavailable" if engine._NLP_FAILED else "loading"))
        return {"version": __version__, "supported": SUPPORTED + [".zip"], "kinds": KINDS, "data_dir": str(store.dir), "ner_model": status,
                "claude_app": claude_app() is not None}

    # ------------------------------------------------------------------ Claude masking on/off (on while the server runs)
    @app.get("/api/plugin")
    def plugin_state():
        from .plugin_switch import is_enabled

        return {"enabled": is_enabled()}

    @app.post("/api/plugin")
    def plugin_set(body: dict):
        from .plugin_switch import set_enabled

        return set_enabled(body.get("enabled") is True)

    @app.get("/api/prompt")
    def prompt(filename: str = "file.xlsx"):
        return {"prompt": ai_prompt(filename)}

    # ------------------------------------------------------------------ projects
    @app.get("/api/projects")
    def projects(deleted: bool = False):
        return store.projects(deleted=deleted)

    @app.post("/api/projects")
    def create_project(p: ProjectIn):
        return store.create_project(p.name or "", p.description or "")

    @app.patch("/api/projects/{pid}")
    def update_project(pid: str, p: ProjectIn):
        return store.update_project(pid, p.name, p.description, p.settings)

    @app.delete("/api/projects/{pid}")
    def delete_project(pid: str, permanent: bool = False):
        store.delete_project(pid, permanent)
        return {"ok": True}

    @app.post("/api/projects/{pid}/restore")
    def restore_project(pid: str):
        return store.restore_project(pid)

    @app.get("/api/projects/{pid}")
    def project(pid: str):
        return store.project(pid)

    # ------------------------------------------------------------------ documents
    @app.get("/api/projects/{pid}/documents")
    def documents(pid: str):
        return store.documents(pid)

    async def _read(f: UploadFile) -> bytes:
        data = await f.read()
        if len(data) > MAX_UPLOAD:
            raise StoreError(f"{f.filename} is larger than {MAX_UPLOAD // (1024 * 1024)} MB.")
        return data

    @app.post("/api/projects/{pid}/documents")
    async def upload_originals(pid: str, files: list[UploadFile] = File(...)):
        """Synchronous upload (used by scripts/tests). ZIPs are unpacked."""
        store.project(pid)
        done, errors = [], []
        for f in files:
            data = await _read(f)
            items, failed = expand(f.filename or "file", data)
            errors += [{"file": x["source"] or x["name"], "error": x["error"]} for x in failed]
            for it in items:
                try:
                    done.append(await _run(store.add_original, pid, it["name"], it["data"]))
                except (StoreError, ValueError) as e:
                    errors.append({"file": it["source"] or it["name"], "error": str(e)})
        return {"documents": done, "errors": errors}

    # ---- background upload jobs: progress + per-file failures
    jobs: dict[str, dict] = {}
    jobs_lock = threading.Lock()

    def _job_view(j: dict) -> dict:
        with jobs_lock:
            items = [{k: v for k, v in it.items() if k != "data"} for it in j["items"]]
            return {**{k: v for k, v in j.items() if k != "items"}, "items": items}

    def _run_job(j: dict) -> None:
        pid = j["project_id"]
        for it in j["items"]:
            if it["status"] != "queued":
                continue
            with jobs_lock:
                it["status"] = "masking"
                j["current"] = it["name"]
            try:
                doc = store.add_original(pid, it["name"], it.pop("data"))
                m = [v for v in doc["versions"] if v["kind"] == "masked"][-1]
                rep = m["report"] or {}
                leak_ok = bool(rep.get("leak_check", {}).get("passed"))
                with jobs_lock:
                    it.update(status="done" if leak_ok else "warning", doc_id=doc["id"], masked_version=m["id"],
                              masked_name=m["filename"], values=rep.get("total", 0),
                              error=None if leak_ok else "Masked, but the leak check failed. Do not share; add the values to Rules and re-mask.")
            except Exception as e:  # noqa: BLE001
                it.pop("data", None)
                with jobs_lock:
                    it.update(status="failed", error=str(e) or e.__class__.__name__)
            with jobs_lock:
                j["processed"] += 1
        with jobs_lock:
            j["state"] = "finished"
            j["current"] = None
            j["finished"] = time.time()

    @app.post("/api/projects/{pid}/uploads")
    async def start_upload(pid: str, files: list[UploadFile] = File(...)):
        store.project(pid)
        items = []
        for f in files:
            data = await _read(f)
            ok, failed = await _run(expand, f.filename or "file", data)
            items += [{"name": x["name"], "source": x["source"], "data": x["data"], "status": "queued"} for x in ok]
            items += [{"name": x["name"], "source": x["source"], "status": "failed", "error": x["error"]} for x in failed]
        jid = secrets.token_hex(8)
        j = {"id": jid, "project_id": pid, "state": "running", "total": len(items),
             "processed": sum(1 for x in items if x["status"] == "failed"), "current": None, "started": time.time(), "items": items}
        with jobs_lock:
            for old in [k for k, v in jobs.items() if v.get("finished") and time.time() - v["finished"] > 3600]:
                jobs.pop(old, None)
            jobs[jid] = j
        threading.Thread(target=_run_job, args=(j,), daemon=True).start()
        return _job_view(j)

    # Used at shutdown: wait until upload jobs that are still masking have finished.
    app.state.busy = lambda: any(j.get("state") == "running" for j in list(jobs.values()))

    @app.get("/api/jobs/{jid}")
    def job_status(jid: str):
        j = jobs.get(jid)
        if not j:
            raise StoreError("Upload job not found.")
        return _job_view(j)

    @app.post("/api/projects/{pid}/ai-results")
    async def upload_ai_result(pid: str, file: UploadFile = File(...), doc_id: str | None = Form(None)):
        data = await _read(file)
        return await _run(store.add_ai_result, pid, file.filename or "result", data, doc_id or None)

    @app.post("/api/documents/{did}/mask")
    async def remask(did: str):
        return await _run(store.mask, did, None, "masked again")

    @app.post("/api/documents/{did}/keep-unmasked")
    async def keep_unmasked(did: str, body: KeepIn):
        return await _run(store.keep_unmasked, did, body.tokens)

    @app.post("/api/documents/{did}/always-mask")
    async def always_mask(did: str, body: TermsIn):
        return await _run(store.always_mask, did, body.terms)

    @app.post("/api/documents/{did}/text-in-box")
    async def text_in_box(did: str, b: BoxIn):
        return await _run(store.text_in_box, did, b.page, (b.x0, b.y0, b.x1, b.y1))

    @app.post("/api/projects/{pid}/refresh")
    async def refresh_project(pid: str):
        return await _run(store.refresh_masking, pid)

    @app.post("/api/versions/{vid}/unmask")
    async def reunmask(vid: str):
        v = store.version(vid)
        if v["kind"] != "ai_result":
            raise StoreError("Only AI results can be unmasked.")
        return await _run(store.unmask, vid)

    @app.get("/api/versions/{vid}/download")
    def download(vid: str, view: str = "file"):
        v, name, data = store.view_file(vid, view)
        store._event(v["project_id"], "downloaded", f"{name} (v{v['no']}, {v['kind']}{', with real values' if view == 'both' else ''})")
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    @app.get("/api/versions/{vid}/preview")
    def preview(vid: str, limit: int = 200_000):
        from . import tokens as tk

        v, data = store.read_version(vid)
        text = handler_for(v["filename"]).extract_text(data)[:limit + 1]
        known = {e["token"] for e in store.entities(v["project_id"])}
        return {"filename": v["filename"], "kind": v["kind"], "text": text[:limit], "truncated": len(text) > limit,
                "report": v["report"], "tokens": tk.find_all(text, known)}

    @app.get("/activity", response_class=HTMLResponse)
    def activity_page():
        html = (WEB / "activity.html").read_text(encoding="utf-8")
        return html.replace("__APP_TOKEN__", token).replace("__VERSION__", __version__)

    @app.get("/preview/{vid}", response_class=HTMLResponse)
    def preview_page(vid: str):
        html = (WEB / "preview.html").read_text(encoding="utf-8")
        return html.replace("__APP_TOKEN__", token).replace("__VERSION__", __version__).replace("__VID__", vid if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", vid) else "")

    @app.get("/review/{did}")
    def review_page(did: str):
        """Opens the latest masked version of a document held for review (the preview shows the review bar)."""
        from fastapi.responses import RedirectResponse

        masked = [v for v in store.document(did)["versions"] if v["kind"] == "masked"]
        if not masked:
            raise StoreError("This document has no masked version.")
        return RedirectResponse(f"/preview/{masked[-1]['id']}?review=1", status_code=303)

    @app.post("/api/documents/{did}/review")
    def decide_review(did: str, body: ReviewIn):
        """The user's answer on the review bar: confirm a masked version (Claude gets that one), or cancel."""
        r = app.state.reviews.get(did)
        if not r or r["state"] != "pending":
            raise StoreError("Claude is not waiting for this file any more.")
        if body.decision == "confirm":
            v = store.version(body.version_id or "")
            if v["document_id"] != did or v["kind"] != "masked":
                raise StoreError("Confirm a masked version of this file.")
            if not (v["report"] or {}).get("leak_check", {}).get("passed"):
                raise StoreError("This version failed its leak check; it can't be sent to Claude.")
            r.update(state="confirmed", version_id=v["id"])
        elif body.decision == "cancel":
            r["state"] = "cancelled"
        else:
            raise StoreError("Unknown decision.")
        return {"state": r["state"]}

    @app.get("/api/versions/{vid}/render")
    async def render_version(vid: str):
        from .render import entities_in, flatten, render

        v, data = store.read_version(vid)
        doc = store.document(v["document_id"])
        ents = store.entities(v["project_id"])
        real = v["kind"] in ("original", "unmasked")
        pairs = sorted(((e["value"], e["token"]) for e in ents if not e["part"]), key=lambda x: -len(x[0])) if real else None
        r = await _run(render, data, v["filename"], pairs, {e["token"] for e in ents})
        siblings = [{"id": x["id"], "no": x["no"], "kind": x["kind"], "kind_label": x["kind_label"], "filename": x["filename"],
                     "note": x["note"] or "", "created": x["created"],
                     "masked": (x["report"] or {}).get("total") if x["kind"] == "masked" else None}
                    for x in doc["versions"]]
        return {**r, "version": {k: v[k] for k in ("id", "no", "kind", "filename", "parent_id", "project_id", "document_id")},
                "kind_label": KINDS.get(v["kind"], v["kind"]), "real_values": real, "document": doc["name"], "siblings": siblings,
                "entities": entities_in(flatten(r), ents), "report": v["report"],
                "review": (app.state.reviews.get(v["document_id"]) or {}).get("state") == "pending"}

    @app.delete("/api/documents/{did}")
    def delete_document(did: str, permanent: bool = False):
        store.delete_document(did, permanent)
        return {"ok": True}

    @app.post("/api/documents/{did}/restore")
    def restore_document(did: str):
        store.restore_document(did)
        return {"ok": True}

    @app.delete("/api/versions/{vid}")
    def delete_version(vid: str, permanent: bool = False):
        store.delete_version(vid, permanent)
        return {"ok": True}

    @app.post("/api/versions/{vid}/restore")
    def restore_version(vid: str):
        store.restore_version(vid)
        return {"ok": True}

    # ------------------------------------------------------------------ project tools
    @app.get("/api/projects/{pid}/trash")
    def trash(pid: str):
        return store.trash(pid)

    @app.get("/api/projects/{pid}/history")
    def history(pid: str):
        return store.history(pid)

    @app.get("/api/activity")
    def activity(limit: int = 300, action: str = "", status: str = ""):
        """Requests made by Claude integrations through /api/v1, newest first, with links to their file versions."""
        sql = "SELECT * FROM api_log WHERE 1=1"
        args: list = []
        if action:
            sql += " AND action=?"
            args.append(action)
        if status:
            sql += " AND status=?"
            args.append(status)
        rows = store._q(sql + " ORDER BY id DESC LIMIT ?", (*args, max(1, min(limit, 2000))))
        vids = {r[k] for r in rows for k in ("source_vid", "result_vid") if r[k]}
        vers = {}
        if vids:
            q = ",".join("?" * len(vids))
            vers = {v["id"]: v for v in store._q(f"SELECT id, kind, filename, deleted_at FROM versions WHERE id IN ({q})", tuple(vids))}
        pnames = {p["id"]: p["name"] for p in store.projects()}
        for r in rows:
            r["detail"] = json.loads(r["detail"] or "{}")
            r["project"] = pnames.get(r["project_id"])
            for k in ("source_vid", "result_vid"):
                v = vers.get(r[k])
                r[k.replace("_vid", "")] = ({"id": v["id"], "kind": v["kind"], "filename": v["filename"],
                                             "deleted": bool(v["deleted_at"])} if v else None)
        counts = {r["status"]: r["n"] for r in store._q("SELECT status, COUNT(*) n FROM api_log GROUP BY status")}
        return {"items": rows, "counts": counts}

    @app.get("/api/projects/{pid}/dictionary")
    def get_dictionary(pid: str):
        return store.project(pid)["dictionary"]

    @app.put("/api/projects/{pid}/dictionary")
    def put_dictionary(pid: str, d: DictIn):
        return store.set_dictionary(pid, d.deny, d.allow)

    @app.get("/api/projects/{pid}/entities")
    def entities(pid: str):
        return store.entities(pid)

    @app.post("/api/projects/{pid}/share")
    def share(pid: str, s: ShareIn):
        if not s.version_ids:
            raise StoreError("Select at least one masked file to share.")
        name, data = store.share_package(pid, s.version_ids)
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    @app.post("/api/versions/{vid}/open")
    def open_in_app(vid: str, view: str = "file"):
        """Open a stored file in its app on this computer (Word, Excel, PowerPoint…), so the full layout and design
        show; the web preview is text only. The copy goes to the results folder, which AI sessions never read."""
        from .api_v1 import _slug, _unique, _write_private

        v, name, data = store.view_file(vid, view)
        out_dir = Path(app.state.workspace["results"]) / _slug(store.project(v["project_id"])["name"])
        target = out_dir / name
        if not (target.exists() and target.read_bytes() == data):  # reuse an identical copy; never overwrite another
            target = _unique(target)
            _write_private(target, data)
        system = platform.system()
        try:
            if system == "Windows":
                os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["open" if system == "Darwin" else "xdg-open", str(target)])
        except OSError as e:
            raise StoreError(f"Could not open the file: {e}") from e
        store._event(v["project_id"], "opened", f"{name} (v{v['no']}, {v['kind']}{', with real values' if view == 'both' else ''})")
        return {"ok": True}

    @app.post("/api/documents/{did}/edit-in-claude")
    def edit_in_claude(did: str):
        """Open the Claude app installed on this computer, with this document's current masked copy attached.
        Claude uses whatever model is selected there. The copy is named "<name>_masked_<document id>", so the file
        Claude returns is filed under this same document when it is unmasked."""
        from .api_v1 import _slug, _write_private

        name, data = store.editable_copy(did)
        doc = store.document(did)
        target = Path(app.state.workspace["masked"]) / _slug(store.project(doc["project_id"])["name"]) / did / name
        _write_private(target, data)
        _open_in_claude(target)
        store._event(doc["project_id"], "edit_in_claude", f"{doc['name']}: opened in the Claude app as {name}")
        return {"ok": True, "document_id": did, "file": name, "path": str(target)}

    @app.post("/api/projects/{pid}/reveal")
    def reveal(pid: str):
        d = store.pdir(pid)
        if not d.exists():
            raise StoreError("Project folder not found.")
        system = platform.system()
        cmd = ["open", str(d)] if system == "Darwin" else ["explorer", str(d)] if system == "Windows" else ["xdg-open", str(d)]
        try:
            subprocess.Popen(cmd)
        except OSError as e:
            raise StoreError(f"Could not open the folder: {e}") from e
        return {"ok": True, "path": str(d)}

    return app


def claude_app() -> Path | None:
    """Where the Claude desktop app is installed on this computer, or None (the page then offers Claude on the web)."""
    system = platform.system()
    if system == "Darwin":
        for d in (Path("/Applications"), Path.home() / "Applications"):
            if (d / "Claude.app").exists():
                return d / "Claude.app"
        try:  # installed somewhere else: ask Spotlight by bundle id
            r = subprocess.run(["mdfind", "kMDItemCFBundleIdentifier == 'com.anthropic.claudefordesktop'"],
                               capture_output=True, text=True, timeout=3)
            first = next((ln for ln in r.stdout.splitlines() if ln.endswith(".app")), None)
            return Path(first) if first else None
        except (OSError, subprocess.SubprocessError):
            return None
    if system == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", ""))
        return next((p for p in (base / "AnthropicClaude" / "claude.exe", base / "Programs" / "Claude" / "Claude.exe")
                     if p.exists()), None)
    return None


def _open_in_claude(path: Path) -> None:
    """Hand a file to the installed Claude desktop app, which opens with it attached."""
    system = platform.system()
    app = claude_app()
    try:
        if not app:
            raise StoreError("The Claude app is not installed. Use Claude on the web instead, or install the app from claude.ai/download.")
        if system == "Darwin":
            r = subprocess.run(["open", "-a", str(app), str(path)], capture_output=True, timeout=20)
            if r.returncode != 0:
                raise StoreError("The Claude app could not be opened. Use Claude on the web instead.")
        elif system == "Windows":
            subprocess.Popen([str(app), str(path)])
        else:
            raise StoreError("Opening the Claude app is supported on Mac and Windows.")
    except (OSError, subprocess.SubprocessError) as e:
        raise StoreError(f"Could not open the Claude app: {e}") from e


async def _run(fn, *args):
    from starlette.concurrency import run_in_threadpool

    try:
        return await run_in_threadpool(fn, *args)
    except (StoreError, ValueError):
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Unexpected error: {e}") from e
