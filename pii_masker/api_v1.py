"""Local automation API for Claude integrations (plugin hooks, MCP tools, scripts).

Rule: real PII never leaves this computer and never comes back to the caller.
  * /mask      reads a local file, masks it, writes the masked copy into the *masked workspace*
               (the only folder Claude should read) and returns paths + counts. Never real values.
  * /unmask    takes Claude's result (with placeholders), restores real values and writes the file to the
               *results* folder. Returns the path + counts only, never the content.
  * /check     tells a hook whether a path must be masked before Claude may read it.
  * /health    status and workspace locations.

Auth: `Authorization: Bearer <key>` or `X-API-Key: <key>`. The key is created on first start in
<data>/api_key (mode 600). The server only listens on 127.0.0.1 and checks the Host header.
Fail closed: any error, unsupported file or failed leak check returns an error and writes nothing Claude can read.
"""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

import asyncio
import json
import time

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from . import tokens as tk
from . import __version__
from .archive import expand
from .formats import SUPPORTED, handler_for
from .store import Store, StoreError, doc_id_in_name

PREFIX = "/api/v1"
DEFAULT_PROJECT = "Claude workspace"
TEXT_VIEW_EXTS = {".xlsx", ".xlsm", ".docx", ".docm", ".pptx", ".pptm", ".pdf"}
MAX_BYTES = int(os.environ.get("PII_MASKER_MAX_MB", "200")) * 1024 * 1024

# Read policy shared with the Claude plugin hooks (also written to the connection file).
# Office/PDF/CSV-like files are masked wherever they are; plain-text types (.md, .json, .txt ...) are common in code,
# so they are masked only inside protected folders.
ALWAYS_EXTS = sorted({".xlsx", ".xlsm", ".docx", ".docm", ".pptx", ".pptm", ".pdf", ".csv", ".tsv", ".eml", ".rtf", ".zip"})
TEXT_EXTS = sorted(set(SUPPORTED) - set(ALWAYS_EXTS))


def protected_dirs() -> list[str]:
    env = os.environ.get("PII_MASKER_PROTECTED_DIRS")
    dirs = env.split(os.pathsep) if env else ["~/Downloads", "~/Documents", "~/Desktop"]
    return [str(Path(d).expanduser().resolve()) for d in dirs if d.strip()]


def classify(path: Path, masked_root: Path, results_root: Path, data_dir: Path, protected: list[str]) -> tuple[str, str]:
    """-> (action, reason). action: allow | mask | deny."""
    if _inside(path, data_dir):
        return "deny", "The app's private data folder (vault) is never readable by AI."
    if _inside(path, results_root):
        return "deny", "This folder holds unmasked results with real PII; it is never readable by AI."
    if _inside(path, masked_root):
        return "allow", "Masked workspace."
    ext = path.suffix.lower()
    if ext in ALWAYS_EXTS:
        return "mask", f"{ext} files are always masked before AI reads them."
    if ext in TEXT_EXTS and any(_inside(path, Path(d)) for d in protected):
        return "mask", f"{ext} file inside a protected folder."
    return "allow", "Not a sensitive file type for this location."


def load_or_create_key(data_dir: Path) -> str:
    p = Path(data_dir) / "api_key"
    if p.exists():
        key = p.read_text().strip()
        if len(key) >= 32:
            return key
    p.parent.mkdir(parents=True, exist_ok=True)
    key = "pmk_" + secrets.token_urlsafe(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key)
    return key


def workspace_root(data_dir: Path) -> Path:
    return Path(os.environ.get("PII_MASKER_WORKSPACE") or (Path(data_dir).resolve().parent / "workspace")).resolve()


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")[:60] or "project"


