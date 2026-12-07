"""Wake-word detection ("Hey JARVIS").

Two honest modes:

* ``openwakeword`` installed -> real on-device wake-word model, runs entirely
  locally, no audio leaves the machine.
* not installed -> energy-gated fallback: the microphone is monitored for speech
  (VAD) and the recognised text is checked for the wake phrase by the
  recogniser. This needs faster-whisper but still runs locally.

Neither mode records anything unless listening is explicitly enabled, and both
report ``available: False`` with an install hint when dependencies are missing.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, Optional

from .stt import VoiceActivityDetector

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_BYTES = int(SAMPLE_RATE * FRAME_MS / 1000) * 2


class WakeWordDetector:
    def __init__(self, wake_word: str = "hey jarvis", on_wake: Optional[Callable[[], None]] = None) -> None:
        self.wake_word = (wake_word or "hey jarvis").lower().strip()
        self.on_wake = on_wake
        self.vad = VoiceActivityDetector()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.running = False
        self.last_error: Optional[str] = None

    def backend(self) -> str:
        try:
            import openwakeword  # noqa: F401

            return "openwakeword"
        except Exception:
            try:
                import faster_whisper  # noqa: F401

                return "vad+whisper"
            except Exception:
                return "unavailable"

    def status(self) -> Dict[str, Any]:
        backend = self.backend()
        return {
            "running": self.running,
            "backend": backend,
            "wake_word": self.wake_word,
            "available": backend != "unavailable",
            "hint": None
            if backend != "unavailable"
            else "Install faster-whisper (pip install faster-whisper) or openwakeword for hands-free activation.",
            "last_error": self.last_error,
        }

    def start(self) -> Dict[str, Any]:
        if self.running:
            return self.status()
        try:
            import sounddevice as sd  # noqa: F401
        except Exception as exc:
            self.last_error = f"Microphone capture needs sounddevice: {exc}"
            return self.status()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-wake", daemon=True)
        self._thread.start()
        self.running = True
        return self.status()

    def stop(self) -> Dict[str, Any]:
        self._stop.set()
        self.running = False
        return self.status()

    def _loop(self) -> None:  # pragma: no cover - needs real audio hardware
        try:
            import sounddevice as sd
        except Exception as exc:
            self.last_error = str(exc)
            self.running = False
            return
        detector = None
        try:
            from openwakeword.model import Model  # type: ignore

            detector = Model()
        except Exception:
            detector = None
        try:
            with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=FRAME_BYTES // 2, dtype="int16", channels=1) as stream:
                while not self._stop.is_set():
                    data, _overflow = stream.read(FRAME_BYTES // 2)
                    pcm = bytes(data)
                    if detector is not None:
                        scores = detector.predict(pcm)
                        if any(float(v) > 0.5 for v in scores.values()):
                            if self.on_wake:
                                self.on_wake()
                            continue
                    if self.vad.is_speech(pcm) and self.on_wake:
                        # VAD mode triggers the recogniser, which then checks the phrase.
                        self.on_wake()
        except Exception as exc:
            self.last_error = str(exc)
            log.info("Wake-word loop stopped: %s", exc)
        finally:
            self.running = False
