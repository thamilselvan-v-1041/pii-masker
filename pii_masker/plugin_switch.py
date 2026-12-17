"""On/off switch for the Claude Code plugin, kept next to the connection file (~/.pii-masker/plugin.json).

The server turns masking on when it starts and off when it stops (see __main__). While it runs, the user can turn
it off and on from the web page header, the Claude activity page or `python3 -m pii_masker plugin on|off|status`.
When off, the plugin's hooks let every request through unchanged and its MCP tools answer that masking is off.
The plugin itself never writes it.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def connection_path() -> Path:
    return Path(os.environ.get("PII_MASKER_CONNECTION") or Path.home() / ".pii-masker" / "connection.json")


def settings_path() -> Path:
    return connection_path().parent / "plugin.json"


def is_enabled() -> bool:
    try:
        return json.loads(settings_path().read_text()).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        return False


def set_enabled(on: bool) -> dict:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = {"enabled": bool(on), "changed_at": int(time.time())}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(info, f, indent=2)
    return info
