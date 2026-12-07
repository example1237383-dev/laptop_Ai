"""ASGI entry point.

``uvicorn app:app`` (used by the Docker image and by ``scripts/serve.sh``) and
``python -m jarvis`` both end up here.
"""
from __future__ import annotations

from jarvis.server.app import app, create_app  # noqa: F401

__all__ = ["app", "create_app"]
