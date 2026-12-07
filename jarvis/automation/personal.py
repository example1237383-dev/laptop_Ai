"""Personal memory, reminders, tasks and daily planning tools."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from ..security.permissions import ToolPermissionError, ToolSpec


def tool_remember(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    value = str(args.get("value") or args.get("text") or "").strip()
    if not value:
        raise ToolPermissionError("What should I remember?")
    key = str(args.get("key") or "").strip()
    if not key:
        words = re.findall(r"[a-zA-Z0-9']+", value)
        key = " ".join(words[:6])[:80] or "note"
    saved = ctx.memory.remember(key, value[:2000])
    return {
        "summary": f"Noted. I will remember that {value[:160]}",
        "data": {"memory": saved},
    }


def tool_recall(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    facts = ctx.memory.facts(40)
    query = str(args.get("query") or "").strip().lower()
    if query:
        facts = [f for f in facts if query in f["key"].lower() or query in f["value"].lower()]
    if not facts:
        return {"summary": "I have nothing stored about that yet.", "data": {"facts": []}}
    lines = "; ".join(f"{f['key']} -> {f['value'][:160]}" for f in facts[:10])
    return {"summary": f"Here is what I remember: {lines}.", "data": {"facts": facts}}


def tool_forget(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    key = str(args.get("key") or "").strip()
    if not key:
        raise ToolPermissionError("Which memory should I forget?")
    removed = ctx.memory.forget(key)
    return {
        "summary": f"Forgotten: {key}." if removed else f"I had nothing stored under '{key}'.",
        "data": {"removed": removed},
    }


def _parse_due(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    text = raw.strip().lower()
    now = datetime.now()
    match = re.match(r"in\s+(\d+)\s*(minute|minutes|min|hour|hours|day|days)", text)
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        if unit.startswith("min"):
            return now + timedelta(minutes=amount)
        if unit.startswith("hour"):
            return now + timedelta(hours=amount)
        return now + timedelta(days=amount)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%H:%M"):
        try:
            parsed = datetime.strptime(text, fmt)
            if fmt == "%H:%M":
                return now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
            return parsed
        except ValueError:
            continue
    return None


def tool_add_reminder(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    text = str(args.get("text") or "").strip()
    if not text:
        raise ToolPermissionError("What should I remind you about?")
    due = _parse_due(args.get("due_at") or args.get("when"))
    row = ctx.memory.add_reminder(text, due)
    when = f" at {due.strftime('%H:%M on %d %b')}" if due else ""
    return {"summary": f"Reminder set{when}: {text}.", "data": {"reminder": row}}


def tool_list_reminders(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    rows = ctx.memory.reminders()
    if not rows:
        return {"summary": "You have no active reminders.", "data": {"reminders": []}}
    lines = "; ".join(r["text"] for r in rows[:10])
    return {"summary": f"Active reminders: {lines}.", "data": {"reminders": rows}}


def tool_add_task(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    title = str(args.get("title") or "").strip()
    if not title:
        raise ToolPermissionError("What is the task?")
    row = ctx.memory.add_task(title, str(args.get("notes") or ""), int(args.get("priority") or 2))
    return {"summary": f"Added the task: {title}.", "data": {"task": row}}


def tool_list_tasks(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    rows = ctx.memory.tasks()
    open_rows = [r for r in rows if r["status"] != "done"]
    if not rows:
        return {"summary": "Your task list is empty.", "data": {"tasks": []}}
    lines = "; ".join(f"[{r['status']}] {r['title']}" for r in open_rows[:10])
    return {
        "summary": f"You have {len(open_rows)} open task(s): {lines}." if open_rows else "All tasks are done.",
        "data": {"tasks": rows},
    }


def tool_complete_task(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    task_id = args.get("id")
    if task_id is None:
        raise ToolPermissionError("Which task number should I complete?")
    ok = ctx.memory.set_task_status(int(task_id), "done")
    return {
        "summary": f"Task {task_id} marked done." if ok else f"I could not find task {task_id}.",
        "data": {"ok": ok},
    }


async def tool_plan_day(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    tasks = [t for t in ctx.memory.tasks() if t["status"] != "done"]
    reminders = ctx.memory.reminders()
    facts = ctx.memory.facts(6)
    if not tasks and not reminders:
        return {
            "summary": "Your list is clear. Tell me your goals and I will build a plan around them.",
            "data": {"plan": ""},
        }
    context_lines = [f"- task: {t['title']} (priority {t['priority']})" for t in tasks[:15]]
    context_lines += [f"- reminder: {r['text']}" for r in reminders[:10]]
    context_lines += [f"- about the user: {f['key']} = {f['value'][:120]}" for f in facts]
    prompt = (
        "Build a realistic plan for today from this list. Use short time blocks, put the "
        "highest priority items first, and keep it under 120 words.\n\n" + "\n".join(context_lines)
    )
    if ctx.router is None:
        return {
            "summary": "Your open items: " + "; ".join(t["title"] for t in tasks[:8]) + ".",
            "data": {"plan": "", "tasks": tasks, "reminders": reminders},
        }
    try:
        plan, info = await ctx.router.complete(
            [{"role": "user", "content": prompt}], system=ctx.settings_manager.get().personality
        )
    except Exception as exc:
        return {
            "status": "error",
            "summary": (
                "I can see your tasks but no AI provider is available to plan the day "
                f"({exc}). Open items: " + "; ".join(t["title"] for t in tasks[:8]) + "."
            ),
            "data": {"tasks": tasks, "reminders": reminders},
        }
    return {
        "summary": plan,
        "data": {"plan": plan, "provider": info.get("provider"), "online": info.get("online")},
    }


def specs() -> List[ToolSpec]:
    return [
        ToolSpec(
            name="remember",
            description="Store a long-term memory about the user.",
            handler=tool_remember,
            params={"key": "string?", "value": "string"},
            category="memory",
            read_only=False,
        ),
        ToolSpec(
            name="recall_memory",
            description="Recall stored long-term memories, optionally filtered by a query.",
            handler=tool_recall,
            params={"query": "string?"},
            category="memory",
            read_only=True,
        ),
        ToolSpec(
            name="forget_memory",
            description="Delete one stored memory by key.",
            handler=tool_forget,
            params={"key": "string"},
            category="memory",
            read_only=False,
            dangerous=True,
            confirm_reason="Forgetting a memory removes it permanently.",
        ),
        ToolSpec(
            name="add_reminder",
            description="Create a reminder, optionally with a due time such as 'in 20 minutes' or '18:30'.",
            handler=tool_add_reminder,
            params={"text": "string", "due_at": "string?"},
            category="productivity",
            read_only=False,
        ),
        ToolSpec(
            name="list_reminders",
            description="List active reminders.",
            handler=tool_list_reminders,
            params={},
            category="productivity",
            read_only=True,
        ),
        ToolSpec(
            name="add_task",
            description="Add a task to the task list.",
            handler=tool_add_task,
            params={"title": "string", "notes": "string?", "priority": "int?"},
            category="productivity",
            read_only=False,
        ),
        ToolSpec(
            name="list_tasks",
            description="List tasks and their status.",
            handler=tool_list_tasks,
            params={},
            category="productivity",
            read_only=True,
        ),
        ToolSpec(
            name="complete_task",
            description="Mark a task as done by its id.",
            handler=tool_complete_task,
            params={"id": "int"},
            category="productivity",
            read_only=False,
        ),
        ToolSpec(
            name="plan_day",
            description="Build a plan for today from the user's tasks and reminders.",
            handler=tool_plan_day,
            params={},
            category="productivity",
            read_only=True,
        ),
    ]
