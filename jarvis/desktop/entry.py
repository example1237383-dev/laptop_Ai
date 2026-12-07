"""Entry point for the packaged Windows application (PyInstaller).

Starts the FastAPI server on a background thread, then opens the native
PySide6 window pointing at it. Closing the window stops the process.

Run from source with::

    python -m jarvis.desktop.entry
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser


def _pick_port(preferred: int) -> int:
    """Return ``preferred`` if free, otherwise the first free port above it."""
    for candidate in [preferred, *range(preferred + 1, preferred + 12)]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    return 0


def _serve(host: str, port: int) -> None:
    import uvicorn

    from jarvis.server.app import app

    uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False)


def _wait_until_ready(url: str, timeout: float = 25.0) -> bool:
    import urllib.error
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=2) as response:
                if response.status < 500:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    preferred = int(os.environ.get("PORT", os.environ.get("JARVIS_PORT", "3000")))
    port = _pick_port(preferred)
    if not port:
        print("No free port available for the JARVIS server.")
        return 1
    url = f"http://127.0.0.1:{port}"

    threading.Thread(target=_serve, args=("127.0.0.1", port), daemon=True, name="jarvis-server").start()
    ready = _wait_until_ready(url)

    if "--browser" in argv or not ready:
        webbrowser.open(url)
        if not ready:
            print(f"The server did not become ready at {url}. See the log in %LOCALAPPDATA%\\JARVIS\\logs.")
        # keep the process alive so the server thread survives
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0

    try:
        from jarvis.desktop.window import launch

        return launch(url)
    except Exception as exc:  # pragma: no cover - GUI dependent
        print(f"Desktop shell unavailable ({exc}); opening the browser interface.")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
