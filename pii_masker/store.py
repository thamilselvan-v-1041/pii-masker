"""Local project store: projects, documents, versions (history), trash, sharing.

Layout (everything inside the data folder, default ./data):
    data/pii_masker.db                         index (SQLite)
    data/projects/<project>/vault.bin          encrypted token <-> PII map
    data/projects/<project>/files/<doc>/v3-masked.xlsx
    data/projects/<project>/files/<doc>/v1-original.xlsx.enc   (files containing real PII are encrypted)
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
import zipfile
from pathlib import Path

from cryptography.fernet import Fernet

from . import keystore
from .detect import Detector, Settings
from .formats import SUPPORTED, handler_for
from .masker import MaskTransformer, Unit, UnmaskTransformer, apply_replacements
from .pipeline import mask_file, unmask_file
from .vault import Vault, value_key

KINDS = {
    "original": "Original (real PII)",
    "masked": "Masked (safe for AI)",
    "ai_result": "AI result (masked)",
    "unmasked": "Unmasked result (real PII)",
}
PII_KINDS = {"original", "unmasked"}  # stored encrypted, never shared

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '', created REAL, updated REAL, deleted_at REAL,
  settings TEXT DEFAULT '{}', dictionary TEXT DEFAULT '{"deny": [], "allow": []}');
CREATE TABLE IF NOT EXISTS documents(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL, ext TEXT, origin TEXT, created REAL, updated REAL,
  deleted_at REAL);
CREATE TABLE IF NOT EXISTS versions(
  id TEXT PRIMARY KEY, document_id TEXT NOT NULL, project_id TEXT NOT NULL, no INTEGER, kind TEXT, filename TEXT,
  path TEXT, size INTEGER, sha256 TEXT, encrypted INTEGER, created REAL, parent_id TEXT, report TEXT, note TEXT,
  deleted_at REAL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, ts REAL, action TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_doc_project ON documents(project_id);
CREATE INDEX IF NOT EXISTS ix_ver_doc ON versions(document_id);
"""


def _id() -> str:
    return uuid.uuid4().hex[:12]


# "<name>_masked_<document id>.docx" and "<name>_unmasked_<document id>.docx": every file says which document it belongs to.
DOC_TAG_RE = re.compile(r"_(?:un)?masked_([0-9a-f]{12})(?![0-9a-f])")


def doc_id_in_name(filename: str) -> str | None:
    """The document ID a masked (or AI-made) file name carries, if any; the last one wins."""
    found = DOC_TAG_RE.findall(Path(filename).stem)
    return found[-1] if found else None


def _base_stem(stem: str) -> str:
    """The name without "_masked", "_masked_<id>", "_unmasked_<id>" tags (wherever an AI kept them)."""
    stem = re.sub(r"_(?:un)?masked(?:_[0-9a-f]{12})?(?![0-9a-z])", "", stem)
    return stem.strip("_") or "file"


def _safe_name(name: str) -> str:
    name = os.path.basename(name or "file")
    name = re.sub(r"[^\w.\- ()\[\]]+", "_", name).strip() or "file"
    return name[:150]


class StoreError(Exception):
    pass


