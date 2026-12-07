"""Shared application state.

One object owns every service (database, memory, brain, pairing, transfers,
voice). The FastAPI app and the PySide6 desktop shell both build it, so the
desktop window and the API can never disagree about configuration.
"""
from __future__ import annotations

import asyncio
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..ai.brain import JarvisBrain
from ..ai.router import AIRouter
from ..automation import build_registry
from ..config import get_settings_manager
from ..devices.pairing import PairingManager
from ..devices.transfer import FileTransferManager
from ..memory.db import get_database
from ..memory.store import MemoryStore
from ..paths import transfers_dir
from ..security.audit import AuditLog
from ..voice import VoiceService
from ..voice.pipeline import VoiceCommandPipeline


class NotificationHub:
    """Fan-out of desktop events (phone notifications, toasts) to UI sockets."""

    def __init__(self) -> None:
        self._subscribers: Set[asyncio.Queue] = set()
        self.recent: List[Dict[str, Any]] = []

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def publish(self, event: Dict[str, Any]) -> None:
        event = {**event, "ts": time.time()}
        self.recent.append(event)
        del self.recent[:-50]
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass


class AppState:
    def __init__(self) -> None:
        self.settings_manager = get_settings_manager()
        self.db = get_database()
        self.memory = MemoryStore(self.db)
        self.audit = AuditLog(self.db)
        self.router = AIRouter(self.settings_manager)
        self.brain = JarvisBrain(
            self.settings_manager, self.memory, self.audit, router=self.router
        )
        self.brain.registry.bind(self.memory, self.router)
        self.pairing = PairingManager(self.db, self.settings_manager, self.audit)
        self.transfers = FileTransferManager(transfers_dir(), self.brain.permissions)
        self.voice = VoiceService(self.settings_manager)
        # Speech -> brain -> real tool execution -> spoken reply.
        self.voice_pipeline = VoiceCommandPipeline(
            self.brain, self.voice, self.settings_manager, self.audit
        )
        # "Hey JARVIS" now actually records and runs a command.
        self.voice.wake.on_wake = self.voice_pipeline.on_wake
        self.notifications = NotificationHub()
        self.started_at = time.time()
        # device_id -> websocket (set by the websocket layer)
        self.device_sockets: Dict[str, Any] = {}

    # ------------------------------------------------------------------ flags
    @property
    def demo_mode(self) -> bool:
        """Hosted preview: read-only automation, no file or system changes."""
        return os.environ.get("JARVIS_DEMO", "0") == "1"

    @property
    def platform(self) -> str:
        return sys.platform

    # ----------------------------------------------------------------- status
    def snapshot(self) -> Dict[str, Any]:
        settings = self.settings_manager.get()
        return {
            "app": "JARVIS",
            "version": __import__("jarvis").__version__,
            "platform": platform.system(),
            "platform_release": platform.release(),
            "python": platform.python_version(),
            "demo_mode": self.demo_mode,
            "uptime_seconds": round(time.time() - self.started_at, 1),
            "emergency_stop": settings.emergency_stop,
            "ai_mode": settings.ai_mode,
            "voice_enabled": settings.voice_enabled,
            "wake_word": settings.wake_word,
            "require_confirmation": settings.require_confirmation,
            "devices_online": len(self.device_sockets),
            "conversations": len(self.memory.list_conversations(limit=100)),
        }


_STATE: Optional[AppState] = None


def get_state() -> AppState:
    global _STATE
    if _STATE is None:
        _STATE = AppState()
    return _STATE


def reset_state() -> None:
    """Used by the test suite to isolate each test."""
    global _STATE
    _STATE = None
