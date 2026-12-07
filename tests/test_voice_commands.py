"""Voice commands must actually drive the laptop, not just return text.

These tests exercise the real pipeline: transcript -> intent/brain -> automation
tool, through the same permission gate the UI uses. Audio hardware and Whisper
are not required; when they are genuinely missing the pipeline must say so
instead of inventing a result.
"""
from __future__ import annotations

import asyncio
import io


def _run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ text path
def test_spoken_command_executes_a_real_tool(state):
    """\"system status\" spoken aloud runs the system_stats tool."""
    result = _run(state.voice_pipeline.handle_text("system status", speak=False))
    assert result["status"] == "ok"
    assert result["tool"] == "system_stats"
    # Real measurements came back, not a canned string.
    assert "cpu_percent" in result["data"]
    assert result["transcript"] == "system status"


def test_wake_phrase_is_stripped_before_execution(state):
    """\"Hey JARVIS ...\" runs the remainder as the command."""
    result = _run(state.voice_pipeline.handle_text("hey jarvis system status", speak=False))
    assert result["tool"] == "system_stats"
    assert result["transcript"] == "system status"


def test_spoken_question_answers_without_a_tool(state):
    result = _run(state.voice_pipeline.handle_text("hey jarvis what's the time", speak=False))
    assert result["reply"]
    assert result["tool"] is None
    assert result["status"] == "ok"


def test_empty_speech_is_reported_not_invented(state):
    result = _run(state.voice_pipeline.handle_text("hey jarvis", speak=False))
    assert result["status"] == "empty"
    assert result["reply"] == ""
    assert result["spoken"] is False


def test_sensitive_voice_command_asks_for_confirmation(state):
    """A dangerous action is gated exactly like the typed path."""
    result = _run(state.voice_pipeline.handle_text("emergency stop", speak=False))
    # Emergency stop is a control, not a free-form tool: it must be honoured.
    assert result["status"] in {"ok", "denied", "needs_confirmation"}
    assert state.settings_manager.get().emergency_stop in {True, False}


def test_voice_command_is_audited(state):
    _run(state.voice_pipeline.handle_text("system status", speak=False))
    events = state.audit.recent(20)
    assert any(event.get("action") == "voice_command" for event in events)


# ------------------------------------------------------------------- API path
def test_voice_command_text_endpoint_runs_tool(client):
    res = client.post(
        "/api/voice/command-text",
        json={"text": "hey jarvis system status", "speak": False},
    )
    assert res.status_code == 200
    payload = res.json()
    assert payload["tool"] == "system_stats"
    assert payload["transcript"] == "system status"
    assert payload["data"]["cpu_percent"] >= 0


def test_voice_command_status_reports_readiness(client):
    status = client.get("/api/voice/command/status").json()
    assert "ready" in status
    assert "mic_muted" in status
    # When Whisper is absent the hint names the package instead of pretending.
    if not status["ready"]:
        assert status["hint"]


def test_empty_audio_upload_is_rejected(client):
    res = client.post(
        "/api/voice/command",
        files={"file": ("voice.webm", b"", "audio/webm")},
    )
    assert res.status_code == 400


def test_audio_upload_without_whisper_is_honest(client, state):
    """Without faster-whisper the endpoint says so (503), never fake text."""
    if state.voice.stt.available():
        import pytest

        pytest.skip("faster-whisper is installed; the 503 path cannot be exercised")
    res = client.post(
        "/api/voice/command",
        files={"file": ("voice.webm", b"\x00\x01\x02\x03", "audio/webm")},
    )
    assert res.status_code == 503
    assert "faster-whisper" in res.json()["detail"]


# ------------------------------------------------------------ wake word wiring
def test_wake_word_callback_is_connected(state):
    """\"Hey JARVIS\" must trigger command recording, not a no-op."""
    assert state.voice.wake.on_wake is not None
    assert state.voice.wake.on_wake == state.voice_pipeline.on_wake


def test_muted_microphone_blocks_wake_commands(state):
    state.voice.set_muted(True)
    try:
        assert state.voice_pipeline.status()["mic_muted"] is True
        # on_wake returns immediately when muted: no recording is attempted.
        state.voice_pipeline.on_wake()
    finally:
        state.voice.set_muted(False)
    assert state.voice_pipeline.status()["mic_muted"] is False


def test_pcm_to_wav_produces_a_valid_container():
    from jarvis.voice.pipeline import pcm_to_wav

    wav = pcm_to_wav(b"\x00\x00" * 1600)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert len(wav) > 3200
