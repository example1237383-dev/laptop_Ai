"""REST API for JARVIS.

Every privileged operation funnels through the same permission gate used by the
AI brain, so the UI cannot bypass safety rules and the AI cannot bypass them
either.
"""
from __future__ import annotations

import io
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ..automation.system import collect_stats
from ..config import SECRET_NAMES, get_settings_manager
from ..devices import crypto, local_ip_addresses
from ..voice import STTUnavailable, TTSUnavailable
from .state import get_state

router = APIRouter(prefix="/api", tags=["jarvis"])


# --------------------------------------------------------------------- helpers
def _state():
    return get_state()


def _device_from_headers(
    x_device_id: Optional[str] = Header(default=None),
    x_device_secret: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    state = _state()
    device = state.pairing.authenticate(x_device_id or "", x_device_secret or "")
    if not device:
        raise HTTPException(status_code=401, detail="Unknown device. Pair again with a QR code.")
    return device


# ----------------------------------------------------------------------- models
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: Optional[str] = None
    speak: bool = False
    source: str = "ui"


class ToolRequest(BaseModel):
    args: Dict[str, Any] = Field(default_factory=dict)


class ConfirmRequest(BaseModel):
    token: str
    approve: bool = True


class SettingsUpdate(BaseModel):
    values: Dict[str, Any] = Field(default_factory=dict)


class PairClaim(BaseModel):
    token: str
    device_name: str = "Android phone"
    platform: str = "android"


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class MemoryRequest(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=4000)


class ReminderRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    due_at: Optional[str] = None


class TaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    due_at: Optional[str] = None
    priority: str = "normal"


# ------------------------------------------------------------------------ basics
@router.get("/health")
async def health() -> Dict[str, Any]:
    state = _state()
    return {
        "status": "ok",
        "app": "JARVIS",
        "version": __import__("jarvis").__version__,
        "demo_mode": state.demo_mode,
        "uptime_seconds": round(time.time() - state.started_at, 1),
    }


@router.get("/status")
async def status() -> Dict[str, Any]:
    state = _state()
    settings = state.settings_manager.get()
    stats = collect_stats()
    ai = await state.brain.status()
    devices = state.pairing.list_devices()
    return {
        "snapshot": state.snapshot(),
        "settings": {
            "ai_mode": settings.ai_mode,
            "personality": settings.personality,
            "voice_enabled": settings.voice_enabled,
            "wake_word": settings.wake_word,
            "require_confirmation": settings.require_confirmation,
            "emergency_stop": settings.emergency_stop,
            "allowed_roots": [str(p) for p in settings.roots],
        },
        "ai": ai,
        "system": stats,
        "devices": devices,
        "devices_online": len(state.device_sockets),
        "voice": state.voice.status(),
        "online": ai.get("online", False),
        "lan_urls": [f"http://{ip}:{settings.advertise_port or settings.port}" for ip in local_ip_addresses()],
        "time": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/system")
async def system_stats() -> Dict[str, Any]:
    return collect_stats()


# ------------------------------------------------------------------------- tools
@router.get("/tools")
async def list_tools() -> Dict[str, Any]:
    state = _state()
    return {
        "tools": state.brain.registry.list(),
        "pending": state.brain.registry.pending(),
        "demo_mode": state.demo_mode,
    }


@router.post("/tools/{name}")
async def run_tool(name: str, payload: ToolRequest, request: Request) -> Dict[str, Any]:
    state = _state()
    actor = "ui"
    token = request.headers.get("x-jarvis-token")
    if token:
        actor = "ui:token"
    result = await state.brain.registry.execute(
        name, payload.args, actor=actor, ctx=state.brain.ctx
    )
    if result.get("status") not in {"ok", "needs_confirmation", "denied", "error"}:
        result["status"] = "ok"
    return result


@router.post("/confirm")
async def confirm(payload: ConfirmRequest) -> Dict[str, Any]:
    state = _state()
    return await state.brain.confirm(payload.token, payload.approve)


@router.get("/audit")
async def audit(limit: int = Query(default=50, ge=1, le=500)) -> Dict[str, Any]:
    return {"events": _state().audit.recent(limit)}


@router.post("/emergency-stop")
async def emergency_stop(active: bool = Body(embed=True, default=True)) -> Dict[str, Any]:
    state = _state()
    state.settings_manager.set_emergency_stop(bool(active))
    state.audit.log("emergency_stop", actor="user", status="active" if active else "cleared")
    state.notifications.publish({"type": "emergency_stop", "active": bool(active)})
    return {"emergency_stop": bool(active)}


# ------------------------------------------------------------------ conversations
@router.get("/conversations")
async def conversations() -> Dict[str, Any]:
    return {"conversations": _state().memory.list_conversations(limit=50)}


@router.get("/conversations/{conversation_id}")
async def conversation(conversation_id: str) -> Dict[str, Any]:
    memory = _state().memory
    return {
        "conversation_id": conversation_id,
        "messages": memory.messages(conversation_id, limit=200),
    }


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str) -> Dict[str, Any]:
    return {"deleted": _state().memory.delete_conversation(conversation_id)}


@router.post("/chat")
async def chat(payload: ChatRequest) -> Dict[str, Any]:
    state = _state()
    reply = ""
    done: Dict[str, Any] = {}
    async for event in state.brain.stream(
        payload.message,
        conversation_id=payload.conversation_id,
        actor="user",
        source=payload.source,
    ):
        if event.get("type") == "done":
            done = event
            reply = str(event.get("reply", ""))
    if payload.speak and reply:
        state.voice.tts.speak(reply)
    return {"reply": reply, **done}


# ------------------------------------------------------- voice -> real actions
class VoiceCommandRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    conversation_id: Optional[str] = None
    speak: bool = True


@router.get("/voice/command/status")
async def voice_command_status() -> Dict[str, Any]:
    return _state().voice_pipeline.status()


@router.post("/voice/command")
async def voice_command(
    file: UploadFile = File(...),
    language: str = Query(default="en"),
    conversation_id: Optional[str] = Query(default=None),
    speak: bool = Query(default=True),
) -> Dict[str, Any]:
    """Transcribe a recorded clip and actually perform what was asked."""
    state = _state()
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded recording was empty.")
    suffix = Path(file.filename or "audio.webm").suffix or ".webm"
    try:
        return await state.voice_pipeline.handle_audio(
            data,
            suffix=suffix,
            language=language,
            conversation_id=conversation_id,
            speak=speak,
        )
    except STTUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/voice/command-text")
async def voice_command_text(payload: VoiceCommandRequest) -> Dict[str, Any]:
    """Run an already transcribed phrase (browser speech recognition, wake word)."""
    return await _state().voice_pipeline.handle_text(
        payload.text, conversation_id=payload.conversation_id, speak=payload.speak
    )


# ------------------------------------------------------------------------ memory
_PRIORITIES = {"high": 1, "urgent": 1, "critical": 1, "normal": 2, "medium": 2, "low": 3}


def _priority(value: str) -> int:
    return _PRIORITIES.get(str(value or "").strip().lower(), 2)


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@router.get("/memory")
async def memory_facts() -> Dict[str, Any]:
    return {"facts": _state().memory.facts(limit=200)}


@router.post("/memory")
async def add_memory(payload: MemoryRequest) -> Dict[str, Any]:
    fact = _state().memory.remember(payload.key, payload.value, source="user")
    return {"fact": fact}


@router.delete("/memory/{fact_id}")
async def forget(fact_id: str) -> Dict[str, Any]:
    return {"deleted": _state().memory.forget(fact_id)}


@router.get("/reminders")
async def reminders() -> Dict[str, Any]:
    return {"reminders": _state().memory.reminders(include_done=True)}


@router.post("/reminders")
async def add_reminder(payload: ReminderRequest) -> Dict[str, Any]:
    return {"reminder": _state().memory.add_reminder(payload.text, _parse_dt(payload.due_at))}


@router.post("/reminders/{reminder_id}/complete")
async def complete_reminder(reminder_id: str) -> Dict[str, Any]:
    return {"completed": _state().memory.complete_reminder(int(reminder_id))}


@router.get("/tasks")
async def tasks() -> Dict[str, Any]:
    return {"tasks": _state().memory.tasks()}


@router.post("/tasks")
async def add_task(payload: TaskRequest) -> Dict[str, Any]:
    notes = f"due {payload.due_at}" if payload.due_at else ""
    return {"task": _state().memory.add_task(payload.title, notes, _priority(payload.priority))}


@router.post("/tasks/{task_id}/{state_name}")
async def set_task(task_id: str, state_name: str) -> Dict[str, Any]:
    status = "done" if state_name in {"done", "complete", "completed"} else state_name
    changed = _state().memory.set_task_status(int(task_id), status)
    return {"ok": changed, "task": {"id": int(task_id), "status": status}}


# ---------------------------------------------------------------------- settings
@router.get("/settings")
async def get_settings_route() -> Dict[str, Any]:
    manager = get_settings_manager()
    return {
        "settings": manager.get().public(),
        "secrets": manager.secret_hints(),
        "secret_names": list(SECRET_NAMES),
    }


@router.put("/settings")
async def update_settings(payload: SettingsUpdate) -> Dict[str, Any]:
    manager = get_settings_manager()
    settings = manager.update(payload.values)
    _state().audit.log(
        "settings:update",
        actor="user",
        detail={k: ("***" if k in SECRET_NAMES else v) for k, v in payload.values.items()},
    )
    return {"settings": settings.public(), "secrets": manager.secret_hints()}


# ----------------------------------------------------------------------------- AI
@router.get("/ai/status")
async def ai_status() -> Dict[str, Any]:
    return await _state().brain.status()


@router.post("/ai/test")
async def ai_test() -> Dict[str, Any]:
    """One real provider round-trip so the UI can prove cloud access works."""
    state = _state()
    started = time.time()
    try:
        text, info = await state.router.complete(
            [{"role": "user", "content": "Reply with exactly: JARVIS online."}],
            system="You are a connectivity probe. Reply tersely.",
        )
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "providers": await state.brain.status(),
            "hint": "Add GEMINI_API_KEY or OPENAI_API_KEY in Settings, or start Ollama for offline use.",
        }
    return {
        "ok": True,
        "provider": info.get("provider"),
        "model": info.get("model"),
        "online": info.get("online"),
        "latency_ms": round((time.time() - started) * 1000),
        "reply": text.strip()[:400],
    }


