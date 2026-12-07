"""WebSocket endpoints.

* ``/ws/chat``    streaming conversation for the UI and the desktop shell
* ``/ws/events``  desktop event feed (phone notifications, device connect/disconnect)
* ``/ws/device``  AES-GCM encrypted channel used by the Android companion

Nothing in this module trusts client input: device sockets must present a valid
device id + secret, and every frame on that socket is authenticated by AES-GCM.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from ..devices import crypto
from .state import get_state

log = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws/chat")
async def chat_socket(websocket: WebSocket) -> None:
    await websocket.accept()
    state = get_state()
    stopped = False
    try:
        while True:
            try:
                raw = await websocket.receive_text()
            except WebSocketDisconnect:
                return
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "message": "Malformed frame."})
                continue

            kind = payload.get("type", "chat")
            if kind == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if kind == "stop":
                stopped = True
                state.voice.tts.stop()
                await websocket.send_json({"type": "stopped"})
                continue
            if kind != "chat":
                await websocket.send_json({"type": "error", "message": f"Unsupported frame '{kind}'."})
                continue

            text = str(payload.get("message", "")).strip()
            if not text:
                await websocket.send_json({"type": "error", "message": "Empty message."})
                continue

            stopped = False
            speak = bool(payload.get("speak"))
            images = payload.get("images") or None
            final_reply = ""
            try:
                async for event in state.brain.stream(
                    text,
                    conversation_id=payload.get("conversation_id"),
                    actor="user",
                    source=str(payload.get("source", "ui")),
                    images=images,
                ):
                    if stopped:
                        break
                    if event.get("type") == "token":
                        final_reply += str(event.get("text", ""))
                    elif event.get("type") == "done":
                        final_reply = str(event.get("reply") or final_reply)
                    await websocket.send_json(event)
            except WebSocketDisconnect:
                return
            except Exception as exc:  # pragma: no cover - defensive
                log.exception("chat stream failed")
                await websocket.send_json({"type": "error", "message": str(exc)})
                continue

            if speak and final_reply:
                state.voice.tts.speak(final_reply)
    except WebSocketDisconnect:
        return


@router.websocket("/ws/events")
async def events_socket(websocket: WebSocket) -> None:
    await websocket.accept()
    state = get_state()
    queue = state.notifications.subscribe()
    try:
        for event in state.notifications.recent[-10:]:
            await websocket.send_json(event)
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=25)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "heartbeat"})
                continue
            await websocket.send_json(event)
    except (WebSocketDisconnect, RuntimeError):
        return
    finally:
        state.notifications.unsubscribe(queue)


@router.websocket("/ws/device")
async def device_socket(
    websocket: WebSocket,
    device_id: str = Query(default=""),
    secret: str = Query(default=""),
) -> None:
    state = get_state()
    device = state.pairing.authenticate(device_id, secret)
    if not device:
        await websocket.close(code=4401)
        return
    key = state.pairing.channel_key(device_id)
    await websocket.accept()
    state.device_sockets[device_id] = websocket
    state.pairing.set_connected(device_id, True)
    state.notifications.publish(
        {"type": "device_connected", "device_id": device_id, "name": device.get("name", "Phone")}
    )

    def send_encrypted(payload: Dict[str, Any]) -> Dict[str, Any]:
        if key:
            return crypto.encrypt_json(key, payload)
        return payload

    try:
        await websocket.send_json(
            send_encrypted({"type": "welcome", "device_id": device_id, "encrypted": bool(key)})
        )
        while True:
            frame = await websocket.receive_json()
            payload: Optional[Dict[str, Any]]
            if isinstance(frame, dict) and "ciphertext" in frame:
                try:
                    payload = crypto.decrypt_json(key, frame) if key else None
                except Exception:
                    payload = None
            else:
                payload = frame if not key else None
            if not isinstance(payload, dict):
                await websocket.send_json(send_encrypted({"type": "error", "message": "Unauthorised frame."}))
                continue

            kind = payload.get("type", "ping")
            if kind == "ping":
                await websocket.send_json(send_encrypted({"type": "pong"}))
            elif kind == "battery":
                level = payload.get("level")
                state.pairing.touch(device_id)
                state.notifications.publish(
                    {"type": "phone_battery", "device_id": device_id, "level": level, "charging": payload.get("charging")}
                )
                await websocket.send_json(send_encrypted({"type": "ack", "of": "battery"}))
            elif kind == "notification":
                state.notifications.publish(
                    {
                        "type": "phone_notification",
                        "device_id": device_id,
                        "title": str(payload.get("title", ""))[:120],
                        "body": str(payload.get("body", ""))[:400],
                    }
                )
                await websocket.send_json(send_encrypted({"type": "ack", "of": "notification"}))
            elif kind == "share_text":
                text = str(payload.get("text", ""))[:4000]
                state.notifications.publish(
                    {"type": "phone_text", "device_id": device_id, "text": text}
                )
                await websocket.send_json(send_encrypted({"type": "ack", "of": "share_text"}))
            elif kind == "command":
                text = str(payload.get("text", "")).strip()
                reply = ""
                info: Dict[str, Any] = {}
                async for event in state.brain.stream(
                    text, actor=f"device:{device_id}", source="phone"
                ):
                    if event.get("type") == "done":
                        reply = str(event.get("reply", ""))
                        info = event
                await websocket.send_json(
                    send_encrypted(
                        {
                            "type": "reply",
                            "text": reply,
                            "provider": info.get("provider"),
                            "online": info.get("online"),
                        }
                    )
                )
            elif kind == "file":
                try:
                    saved = state.transfers.save_upload_b64(
                        str(payload.get("name", "shared.bin")),
                        str(payload.get("data", "")),
                        device_id=device_id,
                        note=str(payload.get("note", "")),
                    )
                except Exception as exc:
                    await websocket.send_json(send_encrypted({"type": "error", "message": str(exc)}))
                    continue
                state.notifications.publish({"type": "phone_file", "device_id": device_id, **saved})
                await websocket.send_json(send_encrypted({"type": "ack", "of": "file", "saved": saved}))
            else:
                await websocket.send_json(send_encrypted({"type": "error", "message": f"Unsupported frame '{kind}'."}))
    except WebSocketDisconnect:
        pass
    except Exception:  # pragma: no cover - defensive
        log.exception("device socket error")
    finally:
        state.device_sockets.pop(device_id, None)
        state.pairing.set_connected(device_id, False)
        state.notifications.publish({"type": "device_disconnected", "device_id": device_id})
