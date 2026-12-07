"""Deterministic command engine.

JARVIS does not need a language model to control the computer. This module turns
natural phrasing into concrete tool calls, which means computer control keeps
working with no internet and no local model installed. The language model is
used for reasoning, conversation and anything outside this grammar.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

WAKE_PREFIX = re.compile(r"^\s*(?:hey|hi|ok|okay|yo)?\s*jarvis\b[\s,!:.\-]*", re.IGNORECASE)

URL_HINT = re.compile(r"^(?:https?://)?(?:www\.)?[a-z0-9][a-z0-9\-]*\.[a-z]{2,}(?:/\S*)?$", re.IGNORECASE)
PATH_HINT = re.compile(r"(^[a-zA-Z]:\\|^\\\\|^/|\\|/)")


def strip_wake(text: str) -> str:
    return WAKE_PREFIX.sub("", (text or "").strip()).strip()


def _arg(value: str) -> str:
    return (value or "").strip().strip("\"'").strip()


def parse(text: str, settings: Any = None, memory: Any = None) -> Optional[Dict[str, Any]]:
    """Return a directive dict or ``None`` when the phrase is not a command.

    Directive shapes:
      ``{"tool": name, "args": {...}}``  -> execute a tool
      ``{"reply": "..."}``               -> answer directly without a model
      ``{"control": name}``              -> UI/security control (emergency stop)
    """
    raw = strip_wake(text)
    if not raw:
        return None
    msg = raw.lower().strip(" .!?")

    # ------------------------------------------------------------- controls
    if re.fullmatch(r"(emergency stop|stop everything|halt jarvis|abort all actions)", msg):
        return {"control": "emergency_stop"}
    if re.fullmatch(r"(resume|re-enable jarvis|disable emergency stop)", msg):
        return {"control": "resume"}

    # ---------------------------------------------------------------- status
    if re.search(r"\b(cpu|ram|memory|system) (usage|status|load)\b", msg) or re.search(
        r"\bhow (much|many) (ram|memory|cpu)( cores?)?\b", msg
    ) or re.fullmatch(
        r"(system status|how('| i)s my (pc|computer|system|machine)( doing| running)?|status report)", msg
    ):
        return {"tool": "system_stats", "args": {}}
    if "battery" in msg:
        return {"tool": "battery_status", "args": {}}
    if re.search(r"\b(storage|disk space|free space|ssd space|drive space)\b", msg):
        return {"tool": "storage_status", "args": {}}
    if re.search(r"\bwhat('| i)?s the time\b|\bwhat time is it\b|\bcurrent time\b", msg):
        return {"reply": f"It is {datetime.now().strftime('%H:%M')} local time."}
    if re.search(r"\bwhat('| i)?s the date\b|\bwhat day is (it|today)\b|\btoday'?s date\b", msg):
        return {"reply": f"Today is {datetime.now().strftime('%A, %d %B %Y')}."}

    # ------------------------------------------------------------- reminders
    match = re.match(r"^(?:remind me (?:to|about)|add (?:a )?reminder(?: to| for)?)\s+(.+)$", msg)
    if match:
        body = match.group(1).strip()
        due = None
        due_match = re.search(r"\s+(in \d+ (?:minutes?|hours?|days?)|at \d{1,2}:\d{2})$", body)
        if due_match:
            due = due_match.group(1)
            body = body[: due_match.start()].strip()
        return {"tool": "add_reminder", "args": {"text": body, "due_at": due}}

    if re.search(r"\b(my|list|show)( reminders?)?\b.*\breminders?\b|^reminders$", msg):
        return {"tool": "list_reminders", "args": {}}

    # ----------------------------------------------------------------- tasks
    match = re.match(r"^(?:add (?:a )?task|add to (?:my )?tasks?|task)\s+(.+)$", msg)
    if match:
        return {"tool": "add_task", "args": {"title": match.group(1).strip()}}
    if re.search(r"\b(my|list|show)( tasks?)?\b.*\btasks?\b|^tasks$", msg):
        return {"tool": "list_tasks", "args": {}}
    if re.search(r"\bplan (my )?day\b|\bdaily plan\b|\bplan today\b", msg):
        return {"tool": "plan_day", "args": {}}

    # ---------------------------------------------------------------- memory
    match = re.match(r"^(?:remember|note|keep in mind)(?: that)?\s+(.+)$", msg)
    if match:
        return {"tool": "remember", "args": {"value": match.group(1).strip()}}
    if re.search(r"\bwhat do you remember\b|\brecall (my )?memor(y|ies)\b", msg):
        return {"tool": "recall_memory", "args": {}}

    # --------------------------------------------------------------- media
    if re.search(r"\b(screenshot|screen shot|screen capture|capture (the )?screen)\b", msg):
        return {"tool": "screenshot", "args": {}}
    match = re.search(r"\b(?:set )?(?:the )?volume (?:to )?(\d{1,3})\s*(?:percent|%)?", msg)
    if match:
        return {"tool": "set_volume", "args": {"level": int(match.group(1))}}
    if re.search(r"\b(volume up|turn it up|louder|increase volume)\b", msg):
        return {"tool": "set_volume", "args": {"level": 80}}
    if re.search(r"\b(volume down|turn it down|quieter|decrease volume)\b", msg):
        return {"tool": "set_volume", "args": {"level": 25}}
    if re.search(r"\b(mute|unmute)\b", msg):
        return {"tool": "media_control", "args": {"action": "mute"}}
    if re.search(r"\b(pause|resume|play)\b.*\b(music|song|track|video|playback)\b|\b(pause|resume) playback\b", msg):
        return {"tool": "media_control", "args": {"action": "play_pause"}}
    if re.search(r"\bnext (track|song)\b|\bskip (this )?(track|song)\b", msg):
        return {"tool": "media_control", "args": {"action": "next"}}
    if re.search(r"\bprevious (track|song)\b|\bgo back a (track|song)\b", msg):
        return {"tool": "media_control", "args": {"action": "previous"}}

    # -------------------------------------------------------------- documents
    match = re.search(r"(?:read|open|summari[sz]e|analys[ei])\s+(?:the\s+)?(?:pdf|document|file)\s+(.+\.pdf)", msg)
    if match:
        return {"tool": "read_pdf", "args": {"path": _arg(match.group(1))}}
    match = re.match(r"^(?:summari[sz]e)\s+(.+)$", msg)
    if match:
        return {"tool": "summarize_document", "args": {"path": _arg(match.group(1))}}

    # ------------------------------------------------------------------- web
    match = re.match(r"^(?:search(?: the web| online| for)?|google|look up|find on the (?:web|internet))\s+(.+)$", msg)
    if match:
        return {"tool": "web_search", "args": {"query": _arg(match.group(1))}}

    # ---------------------------------------------------------------- folder
    match = re.match(r"^(?:create|make|new)\s+(?:a\s+)?folder\s+(?:called\s+|named\s+)?(.+)$", msg)
    if match:
        return {"tool": "create_folder", "args": {"path": _arg(match.group(1))}}

    match = re.match(r"^(?:open|show)\s+(?:the\s+)?folder\s+(.+)$", msg)
    if match:
        return {"tool": "open_folder", "args": {"path": _arg(match.group(1))}}

    match = re.match(r"^(?:list|show)\s+(?:the\s+|my\s+)?(?:files|contents)\s+(?:in|of)\s+(.+)$", msg)
    if match:
        return {"tool": "list_directory", "args": {"path": _arg(match.group(1))}}

    # ---------------------------------------------------------------- search files
    match = re.match(r"^(?:find|locate|search for|where are)\s+(?:my\s+)?(.+)$", msg)
    if match and not msg.startswith(("search the web", "search online")):
        query = re.sub(r"\b(files?|folders?|documents?)\b", "", match.group(1)).strip()
        query = re.sub(r"\s{2,}", " ", query)
        if query:
            return {"tool": "find_files", "args": {"query": query}}

    # --------------------------------------------------------------- launching
    match = re.match(r"^(?:open|launch|start|run|go to)\s+(.+)$", msg)
    if match:
        target = _arg(match.group(1))
        lowered = target.lower()
        if URL_HINT.match(target) or lowered.startswith(("http://", "https://")):
            return {"tool": "open_url", "args": {"url": target}}
        if PATH_HINT.search(target):
            return {"tool": "open_folder", "args": {"path": target}}
        if lowered.startswith(("vs code", "vscode", "pycharm", "terminal", "powershell", "jupyter")):
            return {"tool": "launch_dev_env", "args": {"env": lowered}}
        return {"tool": "open_app", "args": {"app": lowered}}

    match = re.match(r"^(?:close|quit|exit|kill)\s+(.+)$", msg)
    if match:
        return {"tool": "close_app", "args": {"app": _arg(match.group(1)).lower()}}

    # ------------------------------------------------------------------- help
    if re.fullmatch(r"(help|what can you do|capabilities|commands|show commands)", msg):
        return {
            "reply": (
                "I can open and close applications, open websites and folders, search the web, "
                "find, rename, move and delete files with your confirmation, read and summarise PDFs, "
                "take screenshots, control media and volume, report CPU, RAM, storage and battery, "
                "set reminders and tasks, plan your day, and remember details you ask me to keep. "
                "Say 'emergency stop' to block every action instantly."
            )
        }

    return None


def offline_capabilities() -> List[str]:
    return [
        "open/close applications and websites",
        "find, list, create, rename, move and delete files (with confirmation)",
        "read and summarise PDFs, OCR images",
        "screenshots, media keys, volume control",
        "CPU, RAM, disk, battery and GPU readings",
        "reminders, tasks and daily planning",
        "long-term memory",
    ]
