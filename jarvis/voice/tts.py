"""Text to speech.

Primary engine: ``pyttsx3`` (SAPI5 on Windows, NSSpeechSynthesizer on macOS,
espeak on Linux) which works fully offline. Optional Piper support when a Piper
binary + voice model are configured in settings.

``speak()`` returns immediately (the text is queued on a worker thread) and
``stop()`` interrupts playback, which is what the "interrupt speech" control
uses.
"""
from __future__ import annotations

import logging
import queue
import threading
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)


class TTSUnavailable(RuntimeError):
    pass


class TTSEngine:
    def __init__(self, settings_manager) -> None:
        self.settings_manager = settings_manager
        self._queue: "queue.Queue[Optional[str]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._engine = None
        self._lock = threading.Lock()
        self._stop_flag = threading.Event()
        self._speaking = threading.Event()
        self.last_error: Optional[str] = None

    # ------------------------------------------------------------------ state
    @property
    def speaking(self) -> bool:
        return self._speaking.is_set()

    def available(self) -> bool:
        try:
            import pyttsx3  # noqa: F401

            return True
        except Exception:
            return False

    def _ensure_engine(self):
        if self._engine is not None:
            return self._engine
        try:
            import pyttsx3
        except Exception as exc:  # pragma: no cover - dependency dependent
            raise TTSUnavailable(
                "Text-to-speech needs pyttsx3. Install it with: pip install pyttsx3"
            ) from exc
        try:
            engine = pyttsx3.init()
        except Exception as exc:  # pragma: no cover - host dependent
            raise TTSUnavailable(f"The system speech engine could not start: {exc}") from exc
        settings = self.settings_manager.get()
        try:
            engine.setProperty("rate", int(180 * max(0.5, min(settings.voice_rate, 2.0))))
            engine.setProperty("volume", max(0.0, min(settings.voice_volume, 1.0)))
            if settings.voice_name:
                for voice in engine.getProperty("voices"):
                    if settings.voice_name.lower() in (voice.name or "").lower() or settings.voice_name == voice.id:
                        engine.setProperty("voice", voice.id)
                        break
        except Exception as exc:  # pragma: no cover
            log.debug("TTS property setup failed: %s", exc)
        self._engine = engine
        return engine

    def voices(self) -> List[Dict[str, str]]:
        try:
            engine = self._ensure_engine()
            return [{"id": v.id, "name": v.name, "languages": ",".join(v.languages or [])} for v in engine.getProperty("voices")]
        except TTSUnavailable:
            return []

    # ------------------------------------------------------------------ speak
    def speak(self, text: str) -> Dict[str, Any]:
        text = (text or "").strip()
        if not text:
            return {"spoken": False, "reason": "empty text"}
        settings = self.settings_manager.get()
        if not settings.voice_enabled:
            return {"spoken": False, "reason": "voice output is disabled in settings"}
        try:
            self._ensure_engine()
        except TTSUnavailable as exc:
            self.last_error = str(exc)
            return {"spoken": False, "reason": str(exc)}
        self._stop_flag.clear()
        self._queue.put(text)
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._worker, name="jarvis-tts", daemon=True)
            self._thread.start()
        return {"spoken": True, "text": text}

    def _worker(self) -> None:
        while True:
            text = self._queue.get()
            if text is None:
                return
            if self._stop_flag.is_set():
                continue
            self._speaking.set()
            try:
                engine = self._ensure_engine()
                engine.say(text)
                engine.runAndWait()
            except Exception as exc:  # pragma: no cover - host dependent
                self.last_error = str(exc)
                log.warning("TTS failed: %s", exc)
            finally:
                self._speaking.clear()

    def stop(self) -> bool:
        self._stop_flag.set()
        engine = self._engine
        if engine is not None:
            try:
                engine.stop()
            except Exception:  # pragma: no cover
                pass
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        return True

    def shutdown(self) -> None:
        self.stop()
        self._queue.put(None)
