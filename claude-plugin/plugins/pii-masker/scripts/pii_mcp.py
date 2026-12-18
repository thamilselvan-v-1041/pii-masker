#!/usr/bin/env python3
"""PII Masker MCP server (stdio, JSON-RPC, standard library only).

Tools: pii_status, mask_file, unmask_file. Every result carries masked values only; the real values never pass through.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pii_common as pc  # noqa: E402

TOOLS = [
    {"name": "pii_status",
     "description": "Check that the local PII Masker server is running, and get the masked workspace folder and read policy.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "mask_file",
     "description": ("Mask a local file (Excel, Word, PowerPoint, PDF, CSV, JSON, text, or a ZIP of these) on this computer. "
                     "Returns the path of a masked copy in the same format, plus a masked text view for Office/PDF files. "
                     "Personal data is replaced with placeholders: a type prefix (PER_, ORG_, EML_, PHN_, ...) and random letters/digits, "
                     "sized like the value (e.g. PER_m9wxrczbjkszj); `placeholders` lists each one with its type. Read and work only on the masked copy."),
     "inputSchema": {"type": "object", "required": ["path"], "properties": {
         "path": {"type": "string", "description": "Absolute path of the original file."},
         "project": {"type": "string", "description": "PII Masker project name (optional; default 'Claude workspace')."}}}},
    {"name": "unmask_file",
     "description": ("Restore real values in a file you produced from masked data (placeholders kept exactly). The real file is "
                     "written to the user's results folder on this computer; you get only counts and the location. "
                     "Never open, read or copy the unmasked file."),
     "inputSchema": {"type": "object", "required": ["path"], "properties": {
         "path": {"type": "string", "description": "Absolute path of your output file that contains placeholders."},
         "project": {"type": "string", "description": "Same project used when masking (optional)."},
         "document_id": {"type": "string", "description": "document_id from mask_file, to file the result with its source (optional)."}}}},
]


def run_tool(name: str, args: dict) -> dict:
    if not pc.enabled():
        if name == "pii_status":
            return {"enabled": False, "message": pc.OFF_MESSAGE}
        raise pc.ServerError(pc.OFF_MESSAGE)
    if name == "pii_status":
        h = pc.call("GET", "/health", timeout=10, tool="mcp:pii_status")
        return {"enabled": True, "running": True, "detector": h.get("detector"), "masked_workspace": h["workspace"]["masked"],
                "write_outputs_to": os.path.join(h["workspace"]["masked"], "output"),
                "results_folder_never_read": h["workspace"]["results"], "policy": h.get("policy")}
    if name == "mask_file":
        body = {"path": args["path"]}
        if args.get("project"):
            body["project"] = args["project"]
        return pc.call("POST", "/mask", body, tool="mcp:mask_file")
    if name == "unmask_file":
        body = {k: args[k] for k in ("path", "project", "document_id") if args.get(k)}
        return pc.call("POST", "/unmask", body, tool="mcp:unmask_file")
    raise ValueError(f"Unknown tool {name}")


def reply(id_, result=None, error=None) -> None:
    msg = {"jsonrpc": "2.0", "id": id_}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def handle(msg: dict) -> None:
    method, id_ = msg.get("method"), msg.get("id")
    if id_ is None:  # notification
        return
    if method == "initialize":
        reply(id_, {"protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "pii-masker", "version": "0.1.0"},
                    "instructions": "Use mask_file before working on any customer file and unmask_file for results. "
                                    "Never read unmasked files."})
    elif method == "tools/list":
        reply(id_, {"tools": TOOLS})
    elif method == "tools/call":
        p = msg.get("params") or {}
        try:
            res = run_tool(p.get("name"), p.get("arguments") or {})
            reply(id_, {"content": [{"type": "text", "text": json.dumps(res, indent=1)}]})
        except (pc.ServerError, ValueError, KeyError) as e:
            reply(id_, {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True})
    elif method == "ping":
        reply(id_, {})
    else:
        reply(id_, error={"code": -32601, "message": f"Method not found: {method}"})


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            handle(json.loads(line))
        except ValueError:
            reply(None, error={"code": -32700, "message": "Parse error"})


if __name__ == "__main__":
    main()