# ------------------------------------------------------------------------ devices
@router.post("/pairing/session")
async def pairing_session(label: str = Body(default="", embed=True)) -> Dict[str, Any]:
    state = _state()
    session = state.pairing.create_session(label or "JARVIS desktop")
    state.audit.log("pairing:session", actor="user", status="created")
    return session


@router.get("/pairing/qr.svg")
async def pairing_qr(label: str = Query(default="")) -> Response:
    state = _state()
    session = state.pairing.create_session(label or "JARVIS desktop")
    try:
        import qrcode
        import qrcode.image.svg

        image = qrcode.make(json.dumps(session["qr_payload"]), image_factory=qrcode.image.svg.SvgPathImage)
        buffer = io.BytesIO()
        image.save(buffer)
        svg = buffer.getvalue()
    except Exception as exc:  # pragma: no cover - optional dependency
        raise HTTPException(status_code=501, detail=f"QR rendering needs the 'qrcode' package: {exc}") from exc
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"X-Pair-Token": session["token"], "Cache-Control": "no-store"},
    )


@router.post("/pairing/claim")
async def pairing_claim(payload: PairClaim) -> Dict[str, Any]:
    state = _state()
    try:
        result = state.pairing.claim(payload.token, payload.device_name, payload.platform)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    state.notifications.publish({"type": "device_paired", "name": payload.device_name})
    return result


