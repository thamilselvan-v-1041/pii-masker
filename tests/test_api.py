import io
import os
import zipfile
from pathlib import Path

import pytest

os.environ["PII_MASKER_KEYSTORE"] = "file"

from fastapi.testclient import TestClient  # noqa: E402
from fixtures import ALL  # noqa: E402

from pii_masker.app import create_app  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "data", port=8765)
    c = TestClient(app)
    c.headers.update({"X-PII-Token": app.state.token})
    return c


def test_security_token_and_host(tmp_path):
    app = create_app(tmp_path / "d", port=8765)
    c = TestClient(app)
    assert c.get("/api/projects").status_code == 401
    assert c.get("/api/projects", headers={"X-PII-Token": "wrong"}).status_code == 401
    assert c.get("/api/projects", headers={"X-PII-Token": app.state.token, "Host": "evil.com"}).status_code == 403
    assert c.get("/").status_code == 200


def test_full_flow(client):
    p = client.post("/api/projects", json={"name": "FY24 review"}).json()
    pid = p["id"]
    files = [("files", ("Ravi_Kumar_accounts.xlsx", ALL["sample.xlsx"](), "application/octet-stream")),
             ("files", ("letter.docx", ALL["sample.docx"](), "application/octet-stream"))]
    r = client.post(f"/api/projects/{pid}/documents", files=files).json()
    assert not r["errors"] and len(r["documents"]) == 2
    doc = r["documents"][0]
    kinds = [v["kind"] for v in doc["versions"]]
    assert kinds == ["original", "masked"]
    masked = doc["versions"][1]
    assert masked["report"]["leak_check"]["passed"]
    from pii_masker import tokens as tk

    import re

    words = re.findall(r"[A-Za-z0-9_]+", masked["filename"])
    assert "Ravi" not in masked["filename"] and any(tk.looks_like_token(w) for w in re.findall(r"[A-Z]{3}_[A-Za-z0-9]+", masked["filename"]))  # file name masked too

    # download masked, "process in Claude" (here: keep it, add a sentence), upload as AI result
    mdata = client.get(f"/api/versions/{masked['id']}/download").content
    res = client.post(f"/api/projects/{pid}/ai-results", files={"file": (masked["filename"], mdata)}, data={"doc_id": doc["id"]}).json()
    kinds = [v["kind"] for v in res["versions"]]
    assert kinds == ["original", "masked", "ai_result", "unmasked"]
    un = res["versions"][-1]
    assert un["report"]["accuracy"] == 100.0 and un["report"]["unknown_count"] == 0
    assert "Ravi_Kumar" in un["filename"]
    udata = client.get(f"/api/versions/{un['id']}/download").content
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(udata))["Customers"]
    assert ws["A2"].value == "Ravi Kumar" and ws["D2"].value == 9876543210

    # an AI result as a brand new file (a report the AI wrote)
    report_txt = ("Top customer analysis\n" + "PER_X is unknown. " +
                  client.get(f"/api/versions/{masked['id']}/preview").json()["text"].splitlines()[2]).encode()
    res2 = client.post(f"/api/projects/{pid}/ai-results", files={"file": ("summary.txt", report_txt)}).json()
    assert res2["origin"] == "ai_result"

    # originals on disk are encrypted
    store = client.app.state.store
    v = store.version(doc["versions"][0]["id"])
    raw = (store.pdir(pid) / v["path"]).read_bytes()
    assert raw[:2] != b"PK" and v["encrypted"] == 1

    # share: masked only
    z = client.post(f"/api/projects/{pid}/share", json={"version_ids": [masked["id"]]})
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert masked["filename"] in names and "README.txt" in names
    bad = client.post(f"/api/projects/{pid}/share", json={"version_ids": [doc["versions"][0]["id"]]})
    assert bad.status_code == 400

    # trash / restore / permanent delete
    assert client.delete(f"/api/versions/{un['id']}").status_code == 200
    t = client.get(f"/api/projects/{pid}/trash").json()
    assert any(x["id"] == un["id"] for x in t["versions"])
    client.post(f"/api/versions/{un['id']}/restore")
    client.delete(f"/api/documents/{doc['id']}")
    assert all(d["id"] != doc["id"] for d in client.get(f"/api/projects/{pid}/documents").json())
    client.delete(f"/api/documents/{doc['id']}?permanent=true")
    assert not (store.pdir(pid) / "files" / doc["id"]).exists()

    # dictionary: always mask a product code, never mask own company name
    client.put(f"/api/projects/{pid}/dictionary", json={"deny": [{"term": "Project Falcon", "type": "CUS"}], "allow": ["Kaveri Textiles Ltd"]})
    r3 = client.post(f"/api/projects/{pid}/documents",
                     files=[("files", ("n.txt", b"Project Falcon is led by Priya Sharma for Kaveri Textiles Ltd.", "text/plain"))]).json()
    mv = r3["documents"][0]["versions"][1]
    text = client.get(f"/api/versions/{mv['id']}/preview").json()["text"]
    assert "Project Falcon" not in text and "Priya Sharma" not in text and "Kaveri Textiles Ltd" in text

    hist = client.get(f"/api/projects/{pid}/history").json()
    assert any(h["action"] == "document.masked" for h in hist)

    # delete project permanently removes folder and key
    client.delete(f"/api/projects/{pid}")
    assert client.get("/api/projects?deleted=true").json()[0]["id"] == pid
    client.delete(f"/api/projects/{pid}?permanent=true")
    assert not store.pdir(pid).exists()


