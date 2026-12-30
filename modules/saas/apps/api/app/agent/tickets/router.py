"""Staff API for tickets and refund requests, mounted at ``/api/v1/agent/{tenant_id}``.

Access goes through ``app.agent.router.gate``: flag off, unknown tenant, no membership,
location-scoped people or a missing permission all read as 404.

* Read tickets and refund requests: ``inbox.read``.
* Create, update, add notes: ``inbox.reply``.
* Decide a refund request: ``org.settings`` for now (OWNER DECISION pending: a dedicated
  ``refunds.decide`` permission). A decision only records approve/reject; no money moves.

Every write needs CSRF and writes an audit event whose metadata never holds customer text.
Text is returned as plain strings; the frontend renders it as text, never HTML.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.agent.router import gate
from app.agent.tickets import service
from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.db.models import (
    Contact,
    Conversation,
    Membership,
    RefundRequest,
    Ticket,
    TicketNote,
    User,
)
from app.db.session import get_session

router = APIRouter(prefix="/api/v1/agent", tags=["agent-tickets"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CurrentUser = Annotated[User, Depends(cookies.get_current_user)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]

Category = Literal["order_issue", "delivery", "refund", "product", "account", "complaint", "other"]
Status = Literal["open", "pending", "resolved", "closed"]
Priority = Literal["low", "normal", "high", "urgent"]
RefundStatus = Literal["requested", "approved", "rejected", "cancelled"]

READ = "inbox.read"
WRITE = "inbox.reply"
# OWNER DECISION: who may decide refund requests. Org admins/owners for now.
DECIDE = "org.settings"


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Resource not found.")


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _ticket_out(t: Ticket) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "number": t.number,
        "contact_id": str(t.contact_id) if t.contact_id else None,
        "conversation_id": str(t.conversation_id) if t.conversation_id else None,
        "category": t.category,
        "status": t.status,
        "priority": t.priority,
        "subject": t.subject,
        "summary": t.summary,
        "order_ref_external": t.order_ref_external,
        "source": t.source,
        "assigned_user_id": str(t.assigned_user_id) if t.assigned_user_id else None,
        "created_at": _iso(t.created_at),
        "updated_at": _iso(t.updated_at),
        "resolved_at": _iso(t.resolved_at),
    }


def _note_out(n: TicketNote) -> dict[str, Any]:
    return {
        "id": str(n.id),
        "author_type": n.author_type,
        "author_user_id": str(n.author_user_id) if n.author_user_id else None,
        "text": n.text,
        "created_at": _iso(n.created_at),
    }


def _refund_out(r: RefundRequest, ticket_number: int | None = None) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "ticket_id": str(r.ticket_id),
        "ticket_number": ticket_number,
        "contact_id": str(r.contact_id) if r.contact_id else None,
        "conversation_id": str(r.conversation_id) if r.conversation_id else None,
        "order_external_id": r.order_external_id,
        "order_number": r.order_number,
        "currency": r.currency,
        "order_total": str(r.order_total),
        "requested_lines": r.requested_lines,
        "reason": r.reason,
        "customer_note": r.customer_note,
        "status": r.status,
        "decided_by": str(r.decided_by) if r.decided_by else None,
        "decided_at": _iso(r.decided_at),
        "decision_note": r.decision_note,
        "created_at": _iso(r.created_at),
    }


def _ticket_or_404(db: OrmSession, tenant_id: UUID, ticket_id: UUID) -> Ticket:
    ticket = service.get_ticket(db, tenant_id, ticket_id)
    if ticket is None:
        raise _not_found()
    return ticket


# --- tickets ---------------------------------------------------------------------------------


@router.get("/{tenant_id}/tickets")
def list_tickets(
    tenant_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    status: Status | None = None,
    contact_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, READ)
    rows = service.list_tickets(
        db, tenant.id, status=status, contact_id=contact_id, limit=limit + 1, offset=offset
    )
    more = len(rows) > limit
    return {
        "items": [_ticket_out(t) for t in rows[:limit]],
        "next_offset": offset + limit if more else None,
    }


@router.get("/{tenant_id}/tickets/{ticket_id}")
def get_ticket(
    tenant_id: UUID,
    ticket_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, READ)
    ticket = _ticket_or_404(db, tenant.id, ticket_id)
    refund = service.refund_for_ticket(db, ticket)
    return {
        **_ticket_out(ticket),
        "notes": [_note_out(n) for n in service.list_notes(db, ticket)],
        "refund_request": _refund_out(refund, ticket.number) if refund else None,
    }


class TicketCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Category
    subject: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=2000)
    priority: Priority = "normal"
    contact_id: UUID | None = None
    conversation_id: UUID | None = None
    order_ref_external: str | None = Field(default=None, max_length=200)


@router.post("/{tenant_id}/tickets", status_code=201)
def create_ticket(
    tenant_id: UUID,
    body: TicketCreate,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, WRITE)
    if body.contact_id is not None:
        contact = db.get(Contact, body.contact_id)
        if contact is None or contact.tenant_id != tenant.id:
            raise _not_found()
    if body.conversation_id is not None:
        conversation = db.get(Conversation, body.conversation_id)
        if conversation is None or conversation.tenant_id != tenant.id:
            raise _not_found()
    try:
        ticket = service.create_ticket(
            db,
            tenant_id=tenant.id,
            category=body.category,
            subject=body.subject,
            summary=body.summary,
            priority=body.priority,
            source="staff",
            contact_id=body.contact_id,
            conversation_id=body.conversation_id,
            order_ref_external=(body.order_ref_external or "").strip() or None,
        )
    except service.TicketError as exc:
        raise ApiError(422, "VALIDATION_ERROR", "Invalid ticket.") from exc
    record_audit(
        db,
        action="agent.ticket_created",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="ticket",
        target_id=str(ticket.id),
        metadata={
            "number": ticket.number,
            "category": ticket.category,
            "priority": ticket.priority,
            "source": "staff",
        },
    )
    db.commit()
    return _ticket_out(ticket)


class TicketPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Status | None = None
    priority: Priority | None = None
    assigned_user_id: UUID | None = None


@router.patch("/{tenant_id}/tickets/{ticket_id}")
def update_ticket(
    tenant_id: UUID,
    ticket_id: UUID,
    body: TicketPatch,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, WRITE)
    ticket = _ticket_or_404(db, tenant.id, ticket_id)
    sent = body.model_fields_set
    if ("status" in sent and body.status is None) or ("priority" in sent and body.priority is None):
        raise ApiError(422, "VALIDATION_ERROR", "Status and priority cannot be empty.")
    if "assigned_user_id" in sent and body.assigned_user_id is not None:
        member = db.scalar(
            select(Membership.user_id).where(
                Membership.tenant_id == tenant.id,
                Membership.user_id == body.assigned_user_id,
                Membership.status == "active",
            )
        )
        if member is None:
            raise ApiError(422, "VALIDATION_ERROR", "Assignee must be an active member.")
    changes = service.update_ticket(
        db,
        ticket,
        status=body.status if "status" in sent else service.UNSET,
        priority=body.priority if "priority" in sent else service.UNSET,
        assigned_user_id=body.assigned_user_id if "assigned_user_id" in sent else service.UNSET,
    )
    if changes:
        record_audit(
            db,
            action="agent.ticket_updated",
            tenant_id=tenant.id,
            actor_user_id=user.id,
            target_type="ticket",
            target_id=str(ticket.id),
            metadata={"number": ticket.number, "changes": changes},
        )
    db.commit()
    return _ticket_out(ticket)


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


@router.post("/{tenant_id}/tickets/{ticket_id}/notes", status_code=201)
def add_note(
    tenant_id: UUID,
    ticket_id: UUID,
    body: NoteCreate,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, WRITE)
    ticket = _ticket_or_404(db, tenant.id, ticket_id)
    try:
        note = service.add_note(
            db, ticket, author_type="staff", text_value=body.text, author_user_id=user.id
        )
    except service.TicketError as exc:
        raise ApiError(422, "VALIDATION_ERROR", "Empty note.") from exc
    record_audit(
        db,
        action="agent.ticket_note_added",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="ticket",
        target_id=str(ticket.id),
        metadata={"number": ticket.number, "note_id": str(note.id)},
    )
    db.commit()
    return _note_out(note)


# --- refund requests -------------------------------------------------------------------------


@router.get("/{tenant_id}/refund-requests")
def list_refund_requests(
    tenant_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    status: RefundStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, READ)
    query = (
        select(RefundRequest, Ticket.number)
        .join(
            Ticket,
            (Ticket.id == RefundRequest.ticket_id) & (Ticket.tenant_id == RefundRequest.tenant_id),
        )
        .where(RefundRequest.tenant_id == tenant.id)
    )
    if status is not None:
        query = query.where(RefundRequest.status == status)
    rows = db.execute(
        query.order_by(RefundRequest.created_at.desc(), RefundRequest.id)
        .limit(limit + 1)
        .offset(offset)
    ).all()
    more = len(rows) > limit
    return {
        "items": [_refund_out(r, number) for r, number in rows[:limit]],
        "next_offset": offset + limit if more else None,
    }


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=1000)


@router.post("/{tenant_id}/refund-requests/{request_id}/decision")
def decide_refund_request(
    tenant_id: UUID,
    request_id: UUID,
    body: DecisionBody,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, DECIDE)
    request = db.scalar(
        select(RefundRequest)
        .where(RefundRequest.tenant_id == tenant.id, RefundRequest.id == request_id)
        .with_for_update()
    )
    if request is None:
        raise _not_found()
    try:
        service.decide_refund_request(
            db, request, decision=body.decision, user_id=user.id, note=body.note
        )
    except service.RefundAlreadyDecided as exc:
        raise ApiError(409, "CONFLICT", "This refund request was already decided.") from exc
    record_audit(
        db,
        action="agent.refund_request_decided",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="refund_request",
        target_id=str(request.id),
        metadata={
            "decision": body.decision,
            "status": request.status,
            "ticket_id": str(request.ticket_id),
            "money_moved": False,
        },
    )
    db.commit()
    ticket = service.get_ticket(db, tenant.id, request.ticket_id)
    return _refund_out(request, ticket.number if ticket else None)