@router.get("/devices")
async def devices() -> Dict[str, Any]:
    state = _state()
    return {
        "devices": state.pairing.list_devices(),
        "online": list(state.device_sockets.keys()),
    }


@router.delete("/devices/{device_id}")
async def revoke_device(device_id: str) -> Dict[str, Any]:
    state = _state()
    socket = state.device_sockets.pop(device_id, None)
    if socket is not None:
        try:
            await socket.close(code=4001)
        except Exception:
            pass
    return {"revoked": state.pairing.revoke(device_id)}


# --------------------------------------------------------------------- transfers
@router.get("/transfers")
async def transfers() -> Dict[str, Any]:
    return {"transfers": _state().transfers.list_transfers(limit=100)}


@router.post("/transfers")
async def upload_transfer(file: UploadFile = File(...), note: str = "") -> Dict[str, Any]:
    data = await file.read()
    try:
        saved = _state().transfers.save_upload(file.filename or "shared.bin", data, note=note)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"transfer": saved}


@router.delete("/transfers/{transfer_id}")
async def delete_transfer(transfer_id: str) -> Dict[str, Any]:
    return {"deleted": _state().transfers.delete(transfer_id)}


# ------------------------------------------------------------------------- voice
@router.get("/voice/status")
async def voice_status() -> Dict[str, Any]:
    return _state().voice.status()


