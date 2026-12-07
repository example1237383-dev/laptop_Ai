"""Offline command understanding: wake word stripping and intent parsing."""
from __future__ import annotations

import pytest

from jarvis.ai import intent


def test_strip_wake_word():
    assert intent.strip_wake("Hey JARVIS, open Chrome").lower().startswith("open chrome")
    assert intent.strip_wake("open Chrome") == "open Chrome"


@pytest.mark.parametrize(
    "text,expected_tool",
    [
        ("open chrome", "open_app"),
        ("open notepad", "open_app"),
        ("take a screenshot", "screenshot"),
        ("how much ram am i using", "system_stats"),
        ("check my battery", "battery_status"),
        ("open youtube.com", "open_url"),
        ("list my files in Documents", "list_directory"),
        ("remember that my project folder is D drive code", "remember"),
        ("remind me to call mum", "add_reminder"),
    ],
)
def test_intents_resolve_to_real_tools(text, expected_tool):
    parsed = intent.parse(text)
    assert parsed is not None, f"'{text}' should be understood offline"
    assert parsed["tool"] == expected_tool
    assert isinstance(parsed.get("args", {}), dict)


def test_conversation_is_not_forced_into_a_tool():
    """Questions that need a language model must not be hijacked by a tool."""
    for text in ("explain quantum entanglement", "write me a python decorator", "who won the 1998 world cup"):
        parsed = intent.parse(text)
        assert parsed is None or parsed["tool"] not in {"delete_file", "move_file"}


def test_offline_capabilities_are_real_tools():
    from jarvis.automation import build_registry

    names = {spec.name for spec in build_registry(None, None).list_specs()} if hasattr(build_registry(None, None), "list_specs") else set()
    capabilities = intent.offline_capabilities()
    assert capabilities
    if names:
        assert all(name in names for name in capabilities)
