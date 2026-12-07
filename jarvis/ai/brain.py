"""The JARVIS brain.

Responsibilities
----------------
1. persist the conversation (SQLite, local-first)
2. resolve deterministic computer commands without needing any language model
3. stream a language-model answer for everything else, with automatic
   online -> local switching handled by :class:`jarvis.ai.router.AIRouter`
4. let the model select tools through a strict JSON protocol, and never let it
   invent a tool result
5. report honestly when no language model is reachable
"""
from __future__ import annotations

import json
import logging
import platform
from datetime import datetime
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence

from ..automation import ToolContext, build_registry
from ..automation.registry import ToolRegistry
from ..security.permissions import PermissionManager
from . import intent
from .router import AIRouter
from .providers import ProviderError

log = logging.getLogger(__name__)

TOOL_PROTOCOL = """TOOL PROTOCOL
When the user asks you to do something on the computer, reply with ONLY a single
JSON object and nothing else, exactly in this shape:
{"tool": "<tool_name>", "args": {<arguments>}}
Available tools:
{tools}
Rules for tools:
- Use one tool per turn. Never invent tool names, never invent results.
- If the request is a question you can answer yourself, answer in plain text.
- If a needed detail is missing (for example a file path), ask for it in plain text.
- Dangerous tools will be confirmed with the user by the system before running.
"""


