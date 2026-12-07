"""Configuration for JARVIS.

Precedence (highest first):
1. environment variables (``GEMINI_API_KEY``, ``JARVIS_PORT``, ...)
2. values saved by the UI into ``<data>/config/settings.json``
3. defaults below

Secret values (API keys, API token) never live in ``settings.json``; they are
kept by :class:`jarvis.security.secrets.SecretStore` (Windows Credential
Manager) or read from the environment.
"""
from __future__ import annotations

import dataclasses
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .security.secrets import SecretStore, get_secret_store

DEFAULT_PERSONALITY = (
    "You are JARVIS, a calm, precise and loyal personal AI assistant inspired by Iron Man's JARVIS. "
    "You address the user as 'sir' occasionally but never excessively. You are concise by default, "
    "warm, confident and slightly witty. You always state facts you are unsure about plainly instead "
    "of inventing them. When you perform a computer action you report exactly what you did."
)

SECRET_NAMES = ("gemini_api_key", "openai_api_key", "jarvis_api_token", "device_master_key")


@dataclass(frozen=True)
class Settings:
    # --- AI -----------------------------------------------------------------
    ai_mode: str = "auto"  # auto | cloud | local | offline
    gemini_model: str = "gemini-2.0-flash"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2:3b"
    personality: str = DEFAULT_PERSONALITY
    language: str = "en-IN"
    max_history: int = 24
    memory_enabled: bool = True
    temperature: float = 0.7

    # --- Voice --------------------------------------------------------------
    voice_enabled: bool = True
    voice_rate: float = 1.0
    voice_volume: float = 1.0
    voice_name: str = ""
    wake_word: str = "hey jarvis"
    wake_word_enabled: bool = True
    continuous_listening: bool = False

    # --- Safety -------------------------------------------------------------
    require_confirmation: bool = True
    emergency_stop: bool = False
    allowed_roots: Tuple[str, ...] = ()
    api_token_required: bool = False

    # --- Runtime ------------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 3000
    advertise_port: int = 0
    autostart: bool = False
    start_minimized: bool = False
    autostart_with_windows: bool = False

    @property
    def roots(self) -> List[Path]:
        raw = list(self.allowed_roots) or [str(Path.home())]
        out: List[Path] = []
        for item in raw:
            try:
                out.append(Path(item).expanduser().resolve())
            except Exception:
                continue
        return out

    def public(self) -> Dict[str, Any]:
        """Serialisable settings for the UI (never contains secret values)."""
        data = dataclasses.asdict(self)
        data["allowed_roots"] = list(self.allowed_roots)
        return data


def _load_dotenv() -> None:
    """Minimal .env loader (no extra dependency) for source installs."""
    for candidate in (Path.cwd() / ".env", Path(__file__).resolve().parent.parent / ".env"):
        if not candidate.exists():
            continue
        try:
            for line in candidate.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
        except OSError:
            continue


_ENV_MAP = {
    "JARVIS_AI_MODE": "ai_mode",
    "JARVIS_LANGUAGE": "language",
    "GEMINI_MODEL": "gemini_model",
    "OPENAI_BASE_URL": "openai_base_url",
    "OPENAI_MODEL": "openai_model",
    "OLLAMA_BASE_URL": "ollama_base_url",
    "OLLAMA_MODEL": "ollama_model",
    "JARVIS_HOST": "host",
    "JARVIS_PORT": "port",
    "PORT": "port",
}


