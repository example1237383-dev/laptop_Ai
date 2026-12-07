"""AI providers: Google Gemini, any OpenAI-compatible endpoint, and local Ollama.

Each provider implements the same streaming interface. Nothing is simulated: if
a provider is unreachable or unconfigured it raises :class:`ProviderError` and
the router falls through to the next option. Offline behaviour is therefore
truthful - JARVIS only claims cloud reasoning when a cloud call actually ran.
"""
from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence, Tuple

import httpx

log = logging.getLogger(__name__)

Messages = Sequence[Dict[str, Any]]
Image = Tuple[str, bytes]  # (mime_type, raw bytes)


class ProviderError(RuntimeError):
    def __init__(self, message: str, provider: str = "", status: Optional[int] = None) -> None:
        super().__init__(message)
        self.provider = provider
        self.status = status


@dataclass
class ProviderStatus:
    name: str
    kind: str  # cloud | local
    model: str
    configured: bool
    online: bool
    detail: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "model": self.model,
            "configured": self.configured,
            "online": self.online,
            "detail": self.detail,
        }


def _image_parts(images: Optional[Sequence[Image]]) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for mime, raw in images or []:
        out.append((mime, base64.b64encode(raw).decode("ascii")))
    return out


class BaseProvider:
    name = "base"
    kind = "cloud"

    def __init__(self, model: str, temperature: float = 0.7, timeout: float = 90.0) -> None:
        self.model = model
        self.temperature = temperature
        self.timeout = timeout

    async def status(self) -> ProviderStatus:  # pragma: no cover - overridden
        raise NotImplementedError

    async def stream(
        self,
        messages: Messages,
        system: str,
        images: Optional[Sequence[Image]] = None,
    ) -> AsyncIterator[str]:  # pragma: no cover - overridden
        raise NotImplementedError
        yield ""  # pragma: no cover

    async def complete(
        self,
        messages: Messages,
        system: str,
        images: Optional[Sequence[Image]] = None,
    ) -> str:
        chunks: List[str] = []
        async for piece in self.stream(messages, system, images):
            chunks.append(piece)
        return "".join(chunks).strip()


# --------------------------------------------------------------------------- Gemini
class GeminiProvider(BaseProvider):
    name = "gemini"
    kind = "cloud"
    BASE = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, api_key: str, model: str = "gemini-2.0-flash", **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        self.api_key = (api_key or "").strip()

    async def status(self) -> ProviderStatus:
        return ProviderStatus(
            name=self.name,
            kind=self.kind,
            model=self.model,
            configured=bool(self.api_key),
            online=False,  # proven by an actual call, not by guessing
            detail="API key present" if self.api_key else "Set GEMINI_API_KEY in Settings",
        )

    def _payload(self, messages: Messages, system: str, images: Optional[Sequence[Image]]) -> Dict[str, Any]:
        contents: List[Dict[str, Any]] = []
        for msg in messages:
            role = "model" if msg.get("role") == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": str(msg.get("content", ""))}]})
        if images:
            parts = contents[-1]["parts"] if contents else []
            for mime, b64 in _image_parts(images):
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})
            if not contents:
                contents.append({"role": "user", "parts": parts})
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": self.temperature, "maxOutputTokens": 2048},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        return payload

    async def stream(
        self,
        messages: Messages,
        system: str,
        images: Optional[Sequence[Image]] = None,
    ) -> AsyncIterator[str]:
        if not self.api_key:
            raise ProviderError("Gemini API key is not configured.", self.name, 401)
        url = f"{self.BASE}/models/{self.model}:streamGenerateContent"
        params = {"alt": "sse", "key": self.api_key}
        payload = self._payload(messages, system, images)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream("POST", url, params=params, json=payload) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "ignore")[:400]
                    raise ProviderError(f"Gemini HTTP {resp.status_code}: {body}", self.name, resp.status_code)
                async for line in resp.aiter_lines():
                    line = (line or "").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    for candidate in chunk.get("candidates", []) or []:
                        for part in (candidate.get("content") or {}).get("parts", []) or []:
                            text = part.get("text")
                            if text:
                                yield text


