#!/usr/bin/env python3
"""PII Masker hook for Claude Code. One script for every hook event; reads the event JSON on stdin.

PreToolUse Read        sensitive file -> mask it through the local server, swap in the masked copy (fail closed)
PreToolUse Grep/Glob   block searches of protected folders; a single sensitive file is searched as its masked copy
PreToolUse Bash        block commands that name sensitive files or folders that hold real PII
PreToolUse Write/Edit  block writes to the PII Masker switch, connection file and folders that hold real PII
UserPromptSubmit       block @-mentions of sensitive files unless Claude Code is set to read them through the Read tool

Everything above runs only while the user has turned masking on (off by default); when off, every request passes unchanged.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pii_common as pc  # noqa: E402

HOW = ("Read the file with the Read tool (PII Masker gives you a masked copy automatically) or call the mask_file tool "
       "and work on the masked_path it returns.")


def out(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj))
    sys.exit(0)


def deny(reason: str, ev: dict, path: str | None = None) -> None:
    pc.report_event("blocked", path, reason, tool=ev.get("tool_name") or ev.get("hook_event_name", ""), session=ev.get("session_id", ""))
    out({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                "permissionDecisionReason": "PII Masker: " + reason}})


def absolute(p: str, cwd: str) -> str:
    p = os.path.expanduser(p)
    return p if os.path.isabs(p) else os.path.join(cwd or os.getcwd(), p)


def mask(path: str, ev: dict) -> dict:
    """Mask through the server. Returns the API answer or denies (fail closed)."""
    try:
        res = pc.call("POST", "/mask", {"path": path, "review": pc.review_enabled()}, tool=ev.get("tool_name", ""),
                      session=ev.get("session_id", ""))
    except pc.ServerError as e:
        deny(f"this file must be masked before you can read it, and masking failed: {e}", ev, path)
    if res.get("status") == "already_masked":
        return {"read": res["masked_path"]}
    waiting = [i for i in res.get("items", []) if i.get("status") == "awaiting_review"]
    if waiting:  # the user checks the masking first; Claude reads the masked copy wait_for_review returns
        listing = "\n".join(f"- document_id {i['document_id']}: review_url {i['review_url']}" for i in waiting)
        deny(f"this file was masked and is waiting for the user's review.\n{listing}\n{pc.REVIEW_HOW} "
             "Then read the text_path (or masked_path) that wait_for_review returns.", ev, path)
    ok = [i for i in res.get("items", []) if i.get("status") == "masked"]
    if len(res.get("items", [])) == 1 and ok:
        it = ok[0]
        return {"read": it.get("text_path") or it["masked_path"], "item": it}
    if ok:  # archive: several masked files
        listing = "\n".join(f"- {i.get('text_path') or i['masked_path']}" for i in ok)
        failed = len(res["items"]) - len(ok)
        deny(f"this archive was masked into {len(ok)} file(s){f' ({failed} could not be masked)' if failed else ''}. "
             f"Read these masked copies instead:\n{listing}", ev, path)
    errs = "; ".join(i.get("error", "") for i in res.get("items", []) if i.get("error"))
    deny(f"the file could not be masked safely, so it was not shared ({errs or res.get('status')}).", ev, path)


def context_note(item: dict | None) -> str:
    conn = pc.connection()
    res = (conn.get("workspace") or {}).get("results", "the results folder")
    lines = ["PII Masker: this is a MASKED copy. Placeholders (a type prefix such as PER_ ORG_ EML_ PHN_ and random letters/digits "
             "of varying length, e.g. PER_m9wxrczbjkszj) stand for real values that stay on this "
             "computer. Keep every placeholder exactly as written, same upper/lower case, in anything you produce."]
    if item:
        r = item.get("report") or {}
        lines.append(f"{r.get('values_masked', 0)} values were masked; same-format masked file: {item['masked_path']}.")
    lines.append(f"Write output files under {pc.policy().get('masked_dir') or 'the masked workspace'}/output, then call "
                 f"the unmask_file tool to create the real version. Never read files in {res}.")
    return " ".join(lines)


def on_read(ev: dict) -> None:
    ti = ev.get("tool_input") or {}
    path = ti.get("file_path")
    if not path:
        return
    action, reason = pc.classify(path)
    if action == "allow":
        return
    if action == "deny":
        deny(f"reading this file is not allowed: {reason}.", ev, path)
    m = mask(path, ev)
    out({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                "permissionDecisionReason": "PII Masker: reading the masked copy",
                                "updatedInput": {**ti, "file_path": m["read"]},
                                "additionalContext": context_note(m.get("item"))}})


def on_search(ev: dict) -> None:
    ti = ev.get("tool_input") or {}
    target = absolute(ti.get("path") or ev.get("cwd") or os.getcwd(), ev.get("cwd", ""))
    if os.path.isfile(target):
        action, reason = pc.classify(target)
        if action == "deny":
            deny(f"searching this file is not allowed: {reason}.", ev, target)
        if action == "mask" and ev.get("tool_name") == "Grep":
            m = mask(target, ev)
            out({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                        "updatedInput": {**ti, "path": m["read"]},
                                        "additionalContext": context_note(m.get("item"))}})
        return
    why = pc.protected_scope(target)
    if why:
        deny(f"search blocked: {why}. Ask the user for the exact file path, then read it with the Read tool.", ev, target)


SHELL_SPLIT = re.compile(r"[;&|<>()`$\n]+")


def on_write(ev: dict) -> None:
    ti = ev.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path")
    if path:
        action, reason = pc.classify(absolute(path, ev.get("cwd", "")))
        if action == "deny":
            deny(f"writing here is not allowed: {reason}.", ev, path)


def on_bash(ev: dict) -> None:
    cmd = (ev.get("tool_input") or {}).get("command") or ""
    if "/api/plugin" in cmd or re.search(r"\bpii_masker\s+plugin\b", cmd):
        deny("only the user can turn PII Masker masking on or off.", ev)
    cwd = ev.get("cwd") or os.getcwd()
    try:
        tokens = shlex.split(cmd, posix=True)
    except ValueError:
        tokens = cmd.split()
    words = []
    for t in tokens:
        words += [w for w in SHELL_SPLIT.split(t) if w]
        if "=" in t:  # VAR=path or --opt=path
            words.append(t.split("=", 1)[1])
    pol = pc.policy()
    # relative paths may refer to the session folder or to any folder the command cd's / pushd's into
    bases = [cwd] + [absolute(words[i + 1], cwd) for i, w in enumerate(words[:-1]) if w in ("cd", "pushd")]
    for w in words:
        if w.startswith("-") or "://" in w:
            continue
        cands = []
        for b in ([cwd] if os.path.isabs(os.path.expanduser(w)) else bases):
            full = absolute(w, b)
            cands += glob.glob(full) if any(c in w for c in "*?[") else [full]
        for p in cands:
            action, reason = pc.classify(p, pol)
            if action == "deny":
                deny(f"this command touches a folder that holds real PII ({reason}).", ev, p)
            if action == "mask" and os.path.exists(p):
                deny(f"this command would read the unmasked file {os.path.basename(p)!r}. {HOW}", ev, p)
            if os.path.isdir(p):
                why = pc.protected_scope(p, pol)
                if why:
                    deny(f"command blocked: {why}. Ask the user for the exact file path, then read it with the Read tool.", ev, p)


MENTION = re.compile(r'(?:^|(?<=\s))@(?:"([^"]+)"|(\S+))')


def on_prompt(ev: dict) -> None:
    cwd = ev.get("cwd") or os.getcwd()
    hits = []
    for m in MENTION.finditer(ev.get("prompt") or ""):
        raw = (m.group(1) or m.group(2)).rstrip(".,;:!?)")
        p = absolute(raw, cwd)
        action, reason = pc.classify(p)
        if action != "allow" or (os.path.isdir(p) and pc.protected_scope(p)):
            hits.append((raw, action, p))
    if not hits:
        return
    if any(a == "deny" for _, a, _ in hits):
        pc.report_event("blocked", hits[0][2], "prompt mentions a folder that holds real PII", tool="@mention", session=ev.get("session_id", ""))
        out({"decision": "block", "reason": "PII Masker: this prompt mentions a file in a folder that holds real PII "
                                            "(unmasked results or the vault). It was not sent."})
    if os.environ.get("CLAUDE_CODE_DISABLE_FILE_MENTIONS", "").lower() in ("1", "true", "yes"):
        out({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext":
             "PII Masker: the files mentioned with @ contain PII. Read them with the Read tool; you will receive masked copies."}})
    names = ", ".join(f"@{r}" for r, _, _ in hits)
    pc.report_event("blocked", hits[0][2], "@-mention would attach an unmasked file", tool="@mention", session=ev.get("session_id", ""))
    out({"decision": "block", "reason":
         f"PII Masker blocked this prompt: {names} would be attached unmasked. Either write the path without '@' "
         "(Claude will read it through the masking hook), or turn on masked attachments once by adding "
         '"CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1" to the "env" section of ~/.claude/settings.json and restarting Claude Code.'})


def main() -> None:
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        ev = {}
    name, tool = ev.get("hook_event_name"), ev.get("tool_name")
    if not pc.enabled():  # turned off by the user (the default): let everything through unchanged
        return
    try:
        if name == "UserPromptSubmit":
            on_prompt(ev)
        elif name == "PreToolUse" and tool == "Read":
            on_read(ev)
        elif name == "PreToolUse" and tool in ("Grep", "Glob"):
            on_search(ev)
        elif name == "PreToolUse" and tool == "Bash":
            on_bash(ev)
        elif name == "PreToolUse" and tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            on_write(ev)
    except SystemExit:
        raise
    except Exception as e:  # fail closed
        if name == "UserPromptSubmit":
            out({"decision": "block", "reason": f"PII Masker hook error, prompt not sent: {e}"})
        deny(f"internal error in the masking hook ({type(e).__name__}: {e}); nothing was shared.", ev)


if __name__ == "__main__":
    main()
