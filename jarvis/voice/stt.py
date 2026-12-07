"""Speech to text with Faster-Whisper, plus energy based voice activity detection.

The browser UI also supports the Web Speech API; this server-side path is used
when the desktop app records audio itself (PySide6 shell) or when the phone
streams a recorded clip. When Faster-Whisper is not installed the API reports
exactly which package is missing instead of returning invented text.
"""
from __future__ import annotations

import array
import logging
import math
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

DEFAULT_MODEL = "base.en"


class STTUnavailable(RuntimeError):
    pass


class SpeechRecognizer:
    """Lazily loaded Faster-Whisper model (one model at a time to save RAM)."""

    def __init__(self, model_size: str = DEFAULT_MODEL, device: str = "auto") -> None:
        self.model_size = model_size
        self.device = device
        self._model = None
        self._lock = threading.Lock()
        self.last_error: Optional[str] = None

    def available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401

            return True
        except Exception:
            return False

    def _load(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from faster_whisper import WhisperModel
            except Exception as exc:  # pragma: no cover - dependency dependent
                raise STTUnavailable(
                    "Speech-to-text needs faster-whisper. Install it with: pip install faster-whisper"
                ) from exc
            compute_type = "float16" if self.device == "cuda" else "int8"
            device = "cuda" if self.device == "cuda" else "cpu"
            if self.device == "auto":
                try:
                    import torch  # noqa: F401

                    device = "cuda" if torch.cuda.is_available() else "cpu"
                    compute_type = "float16" if device == "cuda" else "int8"
                except Exception:
                    device, compute_type = "cpu", "int8"
            try:
                self._model = WhisperModel(self.model_size, device=device, compute_type=compute_type)
            except Exception as exc:  # pragma: no cover - host dependent
                raise STTUnavailable(f"Could not load the Whisper model '{self.model_size}': {exc}") from exc
            return self._model

    def transcribe_file(self, path: Path, language: str = "en") -> Dict[str, Any]:
        model = self._load()
        segments, info = model.transcribe(str(path), language=language or None, vad_filter=True)
        text = " ".join(seg.text.strip() for seg in segments).strip()
        return {
            "text": text,
            "language": getattr(info, "language", language),
            "duration": getattr(info, "duration", None),
            "model": self.model_size,
        }

    def transcribe_bytes(self, data: bytes, suffix: str = ".webm", language: str = "en") -> Dict[str, Any]:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(data)
            temp_path = Path(handle.name)
        try:
            return self.transcribe_file(temp_path, language=language)
        finally:
            try:
                temp_path.unlink()
            except OSError:
                pass


class VoiceActivityDetector:
    """Cheap RMS-based VAD used for the wake-word loop and mic meters.

    ``frames`` of 16-bit mono PCM at ``rate`` Hz are classified as speech when
    their RMS energy exceeds ``threshold`` (0..1).
    """

    def __init__(self, threshold: float = 0.02, rate: int = 16000) -> None:
        self.threshold = threshold
        self.rate = rate

    def level(self, pcm: bytes) -> float:
        if len(pcm) < 2:
            return 0.0
        samples = array.array("h")
        samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
        if not samples:
            return 0.0
        total = sum(float(s) * float(s) for s in samples)
        rms = math.sqrt(total / len(samples)) / 32768.0
        return min(1.0, rms * 4.0)

    def is_speech(self, pcm: bytes) -> bool:
        return self.level(pcm) >= self.threshold


def list_input_devices() -> List[Dict[str, Any]]:
    """Enumerate microphones when sounddevice is installed."""
    try:
        import sounddevice as sd
    except Exception:
        return []
    devices = []
    try:
        for index, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) > 0:
                devices.append({"index": index, "name": dev.get("name", f"input {index}"), "channels": dev.get("max_input_channels")})
    except Exception as exc:  # pragma: no cover - host dependent
        log.debug("Could not enumerate input devices: %s", exc)
    return devices
