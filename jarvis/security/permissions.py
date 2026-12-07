"""Permission gate for automation.

Every tool invocation passes through :class:`PermissionManager`:

* the emergency stop blocks all mutating actions instantly
* dangerous tools require an explicit user confirmation (unless the user
  turned confirmation off, or already approved this exact call)
* filesystem paths must resolve inside an authorised root and must not target
  protected system locations
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


class ToolPermissionError(PermissionError):
    """Raised when a tool call violates a permission rule."""


@dataclass
class ToolSpec:
    name: str
    description: str
    handler: Callable[..., Any]
    params: Dict[str, Any] = field(default_factory=dict)
    category: str = "general"
    dangerous: bool = False
    read_only: bool = True
    platforms: Tuple[str, ...] = ("win32", "linux", "darwin")
    confirm_reason: str = ""

    def available(self) -> bool:
        return sys.platform in self.platforms

    def schema(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "params": self.params,
            "category": self.category,
            "dangerous": self.dangerous,
            "read_only": self.read_only,
            "available": self.available(),
            "confirm_reason": self.confirm_reason,
        }


def _windows_deny_roots() -> List[Path]:
    if os.name != "nt":
        return []
    roots = []
    for env in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(env)
        if value:
            roots.append(Path(value))
    home = Path.home()
    roots.append(home / ".ssh")
    roots.append(home / "AppData" / "Roaming" / "Microsoft")
    return roots


DENY_WRITE_ROOTS = _windows_deny_roots()


class PermissionManager:
    def __init__(self, settings_manager) -> None:
        self.settings_manager = settings_manager

    # ------------------------------------------------------------------ checks
    def emergency_stop(self) -> bool:
        return bool(self.settings_manager.get().emergency_stop)

    def check_tool(self, spec: ToolSpec, approved: bool = False) -> Dict[str, Any]:
        """Return ``{"allowed": bool, "needs_confirmation": bool, "reason": str}``."""
        settings = self.settings_manager.get()
        if os.environ.get("JARVIS_DEMO", "0") == "1" and not spec.read_only:
            return {
                "allowed": False,
                "needs_confirmation": False,
                "reason": (
                    "This hosted preview runs in read-only demo mode, so automation that "
                    "changes your computer is disabled. Install JARVIS locally for full control."
                ),
            }
        if settings.emergency_stop and not spec.read_only:
            return {
                "allowed": False,
                "needs_confirmation": False,
                "reason": "Emergency stop is active - all actions are blocked until you re-enable JARVIS.",
            }
        if not spec.available():
            return {
                "allowed": False,
                "needs_confirmation": False,
                "reason": f"'{spec.name}' requires {', '.join(spec.platforms)}; this host is {sys.platform}.",
            }
        needs = bool(spec.dangerous and settings.require_confirmation and not approved)
        return {
            "allowed": True,
            "needs_confirmation": needs,
            "reason": spec.confirm_reason or ("Confirmation required for this action." if needs else ""),
        }

    # ------------------------------------------------------------------- paths
    def resolve_path(self, raw: str, mode: str = "read", must_exist: bool = False) -> Path:
        if not raw or not str(raw).strip():
            raise ToolPermissionError("A path is required.")
        candidate = Path(str(raw)).expanduser()
        if not candidate.is_absolute():
            base = self.settings_manager.get().roots[0] if self.settings_manager.get().roots else Path.home()
            candidate = base / candidate
        try:
            resolved = candidate.resolve(strict=False)
        except OSError as exc:  # pragma: no cover - exotic paths
            raise ToolPermissionError(f"Invalid path: {exc}") from exc

        roots = self.settings_manager.get().roots
        if not any(_is_within(resolved, root) for root in roots):
            raise ToolPermissionError(
                "Access denied: that location is outside the folders you authorised "
                f"({', '.join(str(r) for r in roots)}). Add it in Settings -> Authorised folders."
            )
        if mode == "write":
            for denied in DENY_WRITE_ROOTS:
                if _is_within(resolved, denied):
                    raise ToolPermissionError(f"Access denied: '{denied}' is a protected system location.")
        if must_exist and not resolved.exists():
            raise ToolPermissionError(f"Not found: {resolved}")
        return resolved

    def authorised_roots(self) -> Sequence[str]:
        return [str(p) for p in self.settings_manager.get().roots]


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except ValueError:
        return False
    except OSError:  # pragma: no cover
        return False