# ------------------------------------------------------------- OpenAI compatible
class OpenAICompatibleProvider(BaseProvider):
    name = "openai"
    kind = "cloud"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        **kwargs: Any,
    ) -> None:
        super().__init__(model, **kwargs)
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")

    async def status(self) -> ProviderStatus:
        return ProviderStatus(
            name=self.name,
            kind=self.kind,
            model=self.model,
            configured=bool(self.api_key),
            online=False,
            detail=f"{self.base_url}" if self.api_key else "Set OPENAI_API_KEY in Settings",
        )

    def _messages(self, messages: Messages, system: str, images: Optional[Sequence[Image]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if system:
            out.append({"role": "system", "content": system})
        for msg in messages:
            out.append({"role": msg.get("role", "user"), "content": str(msg.get("content", ""))})
        if images and out:
            content: List[Dict[str, Any]] = [{"type": "text", "text": out[-1]["content"]}]
            for mime, b64 in _image_parts(images):
                content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            out[-1]["content"] = content
        return out

    async def stream(
        self,
        messages: Messages,
        system: str,
        images: Optional[Sequence[Image]] = None,
    ) -> AsyncIterator[str]:
        if not self.api_key:
            raise ProviderError("OpenAI-compatible API key is not configured.", self.name, 401)
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": self._messages(messages, system, images),
            "temperature": self.temperature,
            "stream": True,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream("POST", url, json=payload, headers=headers) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "ignore")[:400]
                    raise ProviderError(f"{self.name} HTTP {resp.status_code}: {body}", self.name, resp.status_code)
                async for line in resp.aiter_lines():
                    line = (line or "").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    for choice in chunk.get("choices", []) or []:
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            yield text


# --------------------------------------------------------------------------- Ollama
class OllamaProvider(BaseProvider):
    name = "ollama"
    kind = "local"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "llama3.2:3b", **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        self.base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")

    async def status(self) -> ProviderStatus:
        online, detail = await self.ping()
        return ProviderStatus(
            name=self.name,
            kind=self.kind,
            model=self.model,
            configured=True,
            online=online,
            detail=detail,
        )

    async def ping(self) -> Tuple[bool, str]:
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
            if resp.status_code != 200:
                return False, f"HTTP {resp.status_code}"
            tags = [m.get("name", "") for m in (resp.json().get("models") or [])]
            if self.model and tags and not any(t.split(":")[0] == self.model.split(":")[0] for t in tags):
                return True, f"running, model '{self.model}' not pulled yet (ollama pull {self.model})"
            return True, f"running with {len(tags)} local model(s)"
        except Exception as exc:
            return False, f"Ollama not reachable at {self.base_url} ({type(exc).__name__})"

    async def stream(
        self,
        messages: Messages,
        system: str,
        images: Optional[Sequence[Image]] = None,
    ) -> AsyncIterator[str]:
        payload_messages: List[Dict[str, Any]] = []
        if system:
            payload_messages.append({"role": "system", "content": system})
        for msg in messages:
            payload_messages.append({"role": msg.get("role", "user"), "content": str(msg.get("content", ""))})
        if images and payload_messages:
            payload_messages[-1]["images"] = [b64 for _, b64 in _image_parts(images)]
        payload = {
            "model": self.model,
            "messages": payload_messages,
            "stream": True,
            "options": {"temperature": self.temperature},
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                async with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", "ignore")[:400]
                        raise ProviderError(f"Ollama HTTP {resp.status_code}: {body}", self.name, resp.status_code)
                    async for line in resp.aiter_lines():
                        line = (line or "").strip()
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("error"):
                            raise ProviderError(str(chunk["error"]), self.name)
                        text = (chunk.get("message") or {}).get("content")
                        if text:
                            yield text
            except httpx.HTTPError as exc:
                raise ProviderError(f"Ollama unreachable: {exc}", self.name) from exc
