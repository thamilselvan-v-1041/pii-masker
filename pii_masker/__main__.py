"""Start the local app:  python -m pii_masker  [--port 8765] [--data ./data] [--no-browser]

Turn the Claude plugin on or off:  python -m pii_masker plugin on|off|status
"""

from __future__ import annotations

import argparse
import os
import threading
import warnings
import webbrowser
from pathlib import Path

warnings.filterwarnings("ignore", category=FutureWarning)


def write_connection(app, url: str, data_dir: Path) -> Path:
    """Tell local Claude integrations (plugin hooks, MCP) how to reach this server. Mode 600, owner only."""
    import json

    path = Path(os.environ.get("PII_MASKER_CONNECTION") or Path.home() / ".pii-masker" / "connection.json")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = {"url": url.rstrip("/") + "/api/v1", "api_key": app.state.api_key, "data_dir": str(data_dir),
            "workspace": app.state.workspace, "policy": app.state.policy, "pid": os.getpid()}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(info, f, indent=2)
    return path


def plugin_command(args: list[str]) -> None:
    """python -m pii_masker plugin on|off|status"""
    from .plugin_switch import is_enabled, set_enabled, settings_path

    cmd = (args[0] if args else "status").lower()
    if cmd in ("on", "enable"):
        set_enabled(True)
    elif cmd in ("off", "disable"):
        set_enabled(False)
    elif cmd != "status":
        raise SystemExit("Usage: python -m pii_masker plugin on|off|status")
    print(f"Claude plugin masking is {'ON' if is_enabled() else 'OFF'}  ({settings_path()})")


def main() -> None:
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "plugin":
        return plugin_command(sys.argv[2:])
    root = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description="PII Masker - local app")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PII_MASKER_PORT", "8765")))
    ap.add_argument("--data", default=os.environ.get("PII_MASKER_DATA", str(root / "data")))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--keystore", choices=["keychain", "file"], default=os.environ.get("PII_MASKER_KEYSTORE", "keychain"),
                    help="where project keys are kept (default: OS keychain)")
    a = ap.parse_args()
    os.environ["PII_MASKER_KEYSTORE"] = a.keystore

    import uvicorn

    from .app import create_app

    app = create_app(a.data, a.port)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"\n  PII Masker is running locally at {url}\n  Data folder: {Path(a.data).resolve()}\n"
          f"  Claude API: {url}api/v1  (key in {Path(a.data).resolve() / 'api_key'})\n"
          f"  Masked workspace: {app.state.workspace['masked']}\n  Press Ctrl+C to stop.\n")
    write_connection(app, url, Path(a.data).resolve())
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