class SettingsManager:
    """Thread-safe accessor for the merged settings document."""

    def __init__(self, path: Optional[Path] = None, secrets: Optional[SecretStore] = None) -> None:
        from .paths import config_dir

        self._lock = threading.RLock()
        self._path = Path(path) if path else config_dir() / "settings.json"
        self._secrets = secrets or get_secret_store()
        self._overrides: Dict[str, Any] = {}
        self._settings = Settings()
        _load_dotenv()
        self.reload()

    # ------------------------------------------------------------------ reads
    def get(self) -> Settings:
        with self._lock:
            return self._settings

    def secret(self, name: str) -> Optional[str]:
        env_name = {
            "gemini_api_key": os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"),
            "openai_api_key": os.environ.get("OPENAI_API_KEY"),
            "jarvis_api_token": os.environ.get("JARVIS_API_TOKEN"),
            "device_master_key": os.environ.get("JARVIS_DEVICE_KEY"),
        }.get(name)
        if env_name:
            return env_name
        return self._secrets.get(name)

    def secret_hints(self) -> List[Dict[str, Any]]:
        return [self._secrets.masked(name) for name in SECRET_NAMES]

    def source_of(self, name: str) -> str:
        env_map = {
            "gemini_api_key": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            "openai_api_key": ("OPENAI_API_KEY",),
            "jarvis_api_token": ("JARVIS_API_TOKEN",),
            "device_master_key": ("JARVIS_DEVICE_KEY",),
        }
        for env_name in env_map.get(name, ()):
            if os.environ.get(env_name):
                return f"environment:{env_name}"
        return "keyring" if self._secrets.has(name) else "unset"

    # ----------------------------------------------------------------- writes
    def reload(self) -> Settings:
        with self._lock:
            data: Dict[str, Any] = {}
            if self._path.exists():
                try:
                    data = json.loads(self._path.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            self._overrides = dict(data)
            self._settings = self._build()
            return self._settings

    def update(self, values: Dict[str, Any]) -> Settings:
        with self._lock:
            allowed = {f.name: f.type for f in dataclasses.fields(Settings)}
            for key, value in (values or {}).items():
                if key in SECRET_NAMES:
                    if isinstance(value, str) and value.strip():
                        self._secrets.set(key, value.strip())
                    elif value is None:
                        self._secrets.delete(key)
                    continue
                if key not in allowed or key == "allowed_roots":
                    if key == "allowed_roots" and isinstance(value, (list, tuple)):
                        self._overrides["allowed_roots"] = [str(v) for v in value]
                    continue
                self._overrides[key] = value
            self._save()
            self._settings = self._build()
            return self._settings

    def set_emergency_stop(self, active: bool) -> Settings:
        return self.update({"emergency_stop": bool(active)})

    # ---------------------------------------------------------------- helpers
    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v for k, v in self._overrides.items() if k not in SECRET_NAMES}
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def _build(self) -> Settings:
        merged: Dict[str, Any] = {}
        for field_info in dataclasses.fields(Settings):
            merged[field_info.name] = getattr(Settings, field_info.name, None)
        for key, value in self._overrides.items():
            if key in merged:
                merged[key] = value
        for env_name, key in _ENV_MAP.items():
            raw = os.environ.get(env_name)
            if raw is not None:
                merged[key] = raw
        # coerce types based on dataclass field types
        for field_info in dataclasses.fields(Settings):
            name = field_info.name
            value = merged.get(name)
            target = str(field_info.type)
            try:
                if "bool" in target and not isinstance(value, bool):
                    merged[name] = str(value).strip().lower() in ("1", "true", "yes", "on")
                elif "int" in target and not isinstance(value, int):
                    merged[name] = int(float(value))
                elif "float" in target and not isinstance(value, float):
                    merged[name] = float(value)
                elif "Tuple[str, ...]" in target and not isinstance(value, tuple):
                    merged[name] = tuple(str(v) for v in (value or []))
            except (TypeError, ValueError):
                merged[name] = getattr(Settings, name, None)
        if not merged.get("allowed_roots"):
            merged["allowed_roots"] = (str(Path.home()),)
        if int(merged.get("port") or 0) <= 0:
            merged["port"] = 3000
        return Settings(**{k: merged[k] for k in merged if k in {f.name for f in dataclasses.fields(Settings)}})


_manager: Optional[SettingsManager] = None
_manager_lock = threading.Lock()


def get_settings_manager() -> SettingsManager:
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = SettingsManager()
        return _manager


def get_settings() -> Settings:
    return get_settings_manager().get()
