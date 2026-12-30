"""One audit view for platform staff (Phase 5E): SaaS audit events, newest first.

D8 (switch-off): Many's log is no longer read (Many is stopped and archived).

Each row carries its source and holds only the action, a short sentence and a level: no metadata
(either system's metadata can hold personal data). Many's log is global and names no organization,
so a tenant filter shows SaaS events only and says so. Both systems keep writing their own store;
nothing is copied.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditEvent


def _saas_rows(db: Session, tenant_id: UUID | None, limit: int) -> list[dict[str, Any]]:
    query = select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)
    if tenant_id is not None:
        query = query.where(AuditEvent.tenant_id == tenant_id)
    return [
        {
            "source": "saas",
            "at": row.created_at,
            "action": row.action,
            "summary": row.action.replace(".", " ").replace("_", " "),
            "level": "info",
            "tenant_id": str(row.tenant_id) if row.tenant_id else None,
        }
        for row in db.scalars(query)
    ]


def combined(
    db: Session,
    *,
    tenant_id: UUID | None,
    source: str,
    limit: int,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    if source in ("all", "saas"):
        rows += _saas_rows(db, tenant_id, limit)
    if source in ("all", "many"):
        # D8: Many is switched off; its own log is archived with it and no longer read here.
        notes.append("The old outreach service is switched off; its log is no longer shown.")
    rows.sort(key=lambda r: r["at"], reverse=True)
    items = [{**r, "at": r["at"].isoformat()} for r in rows[:limit]]
    # ``many_unavailable`` stays in the answer (always false) so older clients keep working.
    return {"items": items, "many_unavailable": False, "notes": notes}