def _inside(p: Path, root: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(1, 10000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    raise StoreError("Too many files with the same name.")


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _safe_warnings(ws: list[str] | None) -> list[str]:
    """Warnings can name embedded files ("Ravi_Kumar.xlsx"); return generic text only."""
    out = []
    for w in ws or []:
        if w.startswith(("Scanned PDF: text was read", "RapidOCR is less accurate")) or re.fullmatch(
                r"\d+ line\(s\) were read with low confidence; values on them may be misspelled\.", w):
            out.append(w)  # built only from counts and the engine name
        elif "image" in w:
            out.append("Images were removed or replaced (they can contain PII).")
        elif "Embedded" in w:
            out.append("An embedded file or object was removed (it could not be checked for PII).")
        elif "could not be located" in w:
            out.append("Some values could not be located on the PDF layout; the leak check covers the result.")
        else:
            out.append("A part of the file needed special handling; see the report in the app.")
    return sorted(set(out))


def _safe_mask_report(r: dict | None) -> dict:
    r = r or {}
    lc = r.get("leak_check") or {}
    return {"values_masked": r.get("total", 0), "unique_values": r.get("unique", 0), "by_type": r.get("by_type", {}),
            "leak_check_passed": bool(lc.get("passed")), "leaked_value_count": len(lc.get("values_found") or []),
            "seconds": r.get("seconds"), "warnings": _safe_warnings(r.get("warnings"))}


class MaskIn(BaseModel):
    path: str
    project: str | None = None
    text_view: bool = True
    # The user checks the masked file in the app first; nothing is written for Claude until they confirm.
    review: bool = False


class WaitIn(BaseModel):
    timeout: float = 50


class UnmaskIn(BaseModel):
    path: str
    project: str | None = None
    document_id: str | None = None
    output_dir: str | None = None  # must be inside the results folder


class CheckIn(BaseModel):
    path: str


class EventIn(BaseModel):
    action: str  # blocked | allowed | error
    path: str | None = None
    reason: str = ""


def register(app: FastAPI, store: Store, data_dir: Path, run) -> None:
    data_dir = Path(data_dir).resolve()
    ws = workspace_root(data_dir)
    masked_root, results_root = ws / "masked", ws / "results"
    for d in (masked_root, results_root, masked_root / "output"):
        d.mkdir(parents=True, exist_ok=True)
    for d in (results_root, data_dir):  # ripgrep (Claude's Grep/Glob) skips folders with an ignore-all .ignore file
        ig = d / ".ignore"
        if not ig.exists():
            ig.write_text("# PII Masker: real PII lives here; keep it out of code search tools.\n*\n")
    app.state.api_key = load_or_create_key(data_dir)
    app.state.workspace = {"masked": str(masked_root), "results": str(results_root)}
    protected = protected_dirs()
    app.state.policy = {"always_mask": ALWAYS_EXTS, "mask_in_protected": TEXT_EXTS, "protected_dirs": protected,
                        "deny_dirs": [str(results_root), str(data_dir)], "masked_dir": str(masked_root)}
    store._x("""CREATE TABLE IF NOT EXISTS api_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, client TEXT, tool TEXT, session TEXT, action TEXT, path TEXT,
        status TEXT, project_id TEXT, document_id TEXT, source_vid TEXT, result_vid TEXT, detail TEXT, ms INTEGER)""")

    def who(req: Request) -> dict:
        h = req.headers
        return {"client": (h.get("x-client") or h.get("user-agent") or "api")[:60], "tool": (h.get("x-tool") or "")[:60],
                "session": (h.get("x-session") or "")[:80]}

    def log(req: Request, action: str, path: str | None, status: str, t0: float, project_id=None, document_id=None,
            source_vid=None, result_vid=None, detail: dict | None = None) -> None:
        w = who(req)
        store._x("INSERT INTO api_log(ts, client, tool, session, action, path, status, project_id, document_id, source_vid, "
                 "result_vid, detail, ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (time.time(), w["client"], w["tool"], w["session"], action, path, status, project_id, document_id,
                  source_vid, result_vid, json.dumps(detail or {}), int((time.perf_counter() - t0) * 1000)))

    app.state.api_log = log

    def project_for(ref: str | None) -> dict:
        ref = (ref or "").strip() or DEFAULT_PROJECT
        projects = store.projects()
        for p in projects:
            if p["id"] == ref:
                return p
        for p in projects:
            if p["name"].casefold() == ref.casefold():
                return p
        return store.create_project(ref, "Created by the Claude integration API")

    def local_file(raw: str) -> Path:
        if not raw or "\x00" in raw:
            raise HTTPException(400, "A file path is required.")
        p = Path(raw).expanduser()
        if not p.is_absolute():
            raise HTTPException(400, "Use an absolute file path.")
        p = p.resolve()
        if not p.is_file():
            raise HTTPException(404, "File not found.")
        if _inside(p, data_dir):
            raise HTTPException(403, "Files inside the app's private data folder cannot be used.")
        if p.stat().st_size > MAX_BYTES:
            raise HTTPException(413, f"File is larger than {MAX_BYTES // (1024 * 1024)} MB.")
        return p

    def ext_ok(p: Path) -> bool:
        return p.suffix.lower() in SUPPORTED or p.suffix.lower() == ".zip"

    def mask_one(pid: str, proj_slug: str, name: str, data: bytes, text_view: bool, review_base: str | None = None) -> dict:
        # Every request is a new document with its own ID, even for a file masked before: results never get filed
        # under an earlier (or trashed) document. The project's vault still gives the same value the same placeholder.
        doc = store.add_original(pid, name, data)
        m = [v for v in doc["versions"] if v["kind"] == "masked"][-1]
        rep = _safe_mask_report(m["report"])
        base = {"name": m["filename"], "document_id": m["document_id"], "version_id": m["id"], "report": rep}
        if review_base is not None:
            # held back: the user checks (and fixes) the masking in the app; Claude gets the file only after they confirm
            app.state.reviews[m["document_id"]] = {"pid": pid, "slug": proj_slug, "name": name, "text_view": text_view,
                                                   "state": "pending", "version_id": None, "created": time.time()}
            return {**base, "status": "awaiting_review", "review_url": f"{review_base}review/{m['document_id']}"}
        return deliver(pid, proj_slug, name, m, text_view)

    def deliver(pid: str, proj_slug: str, name: str, m: dict, text_view: bool) -> dict:
        """Write a masked version where Claude can read it (fails closed if its leak check did not pass)."""
        rep = _safe_mask_report(m["report"])
        base = {"name": m["filename"], "document_id": m["document_id"], "version_id": m["id"], "report": rep}
        if not rep["leak_check_passed"]:
            # fail closed: nothing is written where Claude can read it
            return {**base, "status": "blocked", "error": "Leak check failed: masked copy still contains PII. Review it in the app."}
        _, masked_bytes = store.read_version(m["id"])
        out_dir = masked_root / proj_slug / m["document_id"]
        out = out_dir / m["filename"]
        _write_private(out, masked_bytes)
        text_path = None
        text = handler_for(m["filename"]).extract_text(masked_bytes)
        # What each placeholder stands for (its type only, never its value): placeholders carry no type themselves.
        types = {e["token"]: e["type"] for e in store.entities(pid)}
        legend = [{"placeholder": t, "type": tk.TYPES.get(types.get(t, ""), "Personal data")}
                  for t in tk.find_all(text, set(types))][:500]
        if text_view and Path(m["filename"]).suffix.lower() in TEXT_VIEW_EXTS:
            text_path = out_dir / (m["filename"] + ".md")
            key = "\n".join(f"- {x['placeholder']}: {x['type']}" for x in legend)
            _write_private(text_path, (f"<!-- Masked copy of a {Path(name).suffix} file. Placeholders (a type such as PER_ or EML_, then "
                                       f"random letters and digits; their length varies) stand for real values; keep them exactly "
                                       f"as written, same upper/lower case. -->\n"
                                       f"<!-- Placeholders in this file:\n{key}\n-->\n\n" + text).encode("utf-8"))
        return {**base, "status": "masked", "masked_filename": m["filename"], "masked_path": str(out),
                "text_path": str(text_path) if text_path else None, "placeholders": legend}

    @app.get(PREFIX + "/health")
    def health():
        from .detect import engine

        model = ("ready" if engine._NLP is not None else "unavailable" if engine._NLP_FAILED else "loading")
        return {"ok": True, "version": __version__, "detector": model, "supported": SUPPORTED + [".zip"],
                "workspace": app.state.workspace, "default_project": DEFAULT_PROJECT, "policy": app.state.policy}

    @app.post(PREFIX + "/check")
    def check(c: CheckIn, request: Request):
        t0 = time.perf_counter()
        p = Path(c.path).expanduser()
        if not p.is_absolute():
            raise HTTPException(400, "Use an absolute file path.")
        p = p.resolve()
        action, reason = classify(p, masked_root, results_root, data_dir, protected)
        if action == "deny":
            log(request, "check", str(p), "blocked", t0, detail={"reason": reason})
        return {"path": str(p), "extension": p.suffix.lower(), "action": action, "reason": reason,
                "is_masked_copy": _inside(p, masked_root), "holds_real_pii": action == "deny"}

    @app.post(PREFIX + "/events")
    def event(e: EventIn, request: Request):
        """Hooks report decisions they made locally (e.g. a blocked shell command) so they show in Activity."""
        log(request, "hook", e.path, e.action[:20], time.perf_counter(), detail={"reason": e.reason[:500]})
        return {"ok": True}

    @app.post(PREFIX + "/mask")
    async def mask(body: MaskIn, request: Request):
        t0 = time.perf_counter()
        try:
            return await _mask(body, request, t0)
        except HTTPException as e:
            log(request, "mask", body.path, "failed", t0, detail={"error": e.detail if isinstance(e.detail, str)
                                                                   else e.detail.get("message")})
            raise

    async def _mask(body: MaskIn, request: Request, t0: float):
        p = local_file(body.path)
        if _inside(p, masked_root):
            return {"status": "already_masked", "masked_path": str(p), "items": []}
        if _inside(p, results_root):
            raise HTTPException(403, "This file holds unmasked results; it must not be sent to Claude.")
        if not ext_ok(p):
            raise HTTPException(415, f"Unsupported file type ({p.suffix or 'no extension'}).")
        proj = project_for(body.project)
        slug = _slug(proj["name"])
        data = p.read_bytes()
        files, failed = await run(expand, p.name, data)
        safe_name = lambda n: store.mask_name(proj["id"], n)  # noqa: E731  (original names can contain PII)
        items = [{"name": await run(safe_name, f["name"]), "status": "failed", "error": f["error"]} for f in failed]
        for f in files:
            try:
                items.append(await run(mask_one, proj["id"], slug, f["name"], f["data"], body.text_view,
                                       str(request.base_url) if body.review else None))
            except (StoreError, ValueError) as e:
                items.append({"name": await run(safe_name, f["name"]), "status": "failed", "error": str(e)})
        ok = [i for i in items if i["status"] in ("masked", "awaiting_review")]
        status = "masked" if ok and len(ok) == len(items) else "partial" if ok else "failed"
        if body.review and status == "masked":
            status = "awaiting_review"
        for it in items:
            if it["status"] == "failed" and status != "failed":
                log(request, "mask", f"{p} :: {it['name']}", "failed", t0, proj["id"], detail={"error": it.get("error")})
            elif it["status"] != "failed":
                src = store.version(it["version_id"])["parent_id"] if it.get("version_id") else None
                log(request, "mask", str(p) if len(items) == 1 else f"{p} :: {it['name']}", it["status"], t0, proj["id"],
                    it.get("document_id"), src, it.get("version_id"),
                    {"values_masked": it["report"]["values_masked"], "by_type": it["report"]["by_type"],
                     "text_view": bool(it.get("text_path"))})
        resp = {"status": status, "project": {"id": proj["id"], "name": proj["name"]}, "items": items}
        if len(items) == 1 and ok:  # convenience for the common single-file case
            resp.update({k: ok[0][k] for k in ("masked_path", "text_path", "document_id", "version_id", "report", "placeholders",
                                                "review_url") if k in ok[0]})
        if status == "awaiting_review":
            resp["next"] = ("The masked file is waiting for the user's review. Open review_url in the built-in browser for the "
                            "user (do not screenshot or read that page: it shows real values), then call wait_for_review with "
                            "each document_id. You get the masked file only after the user confirms.")
        if status == "failed":
            raise HTTPException(422, {"message": "Nothing could be masked; nothing was written.", **resp})
        return resp

    @app.post(PREFIX + "/review/{did}/wait")
    async def wait_for_review(did: str, body: WaitIn, request: Request):
        """Waits (up to `timeout` seconds) for the user to confirm or cancel the review of a masked document.
        Confirmed: the version the user confirmed is written to the masked workspace and returned like /mask."""
        t0 = time.perf_counter()
        r = app.state.reviews.get(did)
        if not r:
            raise HTTPException(404, "No review is waiting for this document.")
        end = time.monotonic() + max(1.0, min(body.timeout, 120.0))
        while r["state"] == "pending" and time.monotonic() < end:
            await asyncio.sleep(0.4)
        if r["state"] == "pending":
            return {"status": "awaiting_review", "document_id": did, "review_url": f"{request.base_url}review/{did}",
                    "next": "Still waiting for the user. Call wait_for_review again; do not read or open the review page."}
        app.state.reviews.pop(did, None)
        if r["state"] == "cancelled":
            log(request, "review", did, "cancelled", t0, r["pid"], did)
            return {"status": "cancelled", "document_id": did,
                    "next": "The user cancelled. Do not work on this file; ask the user what they want to do."}
        m = store.version(r["version_id"])
        out = await run(deliver, r["pid"], r["slug"], r["name"], m, r["text_view"])
        log(request, "review", did, "confirmed", t0, r["pid"], did, None, m["id"],
            {"values_masked": out["report"]["values_masked"]})
        return {**out, "status": "masked" if out["status"] == "masked" else out["status"], "reviewed": True}

    @app.post(PREFIX + "/unmask")
    async def unmask(body: UnmaskIn, request: Request):
        t0 = time.perf_counter()
        try:
            return await _unmask(body, request, t0)
        except (HTTPException, StoreError) as e:
            log(request, "unmask", body.path, "failed", t0, detail={"error": getattr(e, "detail", None) or str(e)})
            raise

    async def _unmask(body: UnmaskIn, request: Request, t0: float):
        p = local_file(body.path)
        if p.suffix.lower() not in SUPPORTED:
            raise HTTPException(415, f"Unsupported file type ({p.suffix or 'no extension'}).")
        proj = project_for(body.project)
        out_dir = Path(body.output_dir).expanduser().resolve() if body.output_dir else results_root / _slug(proj["name"])
        if not _inside(out_dir, results_root):
            # anywhere else an AI session could read the real values back
            raise HTTPException(400, "Unmasked files can only be written inside the results folder.")
        doc_id = body.document_id
        if not doc_id:  # the document ID in the file name ("..._masked_<id>.docx"), when it is one of this project's
            tagged = doc_id_in_name(p.name)
            if tagged and any(d["id"] == tagged for d in store.documents(proj["id"])):
                doc_id = tagged
        if not doc_id:  # attach to the file it came from when the name matches a masked copy
            stem = re.sub(r"[\s_\-()]+", "", p.stem.casefold())
            for d in store.documents(proj["id"]):
                for v in d["versions"]:
                    ms = re.sub(r"[\s_\-()]+", "", Path(v["filename"]).stem.casefold())
                    if v["kind"] == "masked" and (stem == ms or stem.startswith(ms)):
                        doc_id = d["id"]
                        break
                if doc_id:
                    break
        doc = await run(store.add_ai_result, proj["id"], p.name, p.read_bytes(), doc_id)
        un = [v for v in doc["versions"] if v["kind"] == "unmasked"][-1]
        _, real = store.read_version(un["id"])
        out = _unique(out_dir / un["filename"])
        _write_private(out, real)
        r = un["report"] or {}
        log(request, "unmask", str(p), "unmasked", t0, proj["id"], doc["id"], un["parent_id"], un["id"],
            {"placeholders_found": r.get("found", 0), "restored": r.get("resolved", 0),
             "unknown": len(r.get("unknown") or []), "output": str(out)})
        # the restored file name may contain real values: only reveal it when nothing in the name was a placeholder
        name_has_pii = await run(store.unmask_name, proj["id"], p.name) != p.name
        return {"status": "unmasked", "project": {"id": proj["id"], "name": proj["name"]}, "document_id": doc["id"],
                "results_dir": str(out_dir),
                "unmasked_path": None if name_has_pii else str(out),
                "file_name_withheld": name_has_pii, "placeholders_found": r.get("found", 0), "restored": r.get("resolved", 0),
                "auto_repaired": len(r.get("repaired") or []), "unknown_placeholders": r.get("unknown") or [],
                "restore_rate": r.get("accuracy"),
                "note": "Real values were written only to unmasked_path. Do not open or read that file in an AI session."}