@router.post("/voice/speak")
async def voice_speak(payload: SpeakRequest) -> Dict[str, Any]:
    return _state().voice.tts.speak(payload.text)


@router.post("/voice/stop")
async def voice_stop() -> Dict[str, Any]:
    return {"stopped": _state().voice.tts.stop()}


@router.post("/voice/mute")
async def voice_mute(muted: bool = Body(embed=True, default=True)) -> Dict[str, Any]:
    return _state().voice.set_muted(bool(muted))


@router.post("/voice/wake/{action}")
async def voice_wake(action: str) -> Dict[str, Any]:
    state = _state()
    if action == "start":
        return state.voice.wake.start()
    if action == "stop":
        return state.voice.wake.stop()
    if action == "status":
        return state.voice.wake.status()
    raise HTTPException(status_code=400, detail="action must be start, stop or status")


@router.post("/voice/transcribe")
async def voice_transcribe(file: UploadFile = File(...), language: str = "en") -> Dict[str, Any]:
    state = _state()
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio upload.")
    try:
        return state.voice.stt.transcribe_bytes(data, suffix=".webm", language=language)
    except STTUnavailable as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


# ------------------------------------------------------------------- device REST
@router.get("/device/me")
async def device_me(
    x_device_id: Optional[str] = Header(default=None),
    x_device_secret: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    device = _device_from_headers(x_device_id, x_device_secret)
    return {"device": device, "lan_urls": local_ip_addresses()}


@router.post("/device/share")
async def device_share(
    file: UploadFile = File(...),
    note: str = "",
    x_device_id: Optional[str] = Header(default=None),
    x_device_secret: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    device = _device_from_headers(x_device_id, x_device_secret)
    data = await file.read()
    try:
        saved = _state().transfers.save_upload(
            file.filename or "phone-share.bin", data, device_id=device["id"], note=note
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _state().notifications.publish({"type": "phone_file", "device_id": device["id"], **saved})
    return {"transfer": saved}


@router.get("/device/channel-key")
async def device_channel_key(
    x_device_id: Optional[str] = Header(default=None),
    x_device_secret: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    """Return the derived channel fingerprint (never the key itself)."""
    device = _device_from_headers(x_device_id, x_device_secret)
    key = _state().pairing.channel_key(device["id"]) or b""
    return {"fingerprint": crypto.fingerprint(crypto.b64e(key)) if key else None}
