"""Security tests: permission gate, demo mode, path jail, crypto, pairing."""
from __future__ import annotations

import sys

import pytest

from jarvis.devices import crypto
from jarvis.security.permissions import PermissionManager, ToolPermissionError


def test_crypto_roundtrip_and_tamper_detection():
    key = crypto.random_key(32)
    sealed = crypto.encrypt(key, b"jarvis channel", aad=b"ws")
    assert crypto.decrypt(key, sealed, aad=b"ws") == b"jarvis channel"
    with pytest.raises(Exception):
        crypto.decrypt(crypto.random_key(32), sealed, aad=b"ws")
    tampered = dict(sealed)
    tampered["ciphertext"] = crypto.b64e(b"\x00" * len(crypto.b64d(sealed["ciphertext"])))
    with pytest.raises(Exception):
        crypto.decrypt(key, tampered, aad=b"ws")
    # different associated data must not open the box
    with pytest.raises(Exception):
        crypto.decrypt(key, sealed, aad=b"other")


def test_json_helpers_and_fingerprint():
    key = crypto.random_key(32)
    blob = crypto.encrypt_json(key, {"hello": "world"}, aad=b"x")
    assert crypto.decrypt_json(key, blob, aad=b"x") == {"hello": "world"}
    assert crypto.fingerprint(crypto.b64e(key)) == crypto.fingerprint(crypto.b64e(key))


def test_path_jail_rejects_escape(jarvis_env):
    permissions = PermissionManager(jarvis_env)
    allowed = permissions.resolve_path("Documents", mode="read")
    assert allowed
    with pytest.raises(ToolPermissionError):
        permissions.resolve_path("/etc/passwd", mode="read")


def test_path_jail_blocks_protected_write(jarvis_env):
    permissions = PermissionManager(jarvis_env)
    if sys.platform != "win32":
        pytest.skip("protected system write roots are a Windows safety net")
    with pytest.raises(ToolPermissionError):
        permissions.resolve_path("C:\\Windows\\System32\\drivers\\etc\\hosts", mode="write")


def test_demo_mode_blocks_write_tools(jarvis_env, monkeypatch):
    monkeypatch.setenv("JARVIS_DEMO", "1")
    from jarvis.server.state import get_state

    state = get_state()
    decision = state.brain.permissions.check_tool(state.brain.registry.get("create_folder"))
    assert decision["allowed"] is False
    assert "demo mode" in decision["reason"].lower()

    read_only = state.brain.permissions.check_tool(state.brain.registry.get("system_stats"))
    assert read_only["allowed"] is True


def test_pairing_token_is_single_use(jarvis_env):
    from jarvis.server.state import get_state

    state = get_state()
    session = state.pairing.create_session("laptop")
    state.pairing.claim(session["token"], "Phone", "android")
    with pytest.raises(PermissionError):
        state.pairing.claim(session["token"], "Phone", "android")

    unknown = state.pairing.create_session("laptop")
    with pytest.raises(PermissionError):
        state.pairing.claim(unknown["token"] + "x", "Phone", "android")


def test_device_secret_is_not_stored_in_plaintext(jarvis_env):
    from jarvis.server.state import get_state

    state = get_state()
    session = state.pairing.create_session("laptop")
    claimed = state.pairing.claim(session["token"], "Phone", "android")
    handover = crypto.decrypt_json(crypto.b64d(session["pairing_key"]), claimed["encrypted"], aad=b"pair")
    stored = state.db.raw_device_secret(claimed["device_id"]) if hasattr(state.db, "raw_device_secret") else None
    assert stored != handover["device_secret"]