class JarvisBrain:
    def __init__(
        self,
        settings_manager,
        memory,
        audit,
        router: Optional[AIRouter] = None,
        registry: Optional[ToolRegistry] = None,
    ) -> None:
        self.settings_manager = settings_manager
        self.memory = memory
        self.audit = audit
        self.router = router or AIRouter(settings_manager)
        self.permissions = PermissionManager(settings_manager)
        self.registry = registry or build_registry(self.permissions, audit)
        self.ctx = ToolContext(
            settings_manager=settings_manager,
            permissions=self.permissions,
            memory=memory,
            audit=audit,
            router=self.router,
        )

    # ------------------------------------------------------------------ prompt
    def _tool_catalog(self) -> str:
        lines = []
        for schema in self.registry.list():
            params = schema.get("params") or {}
            args = ", ".join(f"{k}: {v}" for k, v in params.items()) or "none"
            flag = " [requires confirmation]" if schema.get("dangerous") else ""
            lines.append(f"- {schema['name']}({args}) - {schema['description']}{flag}")
        return "\n".join(lines)

    def system_prompt(self) -> str:
        settings = self.settings_manager.get()
        now = datetime.now()
        parts = [
            settings.personality.strip(),
            "",
            f"Current local time: {now.strftime('%A %d %B %Y, %H:%M')}.",
            f"Host platform: {platform.system()} {platform.release()}.",
            f"Preferred language/locale: {settings.language} (English, including Indian English).",
            "You are running inside the JARVIS desktop application with real automation tools.",
            "Speak concisely: one to four sentences unless the user asks for detail.",
            "",
            TOOL_PROTOCOL.format(tools=self._tool_catalog()),
        ]
        if settings.memory_enabled:
            block = self.memory.memory_block()
            if block:
                parts += ["", "LONG-TERM MEMORY ABOUT THE USER", block]
        return "\n".join(parts)

    def _messages(self, text: str, conversation_id: str) -> List[Dict[str, str]]:
        settings = self.settings_manager.get()
        history = self.memory.history(conversation_id, limit=settings.max_history) if settings.memory_enabled else []
        # the current user message is already persisted; drop the trailing copy
        if history and history[-1]["role"] == "user" and history[-1]["content"] == text:
            history = history[:-1]
        messages = [{"role": m["role"], "content": m["content"]} for m in history if m["role"] in ("user", "assistant")]
        messages.append({"role": "user", "content": text})
        return messages

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
        candidate = raw.strip()
        if candidate.startswith("```"):
            candidate = candidate.strip("`")
            if candidate.lower().startswith("json"):
                candidate = candidate[4:]
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            parsed = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def _offline_message(self, error: str) -> str:
        capabilities = "; ".join(intent.offline_capabilities())
        return (
            "No language model is reachable right now, so I am running on my built-in command "
            f"engine only ({error}). I can still: {capabilities}. "
            "For full conversation and reasoning, add a Gemini or OpenAI-compatible key in "
            "Settings, or start Ollama locally and pick a small model."
        )

    async def _run_directive(self, directive: Dict[str, Any], actor: str) -> Dict[str, Any]:
        if "reply" in directive:
            return {"reply": directive["reply"], "provider": "builtin", "online": False, "tool": None}
        if "control" in directive:
            action = directive["control"]
            if action == "emergency_stop":
                self.settings_manager.set_emergency_stop(True)
                self.audit.log("emergency_stop", actor=actor, detail={}, status="engaged")
                return {
                    "reply": "Emergency stop engaged. All automation is blocked until you say 'resume'.",
                    "provider": "builtin",
                    "online": False,
                    "tool": None,
                }
            if action == "resume":
                self.settings_manager.set_emergency_stop(False)
                self.audit.log("emergency_stop", actor=actor, detail={}, status="released")
                return {
                    "reply": "Emergency stop released. Automation is available again.",
                    "provider": "builtin",
                    "online": False,
                    "tool": None,
                }
        tool = directive.get("tool")
        if tool:
            result = await self.registry.execute(tool, directive.get("args") or {}, actor=actor, ctx=self.ctx)
            payload = {
                "reply": result.get("summary") or "",
                "provider": "builtin",
                "online": False,
                "tool": tool,
                "tool_status": result.get("status"),
                "data": result.get("data") or {},
            }
            if result.get("status") == "needs_confirmation":
                payload["confirmation"] = {
                    "token": result.get("token"),
                    "tool": tool,
                    "args": result.get("args") or {},
                    "reason": result.get("reason") or result.get("summary"),
                }
            return payload
        return {"reply": "I did not understand that command.", "provider": "builtin", "online": False, "tool": None}

    # ------------------------------------------------------------------ streaming
    async def stream(
        self,
        text: str,
        conversation_id: Optional[str] = None,
        actor: str = "user",
        source: str = "desktop",
        images: Optional[Sequence[Any]] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        settings = self.settings_manager.get()
        conv_id = self.memory.ensure_conversation(conversation_id)
        self.memory.add_message(conv_id, "user", text)
        yield {"type": "conversation", "conversation_id": conv_id}

        directive = intent.parse(text, settings, self.memory)
        if directive is not None:
            payload = await self._run_directive(directive, actor)
            reply = payload.pop("reply")
            self.memory.add_message(conv_id, "assistant", reply, provider=payload.get("provider"), online=False)
            yield {"type": "token", "text": reply}
            yield {"type": "done", "reply": reply, "conversation_id": conv_id, **payload}
            return

        if settings.ai_mode == "offline":
            reply = self._offline_message("AI mode is set to offline")
            self.memory.add_message(conv_id, "assistant", reply, provider="builtin", online=False)
            yield {"type": "token", "text": reply}
            yield {"type": "done", "reply": reply, "conversation_id": conv_id, "provider": "builtin", "online": False}
            return

        messages = self._messages(text, conv_id)
        system = self.system_prompt()
        provider_info: Dict[str, Any] = {"provider": "none", "model": "", "online": False}
        collected: List[str] = []
        buffer = ""
        decided = False
        mode = "text"
        tool_call: Optional[Dict[str, Any]] = None

        try:
            async for event in self.router.stream(messages, system=system, images=images):
                etype = event.get("type")
                if etype == "provider":
                    provider_info = {
                        "provider": event.get("provider"),
                        "model": event.get("model"),
                        "online": bool(event.get("online")),
                    }
                    yield {"type": "provider", **provider_info}
                elif etype == "provider_error":
                    yield {"type": "provider_error", "provider": event.get("provider"), "error": event.get("error")}
                elif etype == "token":
                    chunk = event.get("text") or ""
                    if decided:
                        if mode == "text":
                            collected.append(chunk)
                            yield {"type": "token", "text": chunk}
                        continue
                    buffer += chunk
                    stripped = buffer.lstrip()
                    if not stripped:
                        continue
                    if stripped.startswith("{"):
                        parsed = self._extract_json_object(stripped)
                        if parsed is None:
                            if len(buffer) > 4000:
                                decided, mode = True, "text"
                                collected.append(buffer)
                                yield {"type": "token", "text": buffer}
                            continue
                        if parsed.get("tool"):
                            decided, mode = True, "tool"
                            tool_call = parsed
                        else:
                            decided, mode = True, "text"
                            collected.append(buffer)
                            yield {"type": "token", "text": buffer}
                        continue
                    decided, mode = True, "text"
                    collected.append(buffer)
                    yield {"type": "token", "text": buffer}
        except ProviderError as exc:
            reply = self._offline_message(str(exc))
            self.audit.log("ai_unavailable", actor=actor, detail={"error": str(exc)[:400]}, status="fallback")
            self.memory.add_message(conv_id, "assistant", reply, provider="builtin", online=False)
            yield {"type": "token", "text": reply}
            yield {"type": "done", "reply": reply, "conversation_id": conv_id, "provider": "builtin", "online": False}
            return

        if mode == "tool" and tool_call:
            name = str(tool_call.get("tool"))
            args = tool_call.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            yield {"type": "tool_start", "tool": name}
            result = await self.registry.execute(name, args, actor=actor, ctx=self.ctx)
            reply = result.get("summary") or "Done."
            extra: Dict[str, Any] = {
                "tool": name,
                "tool_status": result.get("status"),
                "data": result.get("data") or {},
            }
            if result.get("status") == "needs_confirmation":
                extra["confirmation"] = {
                    "token": result.get("token"),
                    "tool": name,
                    "args": result.get("args") or {},
                    "reason": result.get("reason") or result.get("summary"),
                }
            self.memory.add_message(
                conv_id, "assistant", reply, provider=provider_info.get("provider"), online=provider_info.get("online")
            )
            yield {"type": "token", "text": reply}
            yield {"type": "done", "reply": reply, "conversation_id": conv_id, **provider_info, **extra}
            return

        reply = ("".join(collected) or buffer).strip()
        if not reply:
            reply = "I processed that but produced no answer. Please rephrase."
        self.memory.add_message(
            conv_id, "assistant", reply, provider=provider_info.get("provider"), online=provider_info.get("online")
        )
        yield {"type": "done", "reply": reply, "conversation_id": conv_id, **provider_info}

    # ------------------------------------------------------------------ one-shot
    async def handle(
        self,
        text: str,
        conversation_id: Optional[str] = None,
        actor: str = "user",
        source: str = "desktop",
        images: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]:
        final: Dict[str, Any] = {}
        async for event in self.stream(text, conversation_id, actor=actor, source=source, images=images):
            if event["type"] == "done":
                final = event
        return final

    async def confirm(self, token: str, approve: bool, actor: str = "user") -> Dict[str, Any]:
        result = await self.registry.resolve(token, approve, ctx=self.ctx, actor=actor)
        return result

    # ------------------------------------------------------------------ status
    async def status(self) -> Dict[str, Any]:
        settings = self.settings_manager.get()
        statuses = await self.router.statuses()
        active = next(
            (s.as_dict() for s in statuses if s.configured or s.online), None
        ) if statuses else None
        return {
            "ai_mode": settings.ai_mode,
            "providers": [s.as_dict() for s in statuses],
            "active": active,
            "online_capable": self.router.any_configured(),
            "emergency_stop": settings.emergency_stop,
            "tools": len(self.registry.list()),
        }
