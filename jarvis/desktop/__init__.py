"""Native desktop shell (PySide6 / Qt WebEngine).

The shell is a thin, optional wrapper: the real interface is the HTML/CSS/JS
application in :mod:`jarvis.ui`, which the FastAPI server serves. Running the
shell therefore never duplicates UI logic, and the same interface is available
in a browser or on the paired phone.

Everything here imports PySide6 lazily so that headless installs (server,
Docker, tests) keep working without the GUI dependencies.
"""
from __future__ import annotations

from .window import launch, shell_available

__all__ = ["launch", "shell_available"]