def test_rejects_unsupported(client):
    pid = client.post("/api/projects", json={"name": "x"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/documents", files=[("files", ("a.exe", b"MZ", "application/octet-stream"))]).json()
    assert r["errors"] and "Unsupported" in r["errors"][0]["error"]


def _zip(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in entries:
            z.writestr(n, d)
    return b.getvalue()


def test_zip_upload_job_progress_and_failures(client):
    import time

    pid = client.post("/api/projects", json={"name": "zip"}).json()["id"]
    inner = _zip([("Resume_Ravi.txt", b"Ravi Kumar, mobile 9876543210, ravi.k@gmail.com")])
    z = _zip([("reports/sheet.xlsx", ALL["sample.xlsx"]()), ("letter.docx", ALL["sample.docx"]()),
              ("tool.exe", b"MZ"), ("broken.docx", b"not really a docx"), ("cvs/more.zip", inner),
              ("__MACOSX/._x", b""), (".DS_Store", b"")])
    j = client.post(f"/api/projects/{pid}/uploads", files=[("files", ("batch.zip", z, "application/zip"))]).json()
    assert j["total"] == 5
    for _ in range(200):
        if j["state"] == "finished":
            break
        time.sleep(0.1)
        j = client.get(f"/api/jobs/{j['id']}").json()
    st = {x["name"]: x for x in j["items"]}
    assert j["state"] == "finished" and j["processed"] == 5
    assert st["sheet.xlsx"]["status"] == "done" and st["letter.docx"]["status"] == "done"
    assert st["Resume_Ravi.txt"]["status"] == "done" and "more.zip" in st["Resume_Ravi.txt"]["source"]
    assert st["tool.exe"]["status"] == "failed" and "Unsupported" in st["tool.exe"]["error"]
    assert st["broken.docx"]["status"] == "failed" and st["broken.docx"]["error"]
    names = [d["name"] for d in client.get(f"/api/projects/{pid}/documents").json()]
    assert sorted(names) == ["Resume_Ravi.txt", "letter.docx", "sheet.xlsx"]  # failed file leaves nothing behind


def test_bad_zip_reported(client):
    pid = client.post("/api/projects", json={"name": "z"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/documents", files=[("files", ("x.zip", b"garbage", "application/zip"))]).json()
    assert r["errors"][0]["error"] == "Not a valid ZIP file."


def test_open_in_app(client, monkeypatch):
    """Open in app: copies the file to the results folder (never the masked workspace) and launches it; reuses identical copies."""
    import subprocess

    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: launched.append(cmd))
    monkeypatch.setattr(os, "startfile", lambda p: launched.append([p]), raising=False)
    pid = client.post("/api/projects", json={"name": "Open test"}).json()["id"]
    files = [("files", ("letter.docx", ALL["sample.docx"](), "application/octet-stream"))]
    doc = client.post(f"/api/projects/{pid}/documents", files=files).json()["documents"][0]
    vid = doc["versions"][0]["id"]
    assert client.post(f"/api/versions/{vid}/open").json() == {"ok": True}
    assert client.post(f"/api/versions/{vid}/open").json() == {"ok": True}
    paths = {c[-1] for c in launched}
    assert len(launched) == 2 and len(paths) == 1  # same file reused
    path = paths.pop()
    assert "results" in path and path.endswith(".docx") and os.path.getsize(path) > 0
    assert client.post("/api/versions/nope/open").status_code in (400, 404)
    assert TestClient(client.app).post(f"/api/versions/{vid}/open").status_code == 401  # web page token required


def test_edit_in_claude_attaches_current_masked_copy_with_its_document_id(client, monkeypatch):
    """Edit in Claude: hands the document's current masked copy (named with its document ID) to the Claude app;
    the edited file Claude returns is filed under the same document by that ID."""
    import pii_masker.app as appmod
    from docx import Document

    opened = []
    monkeypatch.setattr(appmod, "_open_in_claude", lambda p: opened.append(p))
    pid = client.post("/api/projects", json={"name": "Edit test"}).json()["id"]
    files = [("files", ("letter.docx", ALL["sample.docx"](), "application/octet-stream"))]
    doc = client.post(f"/api/projects/{pid}/documents", files=files).json()["documents"][0]
    did = doc["id"]
    masked = [v for v in doc["versions"] if v["kind"] == "masked"][-1]
    assert masked["filename"] == f"letter_masked_{did}.docx"
    r = client.post(f"/api/documents/{did}/edit-in-claude").json()
    assert r["file"] == f"letter_masked_{did}.docx" and len(opened) == 1
    path = opened[0]
    assert "masked" in path.parts and "results" not in path.parts and path.read_bytes()
    # Claude edits it and keeps the name: dropping it on "Unmask AI result" files it under the same document
    d = Document(io.BytesIO(path.read_bytes()))
    d.add_paragraph("Edited by Claude.")
    buf = io.BytesIO()
    d.save(buf)
    up = client.post(f"/api/projects/{pid}/ai-results", files={"file": (path.name, buf.getvalue(), "application/octet-stream")}).json()
    assert up["id"] == did and [v["kind"] for v in up["versions"]][-2:] == ["ai_result", "unmasked"]
    assert up["versions"][-1]["filename"] == f"letter_unmasked_{did}.docx"
    # the next edit starts from Claude's latest version, not the first masked copy
    client.post(f"/api/documents/{did}/edit-in-claude")
    assert b"Edited by Claude." in opened[-1].read_bytes() or "Edited by Claude." in "\n".join(
        p.text for p in Document(io.BytesIO(opened[-1].read_bytes())).paragraphs)
    # trashed documents are not opened
    client.delete(f"/api/documents/{did}")
    assert client.post(f"/api/documents/{did}/edit-in-claude").status_code == 400


def test_meta_says_whether_the_claude_app_is_installed(client, monkeypatch):
    """The page offers "Claude app" when it is installed, else Claude on the web; opening a missing app says so."""
    import pii_masker.app as appmod

    monkeypatch.setattr(appmod, "claude_app", lambda: None)
    assert client.get("/api/meta").json()["claude_app"] is False
    with pytest.raises(appmod.StoreError, match="not installed"):
        appmod._open_in_claude(Path("x.docx"))
    monkeypatch.setattr(appmod, "claude_app", lambda: Path("/Applications/Claude.app"))
    assert client.get("/api/meta").json()["claude_app"] is True