class Store:
    def __init__(self, data_dir: str | Path):
        self.dir = Path(data_dir).resolve()
        (self.dir / "projects").mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.db_path = self.dir / "pii_masker.db"
        self._lock = threading.RLock()
        self._vaults: dict[str, Vault] = {}
        with self._db() as c:
            c.executescript(SCHEMA)

    # ------------------------------------------------------------------ infra
    def _db(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    def _q(self, sql: str, args=()) -> list[dict]:
        with self._db() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def _x(self, sql: str, args=()) -> None:
        with self._lock, self._db() as c:
            c.execute(sql, args)

    def _event(self, pid: str, action: str, detail: str = "") -> None:
        self._x("INSERT INTO events(project_id, ts, action, detail) VALUES (?,?,?,?)", (pid, time.time(), action, detail))

    def pdir(self, pid: str) -> Path:
        return self.dir / "projects" / pid

    def _fernet(self, pid: str) -> Fernet:
        return Fernet(keystore.get_or_create_key(self.dir, pid))

    def vault(self, pid: str) -> Vault:
        with self._lock:
            if pid not in self._vaults:
                self._vaults[pid] = Vault(self.pdir(pid) / "vault.bin", keystore.get_or_create_key(self.dir, pid))
            return self._vaults[pid]

    # ------------------------------------------------------------------ projects
    def create_project(self, name: str, description: str = "") -> dict:
        name = (name or "").strip()
        if not name:
            raise StoreError("Project name is required.")
        pid = _id()
        self.pdir(pid).mkdir(parents=True, exist_ok=True)
        (self.pdir(pid) / "files").mkdir(exist_ok=True)
        now = time.time()
        self._x("INSERT INTO projects(id, name, description, created, updated) VALUES (?,?,?,?,?)", (pid, name, description, now, now))
        self.vault(pid).save()
        self._event(pid, "project.created", name)
        return self.project(pid)

    def projects(self, deleted: bool = False) -> list[dict]:
        rows = self._q(
            f"SELECT * FROM projects WHERE deleted_at IS {'NOT' if deleted else ''} NULL ORDER BY updated DESC")
        for r in rows:
            r["settings"] = json.loads(r["settings"] or "{}")
            r["dictionary"] = json.loads(r["dictionary"] or "{}")
            r["documents"] = self._q("SELECT COUNT(*) n FROM documents WHERE project_id=? AND deleted_at IS NULL", (r["id"],))[0]["n"]
        return rows

    def project(self, pid: str) -> dict:
        rows = self._q("SELECT * FROM projects WHERE id=?", (pid,))
        if not rows:
            raise StoreError("Project not found.")
        r = rows[0]
        r["settings"] = json.loads(r["settings"] or "{}")
        r["dictionary"] = json.loads(r["dictionary"] or "{}")
        return r

    def update_project(self, pid: str, name: str | None = None, description: str | None = None, settings: dict | None = None) -> dict:
        p = self.project(pid)
        if name is not None and name.strip():
            self._x("UPDATE projects SET name=?, updated=? WHERE id=?", (name.strip(), time.time(), pid))
            self._event(pid, "project.renamed", f"{p['name']} -> {name.strip()}")
        if description is not None:
            self._x("UPDATE projects SET description=?, updated=? WHERE id=?", (description, time.time(), pid))
        if settings is not None:
            s = {**p["settings"], **{k: bool(v) for k, v in settings.items() if k in ("strip_images", "mask_locations")}}
            self._x("UPDATE projects SET settings=?, updated=? WHERE id=?", (json.dumps(s), time.time(), pid))
            self._event(pid, "project.settings", json.dumps(s))
        return self.project(pid)

    def delete_project(self, pid: str, permanent: bool = False) -> None:
        self.project(pid)
        if not permanent:
            self._x("UPDATE projects SET deleted_at=? WHERE id=?", (time.time(), pid))
            self._event(pid, "project.trashed")
            return
        with self._lock:
            self._vaults.pop(pid, None)
            d = self.pdir(pid)
            if d.exists():
                for f in d.rglob("*"):
                    if f.is_file():
                        _shred(f)
                shutil.rmtree(d, ignore_errors=True)
            keystore.delete_key(self.dir, pid)
            for t in ("versions", "documents", "events"):
                self._x(f"DELETE FROM {t} WHERE project_id=?", (pid,))
            self._x("DELETE FROM projects WHERE id=?", (pid,))

    def restore_project(self, pid: str) -> dict:
        self._x("UPDATE projects SET deleted_at=NULL, updated=? WHERE id=?", (time.time(), pid))
        self._event(pid, "project.restored")
        return self.project(pid)

    # ------------------------------------------------------------------ dictionary
    def set_dictionary(self, pid: str, deny: list[dict], allow: list[str]) -> dict:
        self.project(pid)
        deny = [{"term": d["term"].strip(), "type": (d.get("type") or "CUS").upper()} for d in deny if d.get("term", "").strip()]
        allow = sorted({a.strip() for a in allow if a.strip()})
        v = self.vault(pid)
        for a in allow:
            v.remove_value(a)
        v.save()
        self._x("UPDATE projects SET dictionary=?, updated=? WHERE id=?", (json.dumps({"deny": deny, "allow": allow}), time.time(), pid))
        self._event(pid, "dictionary.updated", f"{len(deny)} always-mask, {len(allow)} never-mask")
        return self.project(pid)["dictionary"]

    def entities(self, pid: str) -> list[dict]:
        v = self.vault(pid)
        return sorted(({"token": t, "type": e["t"], "value": e["v"], "part": t in v.parts, "retired": bool(e.get("x"))}
                       for t, e in v.entries() if not e.get("m")),
                      key=lambda x: (x["type"], x["value"].casefold()))

    def refresh_masking(self, pid: str) -> dict:
        """Bring an older project up to the current rules.

        1. Values the current rules no longer treat as PII (product and brand names such as "Zoho Cliq",
           words on the project's never-mask list) are retired: no longer masked, but their placeholders
           still unmask in AI results made earlier.
        2. Every document with an original is masked again, as a new version (earlier versions are kept).
        Values on the project's always-mask list are never retired.
        """
        from .detect.public import BRANDS, PRODUCTS, is_public

        v = self.vault(pid)
        st, deny, allow = self._settings(pid)
        keep = {value_key(t) for t, _ in deny}
        never = {value_key(a) for a in allow}
        retired = 0
        for token, e in list(v.active()):
            key = value_key(e["v"])
            if key in keep:
                continue
            low = e["v"].strip().casefold()
            part_word = token in v.parts and (low in BRANDS or low in PRODUCTS)
            if key in never or part_word or (e["t"] in ("PER", "ORG", "LOC") and is_public(e["v"])):
                v.retire(token)
                retired += 1
        v.save()
        remasked, failed = 0, []
        for d in self.documents(pid):
            if not any(x["kind"] == "original" for x in d["versions"]):
                continue
            try:
                self.mask(d["id"], why="updated to the current rules")
                remasked += 1
            except Exception as ex:  # noqa: BLE001 - one bad file must not stop the rest
                failed.append(f"{d['name']}: {ex}")
        self._event(pid, "project.refreshed", f"{retired} values no longer masked, {remasked} files masked again"
                                              + (f", {len(failed)} failed" if failed else ""))
        return {"retired": retired, "remasked": remasked, "failed": failed}

    def keep_unmasked(self, did: str, tokens: list[str]) -> dict:
        """The user chose values that should stay as real text (the AI will see them).

        Each value goes on the project's never-mask list and its placeholder is retired (kept, so AI results
        made earlier still unmask). A full name also frees its name parts ("Ravi", "Kumar") unless another
        masked name still uses them. Then the document is masked again; the new masked version is returned.
        """
        doc = self.document(did)
        pid = doc["project_id"]
        v = self.vault(pid)
        chosen = [t for t in dict.fromkeys(tokens) if (e := v.lookup(t)) and not e.get("x")]
        if not chosen:
            raise StoreError("None of the chosen values is masked any more.")
        values = [v.lookup(t)["v"] for t in chosen]
        for t in chosen:
            v.retire(t)
        # name parts that no other masked full name still contains
        words = {w.casefold() for t, val in zip(chosen, values) if v.lookup(t)["t"] == "PER" for w in re.split(r"[\s,]+", val)}
        still = {w.casefold() for t, e in v.active() if e["t"] == "PER" and " " in e["v"].strip()
                 for w in re.split(r"[\s,]+", e["v"])}  # words of other full names that stay masked
        for t, e in list(v.active()):  # the name's single words, as parts or found on their own ("Ravi called")
            low = e["v"].strip().casefold()
            if e["t"] == "PER" and " " not in low and low in words and low not in still:
                v.retire(t)
                values.append(e["v"])  # else the next masking finds "Ravi" again
        v.save()
        d = self.project(pid)["dictionary"]
        keys = {value_key(x) for x in values}
        deny = [x for x in d.get("deny", []) if value_key(x["term"]) not in keys]
        allow = sorted(set(d.get("allow", [])) | set(values))
        self._x("UPDATE projects SET dictionary=?, updated=? WHERE id=?", (json.dumps({"deny": deny, "allow": allow}), time.time(), pid))
        self._event(pid, "values.kept_unmasked", f"{doc['name']}: {len(values)} values left as real text by the user")
        return self.mask(did, why=f"{len(chosen)} value{'s' if len(chosen) != 1 else ''} kept unmasked by you")

    def always_mask(self, did: str, terms: list[dict]) -> dict:
        """The user chose text in the file (dragged over it, or drew a box on a PDF page) that must be masked.

        Each term goes on the project's always-mask list (and off the never-mask list). A value masked before
        gets its old placeholder back, so AI results made earlier still unmask. Then the document is masked
        again; the new masked version is returned.
        """
        doc = self.document(did)
        pid = doc["project_id"]
        chosen: dict[str, dict] = {}
        for t in terms:
            term = " ".join(str(t.get("term", "")).split())
            ty = re.sub(r"[^A-Z]", "", str(t.get("type") or "CUS").upper())[:5] or "CUS"
            if len(term) >= 2 and len(term) <= 500:
                chosen.setdefault(value_key(term), {"term": term, "type": ty})
        if not chosen:
            raise StoreError("Choose some text to mask (at least 2 characters).")
        d = self.project(pid)["dictionary"]
        deny = [x for x in d.get("deny", []) if value_key(x["term"]) not in chosen] + list(chosen.values())
        allow = sorted(a for a in d.get("allow", []) if value_key(a) not in chosen)
        v = self.vault(pid)
        for x in chosen.values():
            v.unretire(x["term"])
        v.save()
        self._x("UPDATE projects SET dictionary=?, updated=? WHERE id=?", (json.dumps({"deny": deny, "allow": allow}), time.time(), pid))
        n = len(chosen)
        self._event(pid, "values.always_masked", f"{doc['name']}: {n} value{'s' if n != 1 else ''} chosen to mask by you")
        return self.mask(did, why=f"{n} value{'s' if n != 1 else ''} masked by you")

    def text_in_box(self, did: str, page: int, box: tuple[float, float, float, float]) -> dict:
        """The lines of the original PDF's text inside a box drawn on page `page` (1-based, PDF points).
        A word counts when its middle is inside the box. Shown only in the local preview."""
        import fitz

        doc = self.document(did)
        originals = [v for v in doc["versions"] if v["kind"] == "original"]
        if not originals:
            raise StoreError("This document has no original.")
        src, data = self.read_version(originals[-1]["id"])
        if not src["filename"].lower().endswith(".pdf"):
            raise StoreError("Boxes can be drawn on PDF pages only.")
        pdf = fitz.open(stream=data, filetype="pdf")
        if not 1 <= page <= len(pdf):
            raise StoreError("No such page.")
        r = fitz.Rect(*box)
        lines: dict[tuple, list] = {}
        for x0, y0, x1, y1, w, b, ln, _ in pdf[page - 1].get_text("words", sort=True):
            if r.contains(fitz.Point((x0 + x1) / 2, (y0 + y1) / 2)):
                lines.setdefault((b, ln), []).append(w)
        return {"lines": [" ".join(ws) for ws in lines.values()]}

    def view_file(self, vid: str, view: str = "file") -> tuple[dict, str, bytes]:
        """The file behind a preview tab: the version itself, or ("both") a copy of a masked version with each
        placeholder written as "real value [placeholder]". Only for the user on this computer, never for AI."""
        v, data = self.read_version(vid)
        if view != "both":
            return v, v["filename"], data
        if v["kind"] not in ("masked", "ai_result"):
            raise StoreError("Masked + real values is made from a masked file.")
        st, _, _ = self._settings(v["project_id"])
        out, _ = unmask_file(data, v["filename"], self.vault(v["project_id"]), st, both=True)
        stem, ext = os.path.splitext(v["filename"])
        return v, f"{stem}_with_real_values{ext}", out

    # ------------------------------------------------------------------ documents & versions
    def documents(self, pid: str, deleted: bool = False) -> list[dict]:
        docs = self._q(f"SELECT * FROM documents WHERE project_id=? AND deleted_at IS {'NOT' if deleted else ''} NULL "
                       "ORDER BY updated DESC", (pid,))
        for d in docs:
            d["versions"] = self.versions(d["id"], deleted=deleted and False)
        return docs

    def versions(self, doc_id: str, deleted: bool = False) -> list[dict]:
        rows = self._q(f"SELECT * FROM versions WHERE document_id=? AND deleted_at IS {'NOT' if deleted else ''} NULL ORDER BY no",
                       (doc_id,))
        for r in rows:
            r["report"] = json.loads(r["report"]) if r["report"] else None
            r["kind_label"] = KINDS.get(r["kind"], r["kind"])
            r.pop("path", None)
        return rows

    def version(self, vid: str) -> dict:
        rows = self._q("SELECT * FROM versions WHERE id=?", (vid,))
        if not rows:
            raise StoreError("Version not found.")
        r = rows[0]
        r["report"] = json.loads(r["report"]) if r["report"] else None
        return r

    def document(self, doc_id: str) -> dict:
        rows = self._q("SELECT * FROM documents WHERE id=?", (doc_id,))
        if not rows:
            raise StoreError("Document not found.")
        d = rows[0]
        d["versions"] = self.versions(doc_id)
        return d

    def _new_doc(self, pid: str, name: str, origin: str) -> str:
        did = _id()
        now = time.time()
        self._x("INSERT INTO documents(id, project_id, name, ext, origin, created, updated) VALUES (?,?,?,?,?,?,?)",
                (did, pid, name, Path(name).suffix.lower(), origin, now, now))
        (self.pdir(pid) / "files" / did).mkdir(parents=True, exist_ok=True)
        return did

    def _add_version(self, pid: str, did: str, kind: str, filename: str, data: bytes, parent: str | None = None,
                     report: dict | None = None, note: str = "") -> dict:
        with self._lock:
            no = (self._q("SELECT MAX(no) n FROM versions WHERE document_id=?", (did,))[0]["n"] or 0) + 1
            vid = _id()
            enc = kind in PII_KINDS
            ext = Path(filename).suffix.lower()
            rel = Path("files") / did / f"v{no}-{kind}{ext}{'.enc' if enc else ''}"
            path = self.pdir(pid) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = self._fernet(pid).encrypt(data) if enc else data
            path.write_bytes(payload)
            os.chmod(path, 0o600)
            self._x("INSERT INTO versions(id, document_id, project_id, no, kind, filename, path, size, sha256, encrypted, created, "
                    "parent_id, report, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (vid, did, pid, no, kind, filename, str(rel), len(data), hashlib.sha256(data).hexdigest(), int(enc), time.time(),
                     parent, json.dumps(report, default=list) if report else None, note))
            self._x("UPDATE documents SET updated=? WHERE id=?", (time.time(), did))
            self._x("UPDATE projects SET updated=? WHERE id=?", (time.time(), pid))
        return self.version(vid)

    def read_version(self, vid: str) -> tuple[dict, bytes]:
        v = self.version(vid)
        raw = (self.pdir(v["project_id"]) / v["path"]).read_bytes()
        data = self._fernet(v["project_id"]).decrypt(raw) if v["encrypted"] else raw
        return v, data

    def _settings(self, pid: str) -> tuple[Settings, list, set]:
        p = self.project(pid)
        st = Settings(strip_images=p["settings"].get("strip_images", True), mask_locations=p["settings"].get("mask_locations", False))
        deny = [(d["term"], d["type"]) for d in p["dictionary"].get("deny", [])]
        allow = set(p["dictionary"].get("allow", []))
        return st, deny, allow

    def mask_name(self, pid: str, filename: str) -> str:
        """Mask PII inside a file name too ("Ravi_Kumar_Resume.pdf")."""
        stem, ext = os.path.splitext(filename)
        spaced = re.sub(r"[_\-.]+", " ", stem)
        st, deny, allow = self._settings(pid)
        # No language model here: a bare file name has no context ("Profile and Liabilities" looks like a name).
        # Real names are already in the vault from the file's content and are caught by the known-values sweep.
        st = dataclasses.replace(st, use_ner=False)
        tr = MaskTransformer(self.vault(pid), Detector(st, deny=deny, allow=allow))
        reps = tr.replacements([Unit(spaced)])[0]
        if reps:
            stem = apply_replacements(spaced, reps).replace(" ", "_")
        return f"{stem}{ext}"

    def unmask_name(self, pid: str, filename: str) -> str:
        tr = UnmaskTransformer(self.vault(pid))
        reps = [(s, e, re.sub(r"\s+", "_", v.strip())) for s, e, v in tr.replacements([Unit(filename)])[0]]
        return _safe_name(apply_replacements(filename, reps)) if reps else filename

    def add_original(self, pid: str, filename: str, data: bytes) -> dict:
        filename = _safe_name(filename)
        handler_for(filename)  # validates type
        if not data:
            raise StoreError("The file is empty.")
        did = self._new_doc(pid, filename, "upload")
        orig = self._add_version(pid, did, "original", filename, data, note="Uploaded original")
        self._event(pid, "document.uploaded", filename)
        try:
            self.mask(did, orig["id"])
        except Exception as e:
            self._event(pid, "mask.failed", f"{filename}: {e}")
            try:
                self.delete_document(did, permanent=True)  # no half-made document (original only) left behind
            except Exception:  # noqa: BLE001
                pass
            raise StoreError(_friendly(e, filename)) from e
        return self.document(did)

    def mask(self, did: str, source_vid: str | None = None, why: str = "") -> dict:
        doc = self.document(did)
        pid = doc["project_id"]
        if source_vid is None:
            originals = [v for v in doc["versions"] if v["kind"] == "original"]
            if not originals:
                raise StoreError("This document has no original to mask.")
            source_vid = originals[-1]["id"]
        src, data = self.read_version(source_vid)
        st, deny, allow = self._settings(pid)
        out, report = mask_file(data, src["filename"], self.vault(pid), st, deny=deny, allow=allow)
        name = self.mask_name(pid, src["filename"])
        stem, ext = os.path.splitext(name)
        v = self._add_version(pid, did, "masked", f"{_base_stem(stem)}_masked_{did}{ext}", out, parent=source_vid, report=report,
                              note="Masked" + (f" · {why}" if why else "") + ("" if report["leak_check"]["passed"] else " - LEAK CHECK FAILED"))
        self._event(pid, "document.masked", f"{doc['name']}: {report['total']} values, leak check "
                                            f"{'passed' if report['leak_check']['passed'] else 'FAILED'}")
        return v

    def add_ai_result(self, pid: str, filename: str, data: bytes, doc_id: str | None = None) -> dict:
        filename = _safe_name(filename)
        handler_for(filename)
        if not data:
            raise StoreError("The file is empty.")
        if not doc_id:  # "..._masked_<document id>.docx": the file says which document it came from
            tagged = doc_id_in_name(filename)
            if tagged and self._q("SELECT id FROM documents WHERE id=? AND project_id=? AND deleted_at IS NULL", (tagged, pid)):
                doc_id = tagged
        if doc_id:
            doc = self.document(doc_id)
            if doc["project_id"] != pid:
                raise StoreError("Document belongs to another project.")
            did = doc_id
        else:
            did = self._new_doc(pid, self.unmask_name(pid, filename), "ai_result")
        ai = self._add_version(pid, did, "ai_result", filename, data, note="AI result uploaded")
        self._event(pid, "ai_result.uploaded", filename)
        self.unmask(ai["id"])
        return self.document(did)

    def editable_copy(self, did: str) -> tuple[str, bytes]:
        """The document's current masked content to edit with an AI: the latest AI result, or else the latest masked
        copy. Both hold placeholders only, never real values. Named "<name>_masked_<document id><ext>"."""
        doc = self.document(did)
        if doc.get("deleted_at"):
            raise StoreError("This file is in the trash. Restore it first.")
        vs = [v for v in doc["versions"] if v["kind"] in ("masked", "ai_result")]
        if not vs:
            raise StoreError("This file has no masked copy yet.")
        v = vs[-1]
        if v["kind"] == "masked" and not (v.get("report") or {}).get("leak_check", {}).get("passed"):
            raise StoreError("The masked copy failed its leak check, so it is not sent to an AI. Review it first.")
        _, data = self.read_version(v["id"])
        stem, ext = os.path.splitext(v["filename"])
        return f"{_base_stem(stem)}_masked_{did}{ext}", data

    def unmask(self, ai_vid: str) -> dict:
        src, data = self.read_version(ai_vid)
        pid = src["project_id"]
        st, _, _ = self._settings(pid)
        out, report = unmask_file(data, src["filename"], self.vault(pid), st)
        name = self.unmask_name(pid, src["filename"])
        stem, ext = os.path.splitext(name)
        did = src["document_id"]
        v = self._add_version(pid, did, "unmasked", f"{_base_stem(stem)}_unmasked_{did}{ext}", out, parent=ai_vid, report=report,
                              note=f"Unmasked: {report['resolved']}/{report['found']} placeholders restored")
        self._event(pid, "document.unmasked", f"{src['filename']}: {report['resolved']}/{report['found']} restored, "
                                              f"{report['unknown_count']} unknown")
        return v

    # ------------------------------------------------------------------ delete / restore
    def delete_document(self, did: str, permanent: bool = False) -> None:
        doc = self.document(did)
        pid = doc["project_id"]
        if not permanent:
            self._x("UPDATE documents SET deleted_at=? WHERE id=?", (time.time(), did))
            self._event(pid, "document.trashed", doc["name"])
            return
        for v in self._q("SELECT * FROM versions WHERE document_id=?", (did,)):
            p = self.pdir(pid) / v["path"]
            if p.exists():
                _shred(p)
        shutil.rmtree(self.pdir(pid) / "files" / did, ignore_errors=True)
        self._x("DELETE FROM versions WHERE document_id=?", (did,))
        self._x("DELETE FROM documents WHERE id=?", (did,))
        self._event(pid, "document.deleted", doc["name"])

    def restore_document(self, did: str) -> None:
        doc = self.document(did)
        self._x("UPDATE documents SET deleted_at=NULL, updated=? WHERE id=?", (time.time(), did))
        self._event(doc["project_id"], "document.restored", doc["name"])

    def delete_version(self, vid: str, permanent: bool = False) -> None:
        v = self.version(vid)
        if not permanent:
            self._x("UPDATE versions SET deleted_at=? WHERE id=?", (time.time(), vid))
            self._event(v["project_id"], "version.trashed", f"{v['filename']} (v{v['no']})")
            return
        p = self.pdir(v["project_id"]) / v["path"]
        if p.exists():
            _shred(p)
        self._x("DELETE FROM versions WHERE id=?", (vid,))
        self._event(v["project_id"], "version.deleted", f"{v['filename']} (v{v['no']})")

    def restore_version(self, vid: str) -> None:
        v = self.version(vid)
        self._x("UPDATE versions SET deleted_at=NULL WHERE id=?", (vid,))
        self._event(v["project_id"], "version.restored", f"{v['filename']} (v{v['no']})")

    def trash(self, pid: str) -> dict:
        docs = self._q("SELECT * FROM documents WHERE project_id=? AND deleted_at IS NOT NULL ORDER BY deleted_at DESC", (pid,))
        vers = self._q("SELECT v.*, d.name doc_name FROM versions v JOIN documents d ON d.id=v.document_id "
                       "WHERE v.project_id=? AND v.deleted_at IS NOT NULL AND d.deleted_at IS NULL ORDER BY v.deleted_at DESC", (pid,))
        for v in vers:
            v.pop("path", None)
            v.pop("report", None)
        return {"documents": docs, "versions": vers}

    def history(self, pid: str, limit: int = 300) -> list[dict]:
        return self._q("SELECT ts, action, detail FROM events WHERE project_id=? ORDER BY id DESC LIMIT ?", (pid, limit))

    # ------------------------------------------------------------------ share
    def share_package(self, pid: str, version_ids: list[str]) -> tuple[str, bytes]:
        """A ZIP with masked files only (never originals / unmasked results / the vault)."""
        p = self.project(pid)
        buf = io.BytesIO()
        names = []
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for vid in version_ids:
                v, data = self.read_version(vid)
                if v["project_id"] != pid:
                    raise StoreError("Version belongs to another project.")
                if v["kind"] in PII_KINDS:
                    raise StoreError(f"'{v['filename']}' contains real PII and cannot be shared. Share masked versions only.")
                rep = v["report"] or {}
                if v["kind"] == "masked" and not rep.get("leak_check", {}).get("passed", False):
                    raise StoreError(f"'{v['filename']}' did not pass the leak check and cannot be shared.")
                arc = v["filename"]
                while arc in names:
                    arc = f"v{v['no']}_{arc}"
                names.append(arc)
                z.writestr(arc, data)
            z.writestr("README.txt", share_readme(names))
        self._event(pid, "shared", f"{len(names)} masked file(s)")
        return f"{_safe_name(p['name'])}_masked_share.zip", buf.getvalue()


