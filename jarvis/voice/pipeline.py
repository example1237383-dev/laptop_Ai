"""Voice command pipeline: spoken audio -> transcript -> real laptop action -> spoken reply.

This is the piece that makes JARVIS *do* things when you talk to it. The STT
layer only produces text; this pipeline hands that text to the brain, which
decides whether it is a command, executes the matching automation tool through
the same permission gate the UI uses (including confirmation tokens and the
emergency stop), and speaks the answer back.

Three entry points:

* :meth:`VoiceCommandPipeline.handle_audio` - a recorded clip (phone, desktop
  push-to-talk, browser upload).
* :meth:`VoiceCommandPipeline.handle_text` - an already transcribed phrase (the
  browser Web Speech API path and the wake-word loop).
* :meth:`VoiceCommandPipeline.on_wake` - the "Hey JARVIS" callback: records one
  utterance with voice-activity detection and runs it.

Nothing is invented. Missing Whisper, a missing microphone or a muted mic are
reported as such instead of pretending a command was understood.
"""
from __future__ import annotations

import asyncio
import io
import logging
import threading
import wave
from typing import Any, Dict, Optional

from ..ai.intent import strip_wake
from .stt import STTUnavailable

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_SECONDS = 0.03
MAX_UTTERANCE_SECONDS = 12.0
SILENCE_SECONDS = 1.2


def pcm_to_wav(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    """Wrap raw 16-bit mono PCM in a WAV container for the recogniser."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm)
    return buffer.getvalue()


class VoiceCommandPipeline:
    """Turns speech into executed tools, then speaks the result."""

    def __init__(self, brain: Any, voice: Any, settings_manager: Any = None, audit: Any = None) -> None:
        self.brain = brain
        self.voice = voice
        self.settings_manager = settings_manager or getattr(brain, "settings_manager", None)
        self.audit = audit or getattr(brain, "audit", None)
        # One spoken command at a time: prevents a wake word from starting a
        # second recording while the previous command is still running.
        self._busy = threading.Lock()
        self.last_command: Optional[Dict[str, Any]] = None

    # ------------------------------------------------------------------- text
    async def handle_text(
        self,
        text: str,
        conversation_id: Optional[str] = None,
        speak: bool = True,
        source: str = "voice",
    ) -> Dict[str, Any]:
        """Run one transcribed phrase through the brain (intent + tools + AI)."""
        phrase = strip_wake(text or "")
        if not phrase:
            return {
                "status": "empty",
                "transcript": "",
                "reply": "",
                "spoken": False,
                "reason": "no speech recognised",
            }

        result = await self.brain.handle(
            phrase, conversation_id=conversation_id, actor="voice", source=source
        )
        reply = str(result.get("reply") or "")
        payload: Dict[str, Any] = {
            "status": result.get("tool_status") or "ok",
            "transcript": phrase,
            "reply": reply,
            "conversation_id": result.get("conversation_id"),
            "tool": result.get("tool"),
            "tool_status": result.get("tool_status"),
            "data": result.get("data") or {},
            "confirmation": result.get("confirmation"),
            "provider": result.get("provider"),
            "online": result.get("online"),
            "spoken": False,
        }

        if speak and reply:
            spoken = self.voice.tts.speak(reply)
            payload["spoken"] = bool(spoken.get("spoken"))
            if not payload["spoken"]:
                payload["speech_reason"] = spoken.get("reason")

        self.last_command = payload
        if self.audit is not None:
            try:
                self.audit.log(
                    "voice_command",
                    actor="voice",
                    detail={"transcript": phrase[:300], "tool": payload.get("tool")},
                    status=str(payload.get("status")),
                )
            except Exception as exc:  # pragma: no cover - audit must never break a command
                log.debug("Audit log failed for voice command: %s", exc)
        return payload

    # ------------------------------------------------------------------ audio
    async def handle_audio(
        self,
        data: bytes,
        suffix: str = ".webm",
        language: str = "en",
        conversation_id: Optional[str] = None,
        speak: bool = True,
    ) -> Dict[str, Any]:
        """Transcribe a recorded clip and execute whatever was asked."""
        if not data:
            raise STTUnavailable("No audio was received.")
        stt = self.voice.stt
        if not stt.available():
            raise STTUnavailable(
                "Speech-to-text needs faster-whisper. Install it with: pip install faster-whisper"
            )
        # Whisper is CPU heavy: keep it off the event loop.
        transcript = await asyncio.to_thread(stt.transcribe_bytes, data, suffix, language)
        text = str(transcript.get("text") or "").strip()
        if not text:
            return {
                "status": "no_speech",
                "transcript": "",
                "reply": "",
                "spoken": False,
                "language": transcript.get("language"),
                "reason": "the recording contained no recognisable speech",
            }
        payload = await self.handle_text(
            text, conversation_id=conversation_id, speak=speak, source="voice"
        )
        payload["language"] = transcript.get("language")
        return payload

    # ----------------------------------------------------------- microphone
    def record_utterance(
        self, max_seconds: float = MAX_UTTERANCE_SECONDS, silence_seconds: float = SILENCE_SECONDS
    ) -> bytes:
        """Record until the speaker stops. Returns empty bytes when nobody spoke."""
        try:
            import sounddevice as sd
        except Exception as exc:
            raise STTUnavailable(f"Microphone capture needs sounddevice: {exc}") from exc

        vad = self.voice.vad
        frame = int(SAMPLE_RATE * FRAME_SECONDS)
        chunks = []
        heard_speech = False
        silence = 0.0
        limit = int(max_seconds / FRAME_SECONDS)
        with sd.RawInputStream(
            samplerate=SAMPLE_RATE, blocksize=frame, dtype="int16", channels=1
        ) as stream:
            for _ in range(limit):
                data, _overflow = stream.read(frame)
                pcm = bytes(data)
                chunks.append(pcm)
                if vad.is_speech(pcm):
                    heard_speech = True
                    silence = 0.0
                elif heard_speech:
                    silence += FRAME_SECONDS
                    if silence >= silence_seconds:
                        break
        return b"".join(chunks) if heard_speech else b""

    def on_wake(self) -> None:
        """Wake-word callback: record one utterance and run it as a command."""
        if getattr(self.voice, "mic_muted", False):
            return
        if not self._busy.acquire(blocking=False):
            return

        def _run() -> None:
            try:
                pcm = self.record_utterance()
                if not pcm:
                    return
                asyncio.run(
                    self.handle_audio(pcm_to_wav(pcm), suffix=".wav", speak=True)
                )
            except STTUnavailable as exc:
                log.info("Voice command skipped: %s", exc)
            except Exception as exc:  # pragma: no cover - hardware dependent
                log.warning("Voice command failed: %s", exc)
            finally:
                self._busy.release()

        threading.Thread(target=_run, name="jarvis-voice-command", daemon=True).start()

    # ------------------------------------------------------------------ status
    def status(self) -> Dict[str, Any]:
        return {
            "ready": self.voice.stt.available(),
            "listening": bool(self.voice.wake.running),
            "mic_muted": bool(getattr(self.voice, "mic_muted", False)),
            "last_command": self.last_command,
            "hint": None
            if self.voice.stt.available()
            else "Install faster-whisper and sounddevice for spoken commands: pip install -r requirements-voice.txt",
        }


__all__ = ["VoiceCommandPipeline", "pcm_to_wav"]
