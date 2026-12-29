"""Shared helpers for the PII Masker Claude Code plugin (standard library only, Python 3.9+).

Reads the connection file written by the local PII Masker server (~/.pii-masker/connection.json) and talks to its
/api/v1. Everything fails closed: if the server cannot be reached, sensitive files are not let through.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

CONNECTION = Path(os.environ.get("PII_MASKER_CONNECTION") or Path.home() / ".pii-masker" / "connection.json")
# On/off switch written by the PII Masker app (Claude activity page, or `python3 -m pii_masker plugin on|off`).
SWITCH = CONNECTION.parent / "plugin.json"
OFF_MESSAGE = ("PII Masker masking is turned off. The user can turn it on on the app's Claude activity page "
               "or with `python3 -m pii_masker plugin on`.")

# Used only until the server has written its own policy into the connection file.
DEFAULT_POLICY = {
    "always_mask": [".csv", ".docm", ".docx", ".eml", ".pdf", ".pptm", ".pptx", ".rtf", ".tsv", ".xlsm", ".xlsx", ".zip"],
    "mask_in_protected": [".htm", ".html", ".json", ".log", ".markdown", ".md", ".text", ".txt", ".xml"],
    "protected_dirs": [str(Path(d).expanduser()) for d in ("~/Downloads", "~/Documents", "~/Desktop")],
    "deny_dirs": [],
    "masked_dir": None,
}


class ServerError(Exception):
    pass


def connection() -> dict:
    try:
        return json.loads(CONNECTION.read_text())
    except (OSError, ValueError):
        return {}


def enabled() -> bool:
    """Off unless the user turned it on. A missing or unreadable switch file means off."""
    try:
        return json.loads(SWITCH.read_text()).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        return False


def review_enabled() -> bool:
    """The user checks every masked file in the app before Claude gets it. On unless the switch file says "review": false."""
    try:
        return json.loads(SWITCH.read_text()).get("review", True) is not False
    except (OSError, ValueError, AttributeError):
        return True


REVIEW_HOW = ("Open review_url in the built-in browser (the Browser pane: preview_start or navigate with that url) so the user can "
              "check the masking. After opening it, never take screenshots of that tab, read its text or click or type in it (read_page, get_page_text, find, javascript, computer): "
              "it shows the user's real values. Tell the user to check the masked file there and press Confirm, then call the "
              "wait_for_review tool with the document_id and wait. Work on the file only after it returns status 'masked'.")


def policy() -> dict:
    p = dict(DEFAULT_POLICY)
    p.update(connection().get("policy") or {})
    p["deny_dirs"] = list(p.get("deny_dirs") or [])
    return p


def _real(p) -> Path:
    try:
        return Path(p).expanduser().resolve()
    except (OSError, RuntimeError):
        return Path(os.path.abspath(os.path.expanduser(str(p))))


def inside(p, root) -> bool:
    if not root:
        return False
    try:
        _real(p).relative_to(_real(root))
        return True
    except ValueError:
        return False


def classify(path, pol: dict | None = None) -> tuple[str, str]:
    """-> (action, reason); action is allow | mask | deny. Mirrors the server's /check."""
    pol = pol or policy()
    p = _real(path)
    if p == _real(CONNECTION):
        return "deny", "this file holds the PII Masker API key"
    if p == _real(SWITCH):
        return "deny", "this file is the user's on/off switch for PII Masker; only the user changes it"
    for d in pol["deny_dirs"]:
        if inside(p, d):
            return "deny", "this folder holds real PII (unmasked results, the vault or the API key) and is never readable by AI"
    if pol.get("masked_dir") and inside(p, pol["masked_dir"]):
        return "allow", "masked workspace"
    ext = p.suffix.lower()
    if ext in pol["always_mask"]:
        return "mask", f"{ext} files are always masked before AI reads them"
    if ext in pol["mask_in_protected"] and any(inside(p, d) for d in pol["protected_dirs"]):
        return "mask", f"{ext} file inside a protected folder"
    return "allow", ""


def protected_scope(path, pol: dict | None = None) -> str | None:
    """Reason to block a directory-wide search or listing, or None."""
    pol = pol or policy()
    p = _real(path)
    for d in pol["deny_dirs"]:
        if inside(p, d):
            return "this folder holds real PII and is never readable by AI"
    for d in pol["protected_dirs"]:
        if inside(p, d):
            return f"{d} is a protected folder: its files and file names may contain PII"
        if inside(d, p):
            return f"searching {p} would include the protected folder {d}"
    return None


def call(method: str, endpoint: str, body: dict | None = None, timeout: float = 280, tool: str = "", session: str = "") -> dict:
    conn = connection()
    if not conn.get("url") or not conn.get("api_key"):
        raise ServerError("PII Masker is not set up on this computer (no connection file). Start the PII Masker app.")
    req = urllib.request.Request(conn["url"] + endpoint, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + conn["api_key"], "Content-Type": "application/json",
                                          "X-Client": "claude-code", "X-Tool": tool, "X-Session": session})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except ValueError:
            detail = None
        if isinstance(detail, dict):
            detail = detail.get("message")
        raise ServerError(f"PII Masker refused the request ({e.code}): {detail or e.reason}") from None
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise ServerError(f"PII Masker is not running or not reachable ({getattr(e, 'reason', e)}). Start the PII Masker app.") from None


def report_event(action: str, path: str | None, reason: str, tool: str = "", session: str = "") -> None:
    """Best effort: show hook decisions in the app's Claude activity page."""
    try:
        call("POST", "/events", {"action": action, "path": path, "reason": reason}, timeout=3, tool=tool, session=session)
    except ServerError:
        pass
