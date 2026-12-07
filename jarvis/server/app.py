"""FastAPI application factory.

The same app serves the API, the WebSockets and the JARVIS interface (desktop
shell + installable phone companion).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import get_settings_manager
from .api import router as api_router
from .state import get_state
from .ws import router as ws_router

log = logging.getLogger(__name__)

UI_DIR = Path(__file__).resolve().parent.parent / "ui"


def create_app() -> FastAPI:
    state = get_state()
    app = FastAPI(
        title="JARVIS",
        version=__version__,
        description=(
            "JARVIS personal AI assistant API: AI routing (Gemini / OpenAI-compatible / "
            "Ollama), permission-gated computer automation, voice services, encrypted "
            "phone pairing and file transfer."
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)
    app.include_router(ws_router)

    @app.middleware("http")
    async def api_token_guard(request: Request, call_next: Callable[[Request], Any]):
        """Optional LAN protection.

        Off by default on localhost; when ``api_token_required`` is enabled the
        caller must send ``X-Jarvis-Token`` (or ``?token=``) matching the value
        stored in the OS credential vault.
        """
        path = request.url.path
        try:
            settings = get_settings_manager().get()
            required = bool(getattr(settings, "api_token_required", False))
        except Exception:  # pragma: no cover - settings must not break requests
            required = False
        if required and (path.startswith("/api/") or path.startswith("/ws/")):
            if path not in {"/api/health", "/api/status"}:
                expected = get_settings_manager().secret("jarvis_api_token")
                provided = request.headers.get("x-jarvis-token") or request.query_params.get("token")
                if expected and provided != expected:
                    return JSONResponse(
                        {"detail": "API token required. Add ?token=... or the X-Jarvis-Token header."},
                        status_code=401,
                    )
        return await call_next(request)

    @app.on_event("startup")
    async def _startup() -> None:
        log.info("JARVIS %s ready (demo_mode=%s)", __version__, state.demo_mode)

    if UI_DIR.exists():
        app.mount("/", StaticFiles(directory=str(UI_DIR), html=True), name="ui")
    else:  # pragma: no cover - only if the UI folder is missing

        @app.get("/")
        def _missing_ui() -> FileResponse:  # type: ignore[valid-type]
            return JSONResponse({"detail": "UI assets not found."})  # type: ignore[return-value]

    return app


app = create_app()
