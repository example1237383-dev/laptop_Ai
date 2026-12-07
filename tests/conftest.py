"""Test fixtures: every test gets an isolated data directory and fresh state."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def jarvis_env(tmp_path, monkeypatch):
    """Point JARVIS at a throwaway data directory and reset singletons."""
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("JARVIS_DEMO", "0")
    monkeypatch.setenv("JARVIS_AI_MODE", "offline")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("JARVIS_API_TOKEN", raising=False)

    from jarvis.config import get_settings_manager
    from jarvis.memory.db import reset_databases
    from jarvis.server.state import reset_state

    import jarvis.config as config_module
    import jarvis.security.secrets as secrets_module

    reset_state()
    reset_databases()
    secrets_module._store = None
    config_module._manager = None
    yield get_settings_manager()
    reset_state()
    reset_databases()
    secrets_module._store = None
    config_module._manager = None


@pytest.fixture()
def state(jarvis_env):
    from jarvis.server.state import get_state

    return get_state()


@pytest.fixture()
def client(jarvis_env):
    from fastapi.testclient import TestClient

    from jarvis.server.app import create_app

    with TestClient(create_app()) as test_client:
        yield test_client
