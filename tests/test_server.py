"""End-to-end API tests against the real FastAPI app."""
from __future__ import annotations

import io

from jarvis.devices import crypto


def test_health_and_status(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["app"] == "JARVIS"

    status = client.get("/api/status").json()
    assert status["snapshot"]["platform"]
    assert "ai" in status and "system" in status
    assert status["system"]["cpu_percent"] >= 0
    assert isinstance(status["devices"], list)


def test_interface_is_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "JARVIS" in page.text
    assert "reactor" in page.text
    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.json()["short_name"] == "JARVIS"


def test_tools_listing_marks_read_only(client):
    payload = client.get("/api/tools").json()
    names = {tool["name"] for tool in payload["tools"]}
    assert {"system_stats", "open_app", "read_pdf", "screenshot"} <= names
    stats = next(tool for tool in payload["tools"] if tool["name"] == "system_stats")
    assert stats["read_only"] is True


def test_read_only_tool_runs_without_confirmation(client, jarvis_env):
    result = client.post("/api/tools/system_stats", json={"args": {}}).json()
    assert result["status"] == "ok"
    assert result["data"]["cpu_percent"] >= 0


def test_dangerous_tool_requires_confirmation_then_denies(client, jarvis_env):
    root = jarvis_env.get().roots[0]
    root.mkdir(parents=True, exist_ok=True)
    victim = root / "jarvis-delete-me.txt"
    victim.write_text("keep me", encoding="utf-8")

    pending = client.post("/api/tools/delete_file", json={"args": {"path": str(victim)}}).json()
    assert pending["status"] == "needs_confirmation"
    assert pending["token"]

    denied = client.post("/api/confirm", json={"token": pending["token"], "approve": False}).json()
    assert denied.get("status") in {"denied", "cancelled"}
    assert victim.exists()


def test_emergency_stop_blocks_actions(client, jarvis_env):
    client.post("/api/emergency-stop", json={"active": True})
    result = client.post("/api/tools/create_folder", json={"args": {"path": "blocked"}}).json()
    assert result["status"] == "denied"
    assert "Emergency stop" in result["summary"]
    client.post("/api/emergency-stop", json={"active": False})
    assert client.post("/api/tools/system_stats", json={"args": {}}).json()["status"] == "ok"


def test_memory_reminders_and_tasks(client):
    client.post("/api/memory", json={"key": "preferred_editor", "value": "VS Code"})
    facts = client.get("/api/memory").json()["facts"]
    assert any(fact["key"] == "preferred_editor" for fact in facts)

    reminder = client.post("/api/reminders", json={"text": "stand up", "due_at": None}).json()["reminder"]
    assert reminder["text"] == "stand up"
    assert any(item["id"] == reminder["id"] for item in client.get("/api/reminders").json()["reminders"])

    task = client.post("/api/tasks", json={"title": "write tests", "priority": "high"}).json()["task"]
    done = client.post(f"/api/tasks/{task['id']}/done").json()["task"]
    assert done["status"] in {"done", "completed"}


def test_pairing_claim_authenticates_device(client):
    session = client.post("/api/pairing/session", json={"label": "test"}).json()
    assert session["token"] and session["pairing_key"]

    claimed = client.post(
        "/api/pairing/claim",
        json={"token": session["token"], "device_name": "Pixel 8", "platform": "android"},
    ).json()
    assert claimed["device_id"]

    # the hand-over payload is encrypted with the pairing key from the QR code
    pairing_key = crypto.b64d(session["pairing_key"])
    handover = crypto.decrypt_json(pairing_key, claimed["encrypted"], aad=b"pair")
    device_id, secret = handover["device_id"], handover["device_secret"]

    me = client.get("/api/device/me", headers={"X-Device-Id": device_id, "X-Device-Secret": secret})
    assert me.status_code == 200
    assert me.json()["device"]["name"] == "Pixel 8"

    key = client.get(
        "/api/device/channel-key", headers={"X-Device-Id": device_id, "X-Device-Secret": secret}
    ).json()
    assert key["fingerprint"]

    # reusing a pairing token must fail, and a bad secret must be rejected
    assert client.post("/api/pairing/claim", json={"token": session["token"], "device_name": "x"}).status_code == 400
    assert client.get("/api/device/me", headers={"X-Device-Id": device_id, "X-Device-Secret": "wrong"}).status_code == 401

    revoked = client.delete(f"/api/devices/{device_id}").json()
    assert revoked["revoked"] is True


def test_file_transfer_roundtrip(client):
    upload = client.post(
        "/api/transfers",
        files={"file": ("notes.txt", io.BytesIO(b"hello from the phone"), "text/plain")},
        data={"note": "from test"},
    ).json()["transfer"]
    assert upload["size"] == len(b"hello from the phone")

    listed = client.get("/api/transfers").json()["transfers"]
    assert any(item["id"] == upload["id"] for item in listed)
    assert client.delete(f"/api/transfers/{upload['id']}").json()["deleted"] is True


def test_settings_update_never_returns_secret_values(client):
    response = client.put("/api/settings", json={"values": {"personality": "Be terse.", "language": "en-IN"}}).json()
    assert response["settings"]["personality"] == "Be terse."
    assert "gemini_api_key" not in response["settings"]
    hints = response["secrets"]
    assert isinstance(hints, list) and hints
    assert all("name" in hint for hint in hints)


def test_chat_without_provider_is_honest(client):
    """With no API key and no Ollama, JARVIS must say so instead of inventing an answer."""
    reply = client.post("/api/chat", json={"message": "What is the capital of France?"}).json()
    text = reply["reply"].lower()
    assert text
    assert "provider" in reply or "provider" in text or "key" in text or "offline" in text


def test_audit_log_records_actions(client):
    client.post("/api/tools/system_stats", json={"args": {}})
    events = client.get("/api/audit?limit=20").json()["events"]
    assert any(event["event"].startswith("tool:") for event in events)
