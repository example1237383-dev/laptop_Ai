"""LAN auto-discovery so the phone finds the desktop without typing an IP.

The desktop listens on UDP 45789. A phone broadcasts ``JARVIS_DISCOVER`` and gets
back a small JSON description (name, port, pairing requirement). No secrets are
ever broadcast; the phone still needs a QR pairing code to connect.
"""
from __future__ import annotations

import json
import logging
import socket
import threading
from typing import Any, Callable, Dict, Optional

log = logging.getLogger(__name__)

DISCOVERY_PORT = 45789
MAGIC = "JARVIS_DISCOVER"


class DiscoveryResponder:
    def __init__(self, port: int, device_name: str = "JARVIS Desktop", extra: Optional[Callable[[], Dict[str, Any]]] = None) -> None:
        self.port = port
        self.device_name = device_name
        self.extra = extra
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", DISCOVERY_PORT))
            sock.settimeout(1.0)
        except OSError as exc:
            log.info("LAN discovery unavailable: %s", exc)
            return False
        self._sock = sock
        self._thread = threading.Thread(target=self._loop, name="jarvis-discovery", daemon=True)
        self._thread.start()
        return True

    def _loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data.startswith(MAGIC.encode("utf-8")):
                continue
            payload: Dict[str, Any] = {
                "app": "jarvis-desktop",
                "name": self.device_name,
                "port": self.port,
                "pairing_required": True,
                "version": 1,
            }
            if self.extra:
                try:
                    payload.update(self.extra())
                except Exception:  # pragma: no cover - defensive
                    pass
            try:
                self._sock.sendto(json.dumps(payload).encode("utf-8"), addr)
            except OSError:
                continue

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
