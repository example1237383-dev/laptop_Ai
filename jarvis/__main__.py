"""Run the JARVIS server: ``python -m jarvis``."""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import webbrowser


def _free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            return 8000


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS personal AI assistant server")
    parser.add_argument("--host", default=os.environ.get("JARVIS_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", os.environ.get("JARVIS_PORT", "8000"))))
    parser.add_argument("--no-browser", action="store_true", help="do not open the interface automatically")
    parser.add_argument("--reload", action="store_true", help="auto-reload on code changes (development)")
    parser.add_argument("--desktop", action="store_true", help="also open the native PySide6 window")
    args = parser.parse_args(argv)

    import uvicorn

    from . import __version__
    from .devices import local_ip_addresses
    from .server.app import app

    port = _free_port(args.port) if args.host in {"127.0.0.1", "localhost"} else args.port
    ips = [ip for ip in local_ip_addresses() if not ip.startswith("127.")]
    print(f"\n  J.A.R.V.I.S  v{__version__}")
    print("  " + "-" * 46)
    print(f"  Local     : http://127.0.0.1:{port}")
    for ip in ips:
        print(f"  Phone/LAN : http://{ip}:{port}")
    print("  " + "-" * 46 + "\n")

    if args.desktop:
        def _open_window() -> None:
            try:
                from .desktop.window import launch

                launch(f"http://127.0.0.1:{port}")
            except Exception as exc:  # pragma: no cover - GUI dependent
                print(f"  Desktop shell unavailable ({exc}); use the browser interface.")
                webbrowser.open(f"http://127.0.0.1:{port}")

        threading.Timer(1.2, _open_window).start()
    elif not args.no_browser and sys.platform in {"win32", "darwin"}:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()

    uvicorn.run(app, host=args.host, port=port, log_level="info", reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
