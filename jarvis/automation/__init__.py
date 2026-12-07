"""Tool wiring: one registry with every automation module registered."""
from __future__ import annotations

from typing import Any

from . import apps, documents, files, media, personal, system, web
from .registry import ToolContext, ToolRegistry

MODULES = (apps, system, files, media, web, documents, personal)


def build_registry(permissions: Any, audit: Any) -> ToolRegistry:
    registry = ToolRegistry(permissions, audit)
    for module in MODULES:
        for spec in module.specs():
            registry.register(spec)
    return registry


__all__ = ["build_registry", "ToolContext", "ToolRegistry", "MODULES"]
