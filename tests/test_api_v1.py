import io
import json
import os
import re
import zipfile
from pathlib import Path

import pytest

os.environ["PII_MASKER_KEYSTORE"] = "file"

from fastapi.testclient import TestClient  # noqa: E402
from fixtures import ALL, MUST_HIDE  # noqa: E402

from pii_masker.app import create_app  # noqa: E402

def _tokens(text):
    from pii_masker import tokens as tk

    return [w for w in re.findall(r"(?<![A-Za-z0-9])[A-Z]{3}_[A-Za-z0-9]{3,}(?![A-Za-z0-9])", text) if tk.looks_like_token(w)]


class _Tok:
    """Finds current-format placeholders (random mixed-case letters and digits)."""

    def search(self, text):
        return _tokens(text)[:1] or None

    def findall(self, text):
        return _tokens(text)


TOKEN = _Tok()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PII_MASKER_WORKSPACE", str(tmp_path / "ws"))
    app = create_app(tmp_path / "data", port=8765)
    c = TestClient(app)
    c.headers.update({"Authorization": f"Bearer {app.state.api_key}"})
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    return c, app, tmp_path, inbox


def no_pii(blob: str) -> list[str]:
    low = blob.lower()
    return [v for v in MUST_HIDE if v.lower() in low]


def test_auth_is_separate_from_ui_token(env, tmp_path):
    c, app, _, _ = env
    bare = TestClient(app)
    assert bare.get("/api/v1/health").status_code == 401
    assert bare.get("/api/v1/health", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert bare.get("/api/v1/health", headers={"X-PII-Token": app.state.token}).status_code == 401
    assert bare.get("/api/v1/health", headers={"X-API-Key": app.state.api_key}).status_code == 200
    assert bare.get("/api/projects", headers={"Authorization": f"Bearer {app.state.api_key}"}).status_code == 401
    assert bare.get("/api/v1/health", headers={"X-API-Key": app.state.api_key, "Host": "evil.com"}).status_code == 403
    key_file = tmp_path / "data" / "api_key"
    assert key_file.read_text() == app.state.api_key and oct(key_file.stat().st_mode)[-3:] == "600"


def test_mask_never_returns_or_exposes_pii(env):
    c, app, _, inbox = env
    src = inbox / "Ravi_Kumar_accounts.xlsx"
    src.write_bytes(ALL["sample.xlsx"]())
    r = c.post("/api/v1/mask", json={"path": str(src)})
    assert r.status_code == 200, r.text
    body = r.json()
    raw = json.dumps(body)
    assert not no_pii(raw) and "Ravi" not in raw  # not even the original file name
    assert body["status"] == "masked" and body["report"]["leak_check_passed"] and body["report"]["values_masked"] > 5
    masked, text = Path(body["masked_path"]), Path(body["text_path"])
    ws = Path(app.state.workspace["masked"])
    assert masked.is_relative_to(ws) and text.is_relative_to(ws) and masked.suffix == ".xlsx"
    from pii_masker.formats import handler_for

    assert not no_pii(handler_for("x.xlsx").all_text(masked.read_bytes()))
    assert not no_pii(text.read_text()) and TOKEN.search(text.read_text())
    # the masked copy's name carries its document ID
    assert masked.name.endswith(f"_masked_{body['document_id']}.xlsx")
    # same file again: a new document with its own ID, same placeholders for the same values (project vault)
    again = c.post("/api/v1/mask", json={"path": str(src)}).json()
    assert again["document_id"] != body["document_id"] and Path(again["masked_path"]).name.endswith(f"_masked_{again['document_id']}.xlsx")
    assert {x["placeholder"] for x in again["placeholders"]} == {x["placeholder"] for x in body["placeholders"]}
    # masking a masked copy is a no-op
    assert c.post("/api/v1/mask", json={"path": str(masked)}).json()["status"] == "already_masked"


def test_unmask_files_result_under_the_id_in_its_name(env):
    from docx import Document

    c, app, tmp, inbox = env
    src = inbox / "letter.docx"
    src.write_bytes(ALL["sample.docx"]())
    a = c.post("/api/v1/mask", json={"path": str(src)}).json()
    b = c.post("/api/v1/mask", json={"path": str(src)}).json()
    assert a["document_id"] != b["document_id"]
    # an AI result that kept the first document's tag (and added words of its own) goes back to that document
    d = Document()
    d.add_paragraph("Summary for " + a["placeholders"][0]["placeholder"])
    out = tmp / "ws_out"
    out.mkdir(exist_ok=True)
    res = out / f"letter_summary_masked_{a['document_id']}.docx"
    d.save(res)
    r = c.post("/api/v1/unmask", json={"path": str(res)}).json()
    assert r["document_id"] == a["document_id"] and r["restored"] >= 1
    assert r["unmasked_path"] is None or Path(r["unmasked_path"]).name == f"letter_summary_unmasked_{a['document_id']}.docx"


def test_mask_after_trash_makes_a_new_visible_document(env):
    c, app, _, inbox = env
    src = inbox / "letter.docx"
    src.write_bytes(ALL["sample.docx"]())
    first = c.post("/api/v1/mask", json={"path": str(src)}).json()
    store = _store(app)
    pid = first["project"]["id"]
    store.delete_document(first["document_id"])  # the user moves it to Trash in the app
    again = c.post("/api/v1/mask", json={"path": str(src)}).json()
    assert again["document_id"] != first["document_id"]
    assert again["document_id"] in [d["id"] for d in store.documents(pid)]  # shows in the project's file list


def test_unmask_writes_real_file_but_returns_no_pii(env):
    c, app, tmp, inbox = env
    src = inbox / "letter.docx"
    src.write_bytes(ALL["sample.docx"]())
    m = c.post("/api/v1/mask", json={"path": str(src)}).json()
    per = [x["placeholder"] for x in m["placeholders"] if x["type"] == "Person name"]
    assert per and all(x["placeholder"] in Path(m["text_path"]).read_text() for x in m["placeholders"])
    # "Claude" writes a new report that uses the placeholders
    from docx import Document

    d = Document()
    d.add_paragraph(f"Key contacts: {', '.join(per)}. One placeholder was lower-cased: {per[0].lower()}.")
    out = tmp / "claude_out" / f"summary_{per[0]}.docx"
    out.parent.mkdir()
    d.save(out)
    r = c.post("/api/v1/unmask", json={"path": str(out)})
    assert r.status_code == 200, r.text
    body = r.json()
    raw = json.dumps(body)
    assert not no_pii(raw)
    assert body["restored"] == body["placeholders_found"] >= 2 and body["unknown_placeholders"] == []
    assert body["file_name_withheld"] is True and body["unmasked_path"] is None  # name held a placeholder
    files = list(Path(body["results_dir"]).glob("*.docx"))
    assert len(files) == 1 and not Path(body["results_dir"]).is_relative_to(Path(app.state.workspace["masked"]))
    from pii_masker.formats import handler_for

    real = handler_for("x.docx").extract_text(files[0].read_bytes())
    assert "Ravi Kumar" in real and not TOKEN.search(real)
    # a name without placeholders is safe to return
    plain = tmp / "claude_out" / "plain_summary.docx"
    d.save(plain)
    b2 = c.post("/api/v1/unmask", json={"path": str(plain)}).json()
    assert b2["unmasked_path"] and Path(b2["unmasked_path"]).exists()


def test_check_routes_hooks(env):
    c, app, tmp, inbox = env
    ws_m, ws_r = Path(app.state.workspace["masked"]), Path(app.state.workspace["results"])
    act = lambda p: c.post("/api/v1/check", json={"path": str(p)}).json()["action"]  # noqa: E731
    assert act(inbox / "a.xlsx") == "mask"
    assert act(inbox / "notes.zip") == "mask"
    assert act(ws_m / "x" / "a_masked.xlsx") == "allow"
    assert act(ws_r / "x" / "a.xlsx") == "deny"
    assert act(tmp / "data" / "api_key") == "deny"
    assert act(inbox / "script.py") == "allow"


def test_errors_fail_closed(env):
    c, app, tmp, inbox = env
    assert c.post("/api/v1/mask", json={"path": "relative.xlsx"}).status_code == 400
    assert c.post("/api/v1/mask", json={"path": str(inbox / "missing.xlsx")}).status_code == 404
    (inbox / "tool.exe").write_bytes(b"MZ")
    assert c.post("/api/v1/mask", json={"path": str(inbox / "tool.exe")}).status_code == 415
    assert c.post("/api/v1/mask", json={"path": str(tmp / "data" / "api_key")}).status_code == 403
    res = Path(app.state.workspace["results"]) / "p" / "real.txt"
    res.parent.mkdir(parents=True)
    res.write_text("Ravi Kumar 9876543210")
    assert c.post("/api/v1/mask", json={"path": str(res)}).status_code == 403
    (inbox / "broken.docx").write_bytes(b"not a docx")
    r = c.post("/api/v1/mask", json={"path": str(inbox / "broken.docx")})
    assert r.status_code == 422 and not any(Path(app.state.workspace["masked"]).rglob("*.docx"))
    (inbox / "r.txt").write_text("PER_X result")
    bad = c.post("/api/v1/unmask", json={"path": str(inbox / "r.txt"), "output_dir": app.state.workspace["masked"]})
    assert bad.status_code == 400


def test_zip_items_and_failures_without_names_leaking(env):
    c, app, _, inbox = env
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("Resume_Ravi_Kumar.txt", "Ravi Kumar, mobile 9876543210, ravi.k@gmail.com")
        z.writestr("data.xlsx", ALL["sample.xlsx"]())
        z.writestr("setup.exe", b"MZ")
    (inbox / "batch.zip").write_bytes(b.getvalue())
    body = c.post("/api/v1/mask", json={"path": str(inbox / "batch.zip")}).json()
    assert body["status"] == "partial"
    st = [i["status"] for i in body["items"]]
    assert st.count("masked") == 2 and st.count("failed") == 1
    assert not no_pii(json.dumps(body)) and "Ravi" not in json.dumps(body)


def test_activity_log_records_tool_file_and_versions(env):
    c, app, tmp, inbox = env
    src = inbox / "accounts.xlsx"
    src.write_bytes(ALL["sample.xlsx"]())
    hdr = {"X-Client": "claude-code", "X-Tool": "Read", "X-Session": "s-1"}
    m = c.post("/api/v1/mask", json={"path": str(src)}, headers=hdr).json()
    out = tmp / "out.xlsx"
    out.write_bytes(Path(m["masked_path"]).read_bytes())
    c.post("/api/v1/unmask", json={"path": str(out)}, headers={**hdr, "X-Tool": "mcp:unmask_file"})
    c.post("/api/v1/check", json={"path": str(Path(app.state.workspace["results"]) / "x.xlsx")}, headers={**hdr, "X-Tool": "Bash"})
    c.post("/api/v1/events", json={"action": "blocked", "path": "/x/y.csv", "reason": "cat of unmasked file"}, headers=hdr)
    ui = TestClient(app)
    assert ui.get("/api/activity").status_code == 401  # API key does not open the UI API
    log = ui.get("/api/activity", headers={"X-PII-Token": app.state.token}).json()
    rows = {(r["action"], r["tool"]): r for r in log["items"]}
    mk = rows[("mask", "Read")]
    assert mk["path"] == str(src) and mk["status"] == "masked" and mk["session"] == "s-1"
    assert mk["source"]["kind"] == "original" and mk["result"]["kind"] == "masked" and mk["detail"]["values_masked"] > 5
    um = rows[("unmask", "mcp:unmask_file")]
    assert um["source"]["kind"] == "ai_result" and um["result"]["kind"] == "unmasked" and um["detail"]["restored"] > 0
    assert rows[("check", "Bash")]["status"] == "blocked" and rows[("hook", "Read")]["detail"]["reason"]
    assert log["counts"]["blocked"] == 2
    assert "Claude activity" in ui.get("/activity").text


def test_policy_and_unmask_location(env, monkeypatch):
    c, app, tmp, inbox = env
    pol = c.get("/api/v1/health").json()["policy"]
    assert ".xlsx" in pol["always_mask"] and ".md" in pol["mask_in_protected"]
    (inbox / "r.txt").write_text("PER_X result")
    bad = c.post("/api/v1/unmask", json={"path": str(inbox / "r.txt"), "output_dir": str(tmp / "elsewhere")})
    assert bad.status_code == 400  # real values may only be written to the results folder
    assert (Path(app.state.workspace["results"]) / ".ignore").read_text().strip().endswith("*")


def test_text_files_masked_only_in_protected_folders(tmp_path, monkeypatch):
    prot = tmp_path / "Clients"
    prot.mkdir()
    monkeypatch.setenv("PII_MASKER_PROTECTED_DIRS", str(prot))
    monkeypatch.setenv("PII_MASKER_WORKSPACE", str(tmp_path / "ws"))
    app = create_app(tmp_path / "data", port=8765)
    c = TestClient(app, headers={"X-API-Key": app.state.api_key})
    act = lambda p: c.post("/api/v1/check", json={"path": str(p)}).json()["action"]  # noqa: E731
    assert act(prot / "notes.md") == "mask" and act(tmp_path / "code" / "README.md") == "allow"
    assert act(tmp_path / "code" / "data.csv") == "mask"


def test_plugin_policy_matches_server(env, monkeypatch):
    import importlib
    import sys as _sys

    c, app, tmp, inbox = env
    conn = tmp / "connection.json"
    conn.write_text(json.dumps({"policy": app.state.policy}))
    monkeypatch.setenv("PII_MASKER_CONNECTION", str(conn))
    _sys.path.insert(0, str(Path(__file__).parents[1] / "claude-plugin" / "plugins" / "pii-masker" / "scripts"))
    pc = importlib.reload(importlib.import_module("pii_common"))
    ws_m, ws_r = Path(app.state.workspace["masked"]), Path(app.state.workspace["results"])
    paths = [inbox / "a.xlsx", inbox / "a.md", inbox / "b.zip", ws_m / "x" / "a.xlsx.md", ws_r / "p" / "a.xlsx",
             tmp / "data" / "vault.db", Path.home() / "Downloads" / "notes.txt", Path.home() / "Downloads" / "x.py"]
    for p in paths:
        assert pc.classify(p)[0] == c.post("/api/v1/check", json={"path": str(p)}).json()["action"], p
    assert pc.classify(conn)[0] == "deny"


def test_refresh_retires_product_names_but_old_results_still_unmask(env):
    c, app, tmp, inbox = env
    store = app.state.store if hasattr(app.state, "store") else None
    from pii_masker.formats import handler_for

    src = inbox / "notes.txt"
    src.write_text("Ravi Kumar Subramanian presented Zoho Cliq to the team.\n")
    body = c.post("/api/v1/mask", json={"path": str(src), "project": "Old rules"}).json()
    pid = body["project"]["id"]
    # simulate an older project: the product name was masked as a person
    from pii_masker.app import create_app  # noqa: F401
    st = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/projects/{pid}/refresh")
    assert st
    import asyncio

    vault = None
    for cell in (st.__closure__ or ()):
        obj = cell.cell_contents
        if hasattr(obj, "vault") and hasattr(obj, "refresh_masking"):
            vault = obj.vault(pid)
            store = obj
    old = vault.token_for("PER", "Zoho Cliq")
    vault.save()
    ai = inbox / "result.txt"
    ai.write_text(f"Summary: {old} demo went well.\n")
    r = asyncio.run(st(pid))
    assert r["retired"] >= 1 and r["remasked"] >= 1 and not r["failed"]
    doc = store.documents(pid)[0]
    masked = [v for v in doc["versions"] if v["kind"] == "masked"][-1]
    _, data = store.read_version(masked["id"])
    text = handler_for("x.txt").extract_text(data)
    assert "Zoho Cliq" in text and "Ravi" not in text
    # the old placeholder still unmasks
    res = store.add_ai_result(pid, "result.txt", ai.read_bytes())
    un = [v for v in res["versions"] if v["kind"] == "unmasked"][-1]
    _, out = store.read_version(un["id"])
    assert b"Zoho Cliq demo" in out


def test_plugin_switch_off_by_default(env, monkeypatch):
    import importlib
    import subprocess
    import sys as _sys

    c, app, tmp, inbox = env
    conn = tmp / "connection.json"
    conn.write_text(json.dumps({"policy": app.state.policy}))
    monkeypatch.setenv("PII_MASKER_CONNECTION", str(conn))
    scripts = Path(__file__).parents[1] / "claude-plugin" / "plugins" / "pii-masker" / "scripts"
    from pii_masker import plugin_switch as ps

    def hook(ev):
        r = subprocess.run([_sys.executable, str(scripts / "pii_hook.py")], input=json.dumps(ev), capture_output=True, text=True)
        return r.stdout

    read = {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": str(inbox / "a.xlsx")}}
    assert not ps.is_enabled() and hook(read) == ""  # off by default: hook lets the read through unchanged
    ps.set_enabled(True)
    assert ps.is_enabled() and '"deny"' in hook(read)  # on: masking required, and no server here, so fail closed
    flip = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "python -m pii_masker plugin off"}}
    assert '"deny"' in hook(flip)  # only the user can turn it off
    write = {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": str(ps.settings_path())}}
    assert '"deny"' in hook(write)
    ps.set_enabled(False)
    assert hook(flip) == ""
    _sys.path.insert(0, str(scripts))
    pc = importlib.reload(importlib.import_module("pii_common"))
    assert pc.classify(ps.settings_path())[0] == "deny"


def _store(app):
    ep = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/projects/{pid}/refresh")
    return next(c.cell_contents for c in ep.__closure__ if hasattr(c.cell_contents, "keep_unmasked"))


def test_keep_unmasked_leaves_chosen_values_as_text(env):
    c, app, tmp, inbox = env
    from pii_masker.formats import handler_for

    src = inbox / "people.csv"
    src.write_text("Name,Email,Note\nRavi Kumar Subramanian,ravi.k@example.com,Ravi called Meena Iyer\n"
                   "Meena Iyer,meena.iyer@example.com,ok\n")
    body = c.post("/api/v1/mask", json={"path": str(src), "project": "Keep test"}).json()
    pid = body["project"]["id"]
    store = _store(app)
    ents = {e["value"]: e for e in store.entities(pid)}
    did = store.documents(pid)[0]["id"]
    old = ents["Ravi Kumar Subramanian"]["token"]
    nv = store.keep_unmasked(did, [old])
    assert nv["kind"] == "masked" and nv["report"]["leak_check"]["passed"]
    text = handler_for("x.csv").extract_text(store.read_version(nv["id"])[1])
    assert "Ravi Kumar Subramanian" in text and "Ravi called" in text  # full name and its free part
    assert "Meena" not in text and "example.com" not in text           # everything else still masked
    assert "Ravi Kumar Subramanian" in store.project(pid)["dictionary"]["allow"]
    # the old placeholder still unmasks
    res = store.add_ai_result(pid, "r.txt", f"Top: {old}\n".encode())
    un = [v for v in res["versions"] if v["kind"] == "unmasked"][-1]
    assert b"Ravi Kumar Subramanian" in store.read_version(un["id"])[1]
    with pytest.raises(Exception):
        store.keep_unmasked(did, [old])  # already unmasked


def test_always_mask_chosen_text_and_undo_never_mask(env):
    c, app, tmp, inbox = env
    from pii_masker.formats import handler_for

    src = inbox / "visit.txt"
    src.write_text("Visit notes\nPatient: Meena Iyer\nWard: Lotus Block\n12 Lake View\nRoad, Velachery\nResult: normal\n")
    body = c.post("/api/v1/mask", json={"path": str(src), "project": "Always test"}).json()
    pid = body["project"]["id"]
    store = _store(app)
    did = store.documents(pid)[0]["id"]
    text = lambda vid: handler_for("x.txt").extract_text(store.read_version(vid)[1])  # noqa: E731
    # chosen text (one spanning a line break) is masked as a new version
    nv = store.always_mask(did, [{"term": "Lotus Block", "type": "ORG"}, {"term": "12 Lake View Road", "type": "ADR"}])
    out = text(nv["id"])
    assert "Lotus Block" not in out and "Lake View" not in out and "Result: normal" in out
    assert nv["report"]["leak_check"]["passed"]
    deny = {d["term"]: d["type"] for d in store.project(pid)["dictionary"]["deny"]}
    assert deny == {"Lotus Block": "ORG", "12 Lake View Road": "ADR"}
    # a value kept unmasked by mistake is masked again with its old placeholder
    tok = next(e["token"] for e in store.entities(pid) if e["value"] == "Meena Iyer")
    store.keep_unmasked(did, [tok])
    nv = store.always_mask(did, [{"term": "Meena  Iyer", "type": "PER"}])
    assert tok in text(nv["id"]) and "Meena" not in text(nv["id"])
    assert "Meena Iyer" not in store.project(pid)["dictionary"]["allow"]
    with pytest.raises(Exception):
        store.always_mask(did, [{"term": " x "}])


def test_text_in_box_reads_the_original_pdf(env):
    import fitz

    c, app, tmp, inbox = env
    pdf = fitz.open()
    pg = pdf.new_page(width=300, height=200)
    pg.insert_text((20, 40), "Report for Lotus Clinic", fontsize=12)
    pg.insert_text((20, 80), "Haemoglobin 13.5", fontsize=12)
    (inbox / "r.pdf").write_bytes(pdf.tobytes())
    body = c.post("/api/v1/mask", json={"path": str(inbox / "r.pdf"), "project": "Box test"}).json()
    store = _store(app)
    did = store.documents(body["project"]["id"])[0]["id"]
    assert store.text_in_box(did, 1, (90, 25, 290, 45)) == {"lines": ["Lotus Clinic"]}
    assert store.text_in_box(did, 1, (0, 0, 300, 200))["lines"] == ["Report for Lotus Clinic", "Haemoglobin 13.5"]
    nv = store.always_mask(did, [{"term": "Lotus Clinic", "type": "ORG"}])
    masked = fitz.open(stream=store.read_version(nv["id"])[1], filetype="pdf")[0].get_text()
    assert "Lotus" not in masked and "Haemoglobin 13.5" in masked


def test_review_holds_the_masked_file_until_the_user_confirms(env):
    c, app, tmp, inbox = env
    src = inbox / "visit.txt"
    src.write_text("Visit notes\nPatient: Meena Iyer\nWard: Lotus Block\nResult: normal\n")
    r = c.post("/api/v1/mask", json={"path": str(src), "project": "Review test", "review": True}).json()
    assert r["status"] == "awaiting_review" and "masked_path" not in r and "text_path" not in r
    did, url = r["document_id"], r["review_url"]
    assert url.endswith(f"/review/{did}")
    masked_root = Path(app.state.workspace["masked"])
    assert not any(p.is_file() for p in masked_root.rglob("*"))          # nothing Claude could read yet
    w = c.post(f"/api/v1/review/{did}/wait", json={"timeout": 1}).json()
    assert w["status"] == "awaiting_review"
    ui = {"X-PII-Token": app.state.token}
    page = c.get(f"/review/{did}", follow_redirects=False)
    assert page.status_code == 303 and "/preview/" in page.headers["location"] and page.headers["location"].endswith("?review=1")
    vid = page.headers["location"].split("?")[0].rsplit("/", 1)[1]
    assert c.get(f"/api/versions/{vid}/render", headers=ui).json()["review"] is True
    # the user masks something more from the preview, then confirms the new version
    nv = c.post(f"/api/documents/{did}/always-mask", headers=ui, json={"terms": [{"term": "Lotus Block", "type": "ORG"}]}).json()
    assert c.post(f"/api/documents/{did}/review", json={"decision": "confirm", "version_id": nv["id"]}).status_code == 401  # API key can't confirm
    assert c.post(f"/api/documents/{did}/review", headers=ui, json={"decision": "confirm", "version_id": nv["id"]}).json() == {"state": "confirmed"}
    w = c.post(f"/api/v1/review/{did}/wait", json={"timeout": 5}).json()
    assert w["status"] == "masked" and w["reviewed"] and w["version_id"] == nv["id"]
    text = Path(w["masked_path"]).read_text()
    assert "Lotus Block" not in text and "Meena" not in text and "Result: normal" in text
    assert c.post(f"/api/v1/review/{did}/wait", json={"timeout": 1}).status_code == 404  # answered once


def test_review_cancel(env):
    c, app, tmp, inbox = env
    src = inbox / "n.txt"
    src.write_text("Patient: Meena Iyer\n")
    did = c.post("/api/v1/mask", json={"path": str(src), "review": True}).json()["document_id"]
    assert c.post(f"/api/documents/{did}/review", headers={"X-PII-Token": app.state.token}, json={"decision": "cancel"}).json()["state"] == "cancelled"
    assert c.post(f"/api/v1/review/{did}/wait", json={"timeout": 1}).json()["status"] == "cancelled"
    assert not any(p.is_file() for p in Path(app.state.workspace["masked"]).rglob("*"))


@pytest.mark.parametrize("name", ["visit.txt", "visit.xlsx", "visit.pdf"])
def test_download_follows_the_preview_tab(env, name):
    import fitz
    import openpyxl

    from pii_masker.formats import handler_for

    c, app, tmp, inbox = env
    src = inbox / name
    if name.endswith(".txt"):
        src.write_text("Patient: Meena Iyer\nResult: normal\n")
    elif name.endswith(".xlsx"):
        wb = openpyxl.Workbook()
        wb.active.append(["Patient", "Result"])
        wb.active.append(["Meena Iyer", "normal"])
        wb.save(src)
    else:
        pdf = fitz.open()
        pg = pdf.new_page()
        pg.insert_text((50, 60), "Patient: Meena Iyer")
        pg.insert_text((50, 90), "Result: normal")
        src.write_bytes(pdf.tobytes())
    did = c.post("/api/v1/mask", json={"path": str(src), "project": "Tabs"}).json()["document_id"]
    store = _store(app)
    vers = {v["kind"]: v for v in store.document(did)["versions"]}
    tok = next(e["token"] for e in store.entities(vers["masked"]["project_id"]) if e["value"] == "Meena Iyer")
    ui = {"X-PII-Token": app.state.token}
    text = lambda b: handler_for(name).extract_text(b)  # noqa: E731
    orig = c.get(f"/api/versions/{vers['original']['id']}/download", headers=ui)
    masked = c.get(f"/api/versions/{vers['masked']['id']}/download", headers=ui)
    both = c.get(f"/api/versions/{vers['masked']['id']}/download?view=both", headers=ui)
    assert "Meena Iyer" in text(orig.content) and tok not in text(orig.content)
    assert "Meena" not in text(masked.content) and tok in text(masked.content)
    assert f"Meena Iyer [{tok}]" in " ".join(text(both.content).split())
    assert "_with_real_values" in both.headers["content-disposition"]
    assert c.get(f"/api/versions/{vers['original']['id']}/download?view=both", headers=ui).status_code >= 400
