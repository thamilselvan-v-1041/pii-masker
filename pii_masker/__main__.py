"""Start the local app:  python -m pii_masker  [--port 8765] [--data ./data] [--no-browser]

Turn the Claude plugin on or off:  python -m pii_masker plugin on|off|status
"""

from __future__ import annotations

import argparse
import os
import threading
import time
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


def write_stop_key(app, data_dir: Path) -> Path:
    """A per-start key that lets stop.sh / stop.ps1 ask for a graceful stop. Kept in the data folder (mode 600),
    which the Claude plugin never reads, and never put in the connection file."""
    import secrets

    app.state.stop_key = secrets.token_urlsafe(32)
    path = data_dir / ".stop_key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(app.state.stop_key)
    return path


def write_port(data_dir: Path, port: int) -> Path:
    """The port in use, for the menu bar / tray app and stop.ps1 (the port may not be 8765)."""
    path = data_dir / ".port"
    path.write_text(str(port))
    return path


def _bindable(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            # as the server itself binds: connections the browser just closed (TIME_WAIT) do not make the port busy
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def free_port(start: int, tries: int = 50, wait: float = 8.0) -> int:
    """The first port from `start` that nothing on 127.0.0.1 is listening on. The usual port is waited for a few
    seconds first: after sleep or unlock the server stopping a moment ago may still hold it, and the address in the
    browser and in Claude should stay the same."""
    import time

    deadline = time.time() + wait
    while not _bindable(start) and time.time() < deadline:
        time.sleep(0.5)
    for port in range(start, start + tries):
        if _bindable(port):
            return port
    raise SystemExit(f"No free port between {start} and {start + tries - 1}. Stop another program or use --port.")


def running_url(data_dir: Path) -> str | None:
    """URL of a PII Masker server already running from this data folder, if any (from the connection file)."""
    import json
    import urllib.request

    path = Path(os.environ.get("PII_MASKER_CONNECTION") or Path.home() / ".pii-masker" / "connection.json")
    try:
        info = json.loads(path.read_text())
        if Path(info.get("data_dir", "")).resolve() != data_dir:
            return None
        os.kill(int(info["pid"]), 0)   # still alive?
        url = info["url"].rsplit("/api/v1", 1)[0] + "/"
        urllib.request.urlopen(url, timeout=1).close()
        return url
    except Exception:  # noqa: BLE001  (no file, other folder, process gone, not answering)
        return None


def owns_connection() -> bool:
    """True when the connection file still points at this server (another copy may have started since)."""
    import json

    path = Path(os.environ.get("PII_MASKER_CONNECTION") or Path.home() / ".pii-masker" / "connection.json")
    try:
        return json.loads(path.read_text()).get("pid") == os.getpid()
    except (OSError, ValueError, AttributeError):
        return False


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
    data_dir = Path(a.data).resolve()

    # Already running from this data folder? Don't start a second copy on the same vault.
    running = running_url(data_dir)
    if running:
        print(f"\n  PII Masker is already running at {running}\n")
        if not a.no_browser:
            webbrowser.open(running)
        return
    # Port busy (another program)? Use the next free one instead of stopping.
    port = free_port(a.port)
    if port != a.port:
        print(f"\n  Port {a.port} is in use; using port {port} instead.")
    a.port = port

    import uvicorn

    from .app import create_app

    app = create_app(a.data, a.port)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"\n  PII Masker is running locally at {url}\n  Data folder: {Path(a.data).resolve()}\n"
          f"  Claude API: {url}api/v1  (key in {Path(a.data).resolve() / 'api_key'})\n"
          f"  Masked workspace: {app.state.workspace['masked']}\n  Press Ctrl+C to stop.\n")
    write_connection(app, url, Path(a.data).resolve())
    stop_key_file = write_stop_key(app, data_dir)
    port_file = write_port(data_dir, a.port)

    from .plugin_switch import set_enabled

    set_enabled(True)   # masking follows the server: on while it runs
    print("  Claude masking: ON (turn it off in the page header)\n", flush=True)
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=a.port, log_level="warning"))
    app.state.server = server
    # uvicorn re-sends SIGTERM after its graceful shutdown; exit normally then, so the cleanup below still runs.
    import signal

    def exit_cleanly(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, exit_cleanly)
    try:
        server.run()   # returns on Ctrl+C, SIGTERM (stop.sh) or /internal/shutdown (stop.ps1), after open requests finish
    finally:
        # Let masking jobs that are still running finish, so no file is left half-masked.
        waited = 0
        while app.state.busy() and waited < 600:
            if waited == 0:
                print("  Waiting for masking in progress to finish…", flush=True)
            time.sleep(1)
            waited += 1
        if owns_connection():
            set_enabled(False)
        stop_key_file.unlink(missing_ok=True)
        port_file.unlink(missing_ok=True)
        print("  PII Masker stopped. Claude masking: OFF.", flush=True)


if __name__ == "__main__":
    main()
