"""Provider routing with automatic online <-> local switching.

Modes (Settings -> AI provider):
* ``auto``    cloud first (Gemini, then any OpenAI-compatible endpoint), then local Ollama
* ``cloud``   cloud only
* ``local``   local Ollama only (works with no internet at all)
* ``offline`` no language model at all - JARVIS falls back to its deterministic
              command engine for computer control
"""
from __future__ import annotations

import logging
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence, Tuple

from .providers import (
    BaseProvider,
    GeminiProvider,
    Image,
    Messages,
    OllamaProvider,
    OpenAICompatibleProvider,
    ProviderError,
    ProviderStatus,
)

log = logging.getLogger(__name__)


class AIRouter:
    def __init__(self, settings_manager) -> None:
        self.settings_manager = settings_manager

    # ------------------------------------------------------------------ wiring
    def _provider(self, kind: str) -> Optional[BaseProvider]:
        sm = self.settings_manager
        settings = sm.get()
        if kind == "gemini":
            key = sm.secret("gemini_api_key") or ""
            return GeminiProvider(key, settings.gemini_model, temperature=settings.temperature)
        if kind == "openai":
            key = sm.secret("openai_api_key") or ""
            return OpenAICompatibleProvider(
                key,
                base_url=settings.openai_base_url,
                model=settings.openai_model,
                temperature=settings.temperature,
            )
        if kind == "ollama":
            return OllamaProvider(settings.ollama_base_url, settings.ollama_model, temperature=settings.temperature)
        return None

    def _order(self) -> List[str]:
        mode = (self.settings_manager.get().ai_mode or "auto").lower()
        if mode == "offline":
            return []
        if mode == "local":
            return ["ollama"]
        if mode == "cloud":
            return ["gemini", "openai"]
        return ["gemini", "openai", "ollama"]

    async def statuses(self) -> List[ProviderStatus]:
        out: List[ProviderStatus] = []
        for kind in ("gemini", "openai", "ollama"):
            provider = self._provider(kind)
            if provider is None:
                continue
            try:
                out.append(await provider.status())
            except Exception as exc:  # pragma: no cover - defensive
                out.append(ProviderStatus(kind, "cloud", "", False, False, str(exc)))
        return out

    async def active_provider(self) -> Optional[ProviderStatus]:
        """Best-effort description of which provider a request would use now."""
        for kind in self._order():
            provider = self._provider(kind)
            if provider is None:
                continue
            status = await provider.status()
            if kind == "ollama":
                if status.online:
                    return status
                continue
            if status.configured:
                return status
        return None

    # --------------------------------------------------------------- streaming
    async def stream(
        self,
        messages: Messages,
        system: str = "",
        images: Optional[Sequence[Image]] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Yield router events: provider / token / provider_error.

        Raises :class:`ProviderError` when every candidate provider failed.
        """
        errors: List[str] = []
        for kind in self._order():
            provider = self._provider(kind)
            if provider is None:
                continue
            status = await provider.status()
            if kind != "ollama" and not status.configured:
                errors.append(f"{kind}: not configured")
                continue
            if kind == "ollama" and not status.online:
                errors.append(f"ollama: {status.detail}")
                continue
            started = False
            try:
                async for token in provider.stream(messages, system, images):
                    if not started:
                        started = True
                        yield {
                            "type": "provider",
                            "provider": provider.name,
                            "model": provider.model,
                            "kind": provider.kind,
                            "online": provider.kind == "cloud",
                        }
                    yield {"type": "token", "text": token}
                if started:
                    return
                errors.append(f"{kind}: empty response")
            except ProviderError as exc:
                log.warning("provider %s failed: %s", kind, exc)
                errors.append(f"{kind}: {exc}")
                yield {"type": "provider_error", "provider": kind, "error": str(exc)}
            except Exception as exc:  # pragma: no cover - network surprises
                log.warning("provider %s crashed: %s", kind, exc)
                errors.append(f"{kind}: {type(exc).__name__}: {exc}")
                yield {"type": "provider_error", "provider": kind, "error": f"{type(exc).__name__}: {exc}"}
        raise ProviderError("; ".join(errors) or "No AI provider is configured.")

    async def complete(
        self,
        messages: Messages,
        system: str = "",
        images: Optional[Sequence[Image]] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """Non-streaming completion; returns (text, provider info)."""
        text_parts: List[str] = []
        info: Dict[str, Any] = {"provider": "none", "model": "", "kind": "none", "online": False}
        async for event in self.stream(messages, system, images):
            if event["type"] == "provider":
                info = {
                    "provider": event["provider"],
                    "model": event["model"],
                    "kind": event["kind"],
                    "online": event["online"],
                }
            elif event["type"] == "token":
                text_parts.append(event["text"])
        return "".join(text_parts).strip(), info

    def any_configured(self) -> bool:
        sm = self.settings_manager
        return bool(sm.secret("gemini_api_key") or sm.secret("openai_api_key"))
