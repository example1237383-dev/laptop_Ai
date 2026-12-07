"""Append-only activity log for every privileged action JARVIS performs."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from ..memory.db import AuditEvent, Database


class AuditLog:
    def __init__(self, database: Database) -> None:
        self.db = database

    def log(
        self,
        event: str,
        actor: str = "jarvis",
        detail: Any = None,
        status: str = "ok",
    ) -> None:
        if detail is None:
            detail_text = ""
        elif isinstance(detail, str):
            detail_text = detail
        else:
            try:
                detail_text = json.dumps(detail, default=str)
            except Exception:
                detail_text = str(detail)
        with self.db.session() as s:
            s.add(
                AuditEvent(
                    event=event[:80],
                    actor=str(actor)[:80],
                    detail=detail_text[:4000],
                    status=status[:20],
                )
            )

    def recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.db.session() as s:
            rows = (
                s.query(AuditEvent)
                .order_by(AuditEvent.id.desc())
                .limit(max(1, min(limit, 500)))
                .all()
            )
            return [
                {
                    "id": row.id,
                    "at": row.created_at.isoformat(),
                    "event": row.event,
                    "actor": row.actor,
                    "detail": row.detail,
                    "status": row.status,
                }
                for row in rows
            ]

    def count(self, event: Optional[str] = None) -> int:
        with self.db.session() as s:
            q = s.query(AuditEvent)
            if event:
                q = q.filter(AuditEvent.event == event)
            return q.count()