def share_readme(names: list[str]) -> str:
    return ("These files were masked by PII Masker. Personal data has been replaced by placeholders: a type (PER_ person,\n"
            "ORG_ organisation, EML_ email, PHN_ phone, ADR_ address, IDN_ ID, ACC_ account) and random letters and digits,\n"
            "taking the same space as the value they replace (e.g. PER_m9wxrczbjkszj).\n\n"
            "Keep every placeholder exactly as written in any output, so it can be unmasked locally.\n\n"
            "Files:\n" + "\n".join(f"  - {n}" for n in names) + "\n")


def ai_prompt(filename: str) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    fmt = {"xlsx": "an Excel .xlsx file", "docx": "a Word .docx file", "pptx": "a PowerPoint .pptx file", "pdf": "a Word .docx file (or PDF)",
           "csv": "a .csv file", "json": "a .json file"}.get(ext, f"a .{ext} file")
    return (f"The attached file ({filename}) has personal data replaced by placeholders: a type prefix "
            "(PER_ person, ORG_ organisation/customer, EML_ email, PHN_ phone, IDN_ ID number, ADR_ address, ACC_ bank account) "
            "followed by random letters and digits, taking the same space as the value (e.g. PER_m9wxrczbjkszj).\n\n"
            "Rules:\n"
            "1. Copy every placeholder exactly as written (same letters, same upper/lower case, same digits). Never change, translate, "
            "shorten, split, re-case or invent placeholders.\n"
            "2. Treat each placeholder as a real, unique name/value. The same placeholder always means the same entity.\n"
            "3. Use neutral wording (\"they\", \"the customer\") because gender and other details are hidden.\n"
            f"4. Return the result as {fmt}, keeping the same structure where it makes sense. For charts, include the data table.\n\n"
            "Task: <describe what you need, e.g. analyse the annual report and calculate revenue growth, margins and top customers>")


def _shred(path: Path) -> None:
    try:
        size = path.stat().st_size
        with open(path, "r+b") as f:
            f.write(os.urandom(min(size, 64 * 1024 * 1024)))
        path.unlink()
    except OSError:
        path.unlink(missing_ok=True)


__all__ = ["Store", "StoreError", "KINDS", "SUPPORTED", "ai_prompt"]


_DAMAGED = ("failed to open", "cannot open broken document", "not a zip file", "package not found", "badzipfile",
            "no /root object", "is not a valid", "xmlsyntaxerror", "cannot open")


def _friendly(e: Exception, filename: str) -> str:
    """Plain-language reason for a file that could not be masked."""
    msg = str(e) or e.__class__.__name__
    if any(k in f"{e.__class__.__name__} {msg}".casefold() for k in _DAMAGED):
        ext = os.path.splitext(filename)[1].lstrip(".").upper() or "this type of"
        return f"The file is damaged or is not a real {ext} file. Open and re-save it, then upload again."
    return msg
