"""Tool registry: validation, permissions, confirmation tokens and audit.

A tool handler receives ``(args: dict, ctx: ToolContext)`` and returns a dict
containing at least ``summary`` (human readable, JARVIS speaks it) and
optionally ``data`` (structured payload for the UI).
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..security.permissions import PermissionManager, ToolPermissionError, ToolSpec

log = logging.getLogger(__name__)

CONFIRM_TTL_SECONDS = 180


@dataclass
class ToolContext:
    settings_manager: Any
    permissions: PermissionManager
    memory: Any
    audit: Any
    router: Any = None


@dataclass
class PendingCall:
    token: str
    tool: str
    args: Dict[str, Any]
    actor: str
    reason: str
    created: float = field(default_factory=time.time)


class ToolRegistry:
    def __init__(self, permissions: PermissionManager, audit: Any) -> None:
        self.permissions = permissions
        self.audit = audit
        self.memory: Any = None
        self.router: Any = None
        self._tools: Dict[str, ToolSpec] = {}
        self._pending: Dict[str, PendingCall] = {}
        self._lock = asyncio.Lock()

    def bind(self, memory: Any = None, router: Any = None) -> None:
        """Attach optional services so direct execute() calls still get a context."""
        if memory is not None:
            self.memory = memory
        if router is not None:
            self.router = router

    def _default_ctx(self) -> "ToolContext":
        return ToolContext(
            settings_manager=self.permissions.settings_manager,
            permissions=self.permissions,
            memory=self.memory,
            audit=self.audit,
            router=self.router,
        )

    # ------------------------------------------------------------- registration
    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def names(self) -> List[str]:
        return sorted(self._tools)

    def list(self) -> List[Dict[str, Any]]:
        return [self._tools[name].schema() for name in self.names()]

    # ---------------------------------------------------------------- execution
    async def execute(
        self,
        name: str,
        args: Optional[Dict[str, Any]] = None,
        actor: str = "user",
        approved: bool = False,
        ctx: Optional[ToolContext] = None,
    ) -> Dict[str, Any]:
        args = dict(args or {})
        spec = self._tools.get(name)
        if spec is None:
            return {"status": "error", "tool": name, "summary": f"Unknown tool '{name}'.", "data": {}}
        if ctx is None:
            ctx = self._default_ctx()

        decision = self.permissions.check_tool(spec, approved=approved)
        if not decision["allowed"]:
            self.audit.log(f"tool:{name}", actor=actor, detail=args, status="denied")
            return {"status": "denied", "tool": name, "summary": decision["reason"], "data": {}}

        if decision["needs_confirmation"]:
            token = secrets.token_urlsafe(16)
            self._pending[token] = PendingCall(token, name, args, actor, decision["reason"])
            self.audit.log(f"tool:{name}", actor=actor, detail=args, status="awaiting_confirmation")
            return {
                "status": "needs_confirmation",
                "tool": name,
                "token": token,
                "summary": decision["reason"],
                "reason": decision["reason"],
                "args": args,
                "data": {},
            }

        return await self._run(spec, args, actor, ctx)

    async def _run(
        self,
        spec: ToolSpec,
        args: Dict[str, Any],
        actor: str,
        ctx: Optional[ToolContext],
    ) -> Dict[str, Any]:
        if ctx is None:
            return {"status": "error", "tool": spec.name, "summary": "Internal error: no tool context.", "data": {}}
        started = time.perf_counter()
        try:
            result = spec.handler(args, ctx)
            if asyncio.iscoroutine(result):
                result = await result
            result = dict(result or {})
            result.setdefault("summary", "Done.")
            result.setdefault("data", {})
            result["status"] = result.get("status", "ok")
            result["tool"] = spec.name
            elapsed = round((time.perf_counter() - started) * 1000)
            self.audit.log(
                f"tool:{spec.name}",
                actor=actor,
                detail={"args": args, "status": result["status"], "ms": elapsed},
                status=result["status"],
            )
            return result
        except ToolPermissionError as exc:
            self.audit.log(f"tool:{spec.name}", actor=actor, detail={"args": args, "error": str(exc)}, status="denied")
            return {"status": "denied", "tool": spec.name, "summary": str(exc), "data": {}}
        except FileNotFoundError as exc:
            self.audit.log(f"tool:{spec.name}", actor=actor, detail={"args": args, "error": str(exc)}, status="error")
            return {"status": "error", "tool": spec.name, "summary": f"Not found: {exc}", "data": {}}
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("tool %s failed", spec.name)
            self.audit.log(
                f"tool:{spec.name}", actor=actor, detail={"args": args, "error": str(exc)}, status="error"
            )
            return {
                "status": "error",
                "tool": spec.name,
                "summary": f"{spec.name} failed: {exc}",
                "data": {},
            }

    # ------------------------------------------------------------ confirmations
    def pending(self) -> List[Dict[str, Any]]:
        self._expire()
        return [
            {
                "token": p.token,
                "tool": p.tool,
                "args": p.args,
                "reason": p.reason,
                "age_seconds": int(time.time() - p.created),
            }
            for p in self._pending.values()
        ]

    async def resolve(
        self,
        token: str,
        approve: bool,
        ctx: Optional[ToolContext] = None,
        actor: str = "user",
    ) -> Dict[str, Any]:
        self._expire()
        pending = self._pending.pop(token, None)
        if pending is None:
            return {"status": "error", "tool": "", "summary": "That confirmation expired or was already used.", "data": {}}
        spec = self._tools.get(pending.tool)
        if spec is None:
            return {"status": "error", "tool": pending.tool, "summary": "Tool no longer available.", "data": {}}
        if not approve:
            self.audit.log(f"tool:{pending.tool}", actor=actor, detail=pending.args, status="cancelled_by_user")
            return {
                "status": "cancelled",
                "tool": pending.tool,
                "summary": "Cancelled. I have not performed that action.",
                "data": {},
            }
        return await self._run(spec, pending.args, actor, ctx)

    def _expire(self) -> None:
        now = time.time()
        for token in [t for t, p in self._pending.items() if now - p.created > CONFIRM_TTL_SECONDS]:
            self._pending.pop(token, None)
