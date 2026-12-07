"""Filesystem locations used by JARVIS.

All user data lives in a single platform-appropriate directory so that the
desktop app, the API server and the packaged (PyInstaller) build agree:

* Windows: ``%LOCALAPPDATA%\\JARVIS``
* macOS/Linux: ``~/.jarvis``

``JARVIS_DATA_DIR`` overrides the location (used by the test suite and by
portable installs).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "JARVIS"


def data_dir() -> Path:
    """Return (and create) the writable data directory."""
    override = os.environ.get("JARVIS_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(base) / APP_NAME
    else:
        path = Path.home() / (".jarvis")
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir() -> Path:
    path = data_dir() / "config"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    path = data_dir() / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def transfers_dir() -> Path:
    path = data_dir() / "transfers"
    path.mkdir(parents=True, exist_ok=True)
    return path


def screenshots_dir() -> Path:
    path = data_dir() / "screenshots"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "jarvis.db"


def web_dir() -> Path:
    """Directory holding the built-in holographic UI (served by the API).

    The interface lives in ``jarvis/ui`` next to the package so that a
    PyInstaller bundle can ship it as data (see ``jarvis.spec``).
    """
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "jarvis" / "ui" if getattr(sys, "_MEIPASS", "") else None
    if bundled and bundled.exists():
        return bundled
    return Path(__file__).resolve().parent / "ui"
