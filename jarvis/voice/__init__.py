"""Voice services: STT, TTS, wake word and microphone mute state."""
from __future__ import annotations

from typing import Any, Dict

from .stt import SpeechRecognizer, STTUnavailable, VoiceActivityDetector, list_input_devices
from .pipeline import VoiceCommandPipeline, pcm_to_wav
from .tts import TTSEngine, TTSUnavailable
from .wake import WakeWordDetector


class VoiceService:
    """Facade used by the API layer so routes stay thin."""

    def __init__(self, settings_manager) -> None:
        settings = settings_manager.get()
        self.settings_manager = settings_manager
        self.tts = TTSEngine(settings_manager)
        self.stt = SpeechRecognizer()
        self.wake = WakeWordDetector(wake_word=settings.wake_word)
        self.vad = VoiceActivityDetector()
        self.mic_muted = False

    def set_muted(self, muted: bool) -> Dict[str, Any]:
        self.mic_muted = bool(muted)
        if self.mic_muted:
            self.wake.stop()
        return {"muted": self.mic_muted}

    def status(self) -> Dict[str, Any]:
        return {
            "tts_available": self.tts.available(),
            "stt_available": self.stt.available(),
            "wake": self.wake.status(),
            "microphones": list_input_devices(),
            "mic_muted": self.mic_muted,
            "speaking": self.tts.speaking,
            "last_error": self.tts.last_error or self.stt.last_error,
        }


__all__ = [
    "VoiceService",
    "VoiceCommandPipeline",
    "pcm_to_wav",
    "SpeechRecognizer",
    "STTUnavailable",
    "TTSEngine",
    "TTSUnavailable",
    "WakeWordDetector",
    "VoiceActivityDetector",
    "list_input_devices",
]
