"""Conversation memory and personal long-term memory (SQLite backed)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .db import Conversation, Database, MemoryFact, Message, Reminder, TaskItem, utcnow


class MemoryStore:
    def __init__(self, database: Database) -> None:
        self.db = database

    # ---------------------------------------------------------- conversations
    def create_conversation(self, title: str = "New conversation") -> Dict[str, Any]:
        conv_id = str(uuid.uuid4())
        with self.db.session() as s:
            s.add(Conversation(id=conv_id, title=title[:200] or "New conversation"))
        return {"id": conv_id, "title": title, "created_at": utcnow().isoformat()}

    def ensure_conversation(self, conv_id: Optional[str], title: str = "New conversation") -> str:
        if conv_id:
            with self.db.session() as s:
                row = s.get(Conversation, conv_id)
                if row:
                    return conv_id
        return self.create_conversation(title)["id"]

    def list_conversations(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self.db.session() as s:
            rows = (
                s.query(Conversation)
                .order_by(Conversation.updated_at.desc())
                .limit(max(1, min(limit, 200)))
                .all()
            )
            return [
                {
                    "id": row.id,
                    "title": row.title,
                    "created_at": row.created_at.isoformat(),
                    "updated_at": row.updated_at.isoformat(),
                }
                for row in rows
            ]

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        provider: Optional[str] = None,
        online: Optional[bool] = None,
    ) -> Dict[str, Any]:
        with self.db.session() as s:
            conv = s.get(Conversation, conversation_id)
            if conv is None:
                conv = Conversation(id=conversation_id, title=(content or "New conversation")[:60])
                s.add(conv)
            message = Message(
                conversation_id=conversation_id,
                role=role,
                content=content or "",
                provider=provider,
                online=online,
            )
            s.add(message)
            conv.updated_at = utcnow()
            if conv.title in ("", "New conversation") and role == "user" and content:
                conv.title = content[:60]
            s.flush()
            return {
                "id": message.id,
                "conversation_id": conversation_id,
                "role": role,
                "content": content,
                "provider": provider,
                "online": online,
                "created_at": message.created_at.isoformat(),
            }

    def history(self, conversation_id: str, limit: int = 24) -> List[Dict[str, str]]:
        with self.db.session() as s:
            rows = (
                s.query(Message)
                .filter(Message.conversation_id == conversation_id)
                .order_by(Message.id.desc())
                .limit(max(1, min(limit, 200)))
                .all()
            )
        rows.reverse()
        return [{"role": r.role, "content": r.content} for r in rows if r.content]

    def messages(self, conversation_id: str, limit: int = 200) -> List[Dict[str, Any]]:
        with self.db.session() as s:
            rows = (
                s.query(Message)
                .filter(Message.conversation_id == conversation_id)
                .order_by(Message.id.asc())
                .limit(max(1, min(limit, 500)))
                .all()
            )
            return [
                {
                    "id": r.id,
                    "role": r.role,
                    "content": r.content,
                    "provider": r.provider,
                    "online": r.online,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    def delete_conversation(self, conversation_id: str) -> int:
        with self.db.session() as s:
            deleted = s.query(Message).filter(Message.conversation_id == conversation_id).delete()
            s.query(Conversation).filter(Conversation.id == conversation_id).delete()
            return int(deleted or 0)

    # -------------------------------------------------------------- long term
    def remember(self, key: str, value: str, source: str = "user") -> Dict[str, Any]:
        key = (key or "").strip()[:120]
        if not key:
            raise ValueError("Memory key is required")
        with self.db.session() as s:
            row = s.query(MemoryFact).filter(MemoryFact.key == key).one_or_none()
            if row is None:
                row = MemoryFact(key=key, value=value, source=source)
                s.add(row)
            else:
                row.value = value
                row.source = source
            s.flush()
            return {"key": row.key, "value": row.value, "source": row.source}

    def facts(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self.db.session() as s:
            rows = s.query(MemoryFact).order_by(MemoryFact.id.desc()).limit(max(1, limit)).all()
            return [{"key": r.key, "value": r.value, "source": r.source} for r in rows]

    def forget(self, key: str) -> bool:
        with self.db.session() as s:
            deleted = s.query(MemoryFact).filter(MemoryFact.key == key).delete()
            return bool(deleted)

    def memory_block(self, limit: int = 12) -> str:
        facts = self.facts(limit)
        if not facts:
            return ""
        lines = [f"- {f['key']}: {f['value']}" for f in facts]
        return "Long-term memory about the user:\n" + "\n".join(lines)

    # ---------------------------------------------------------------- reminders
    def add_reminder(self, text: str, due_at: Optional[datetime] = None) -> Dict[str, Any]:
        with self.db.session() as s:
            row = Reminder(text=text.strip(), due_at=due_at)
            s.add(row)
            s.flush()
            return {"id": row.id, "text": row.text, "due_at": due_at.isoformat() if due_at else None, "done": False}

    def reminders(self, include_done: bool = False) -> List[Dict[str, Any]]:
        with self.db.session() as s:
            q = s.query(Reminder)
            if not include_done:
                q = q.filter(Reminder.done.is_(False))
            rows = q.order_by(Reminder.id.desc()).limit(100).all()
            return [
                {
                    "id": r.id,
                    "text": r.text,
                    "due_at": r.due_at.isoformat() if r.due_at else None,
                    "done": bool(r.done),
                }
                for r in rows
            ]

    def complete_reminder(self, reminder_id: int) -> bool:
        with self.db.session() as s:
            row = s.get(Reminder, reminder_id)
            if row is None:
                return False
            row.done = True
            return True

    # -------------------------------------------------------------------- tasks
    def add_task(self, title: str, notes: str = "", priority: int = 2) -> Dict[str, Any]:
        with self.db.session() as s:
            row = TaskItem(title=title.strip()[:300], notes=notes, priority=int(priority))
            s.add(row)
            s.flush()
            return {"id": row.id, "title": row.title, "status": row.status, "priority": row.priority}

    def tasks(self) -> List[Dict[str, Any]]:
        with self.db.session() as s:
            rows = s.query(TaskItem).order_by(TaskItem.status.asc(), TaskItem.id.desc()).limit(200).all()
            return [
                {
                    "id": r.id,
                    "title": r.title,
                    "notes": r.notes,
                    "status": r.status,
                    "priority": r.priority,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    def set_task_status(self, task_id: int, status: str) -> bool:
        if status not in ("todo", "doing", "done"):
            raise ValueError("status must be todo, doing or done")
        with self.db.session() as s:
            row = s.get(TaskItem, task_id)
            if row is None:
                return False
            row.status = status
            return True
