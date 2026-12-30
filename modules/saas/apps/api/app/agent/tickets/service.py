"""Tickets and refund requests: the one place that writes them (agent tools and staff API).

Rules kept here so every caller gets them:

* Every query is scoped by ``tenant_id``.
* Ticket numbers are per tenant (1, 2, 3...). They are allocated with ``max + 1`` while holding
  a per-tenant transaction advisory lock, so two concurrent creations never collide; the
  unique constraint ``(tenant_id, number)`` backs it up.
* All text from customers, the model or staff is stored as plain text through ``clean_text``
  (control characters removed, tag-like text defused, length capped).
* One open (``requested``) refund request per order and tenant; a second one returns the
  first with ``created=False``. A decision only records approve/reject: NO money moves (V-D4).

Functions flush, never commit: the caller owns the transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from app.agent.sanitize import clean_text
from app.db.models import RefundRequest, Ticket, TicketNote
from app.db.models.tickets import (
    CUSTOMER_NOTE_MAX,
    NOTE_AUTHORS,
    NOTE_MAX,
    REFUND_REASONS,
    SUBJECT_MAX,
    SUMMARY_MAX,
    TICKET_CATEGORIES,
    TICKET_PRIORITIES,
    TICKET_SOURCES,
    TICKET_STATUSES,
)

DECISION_NOTE_MAX = 1000
_DONE_STATUSES = ("resolved", "closed")


class TicketError(ValueError):
    """A caller passed a value outside the allowed set (programming or validation error)."""


class _Unset:
    pass


UNSET: Any = _Unset()


def _now() -> datetime:
    return datetime.now(UTC)


def _text(value: str | None, limit: int) -> str:
    return clean_text(value or "", limit)


def _check(value: str, allowed: tuple[str, ...], name: str) -> str:
    if value not in allowed:
        raise TicketError(f"bad {name}")
    return value


def _next_number(db: OrmSession, tenant_id: UUID) -> int:
    # Held until the transaction ends: a second creator for the same tenant waits here.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"tickets:{tenant_id}"},
    )
    current = db.scalar(select(func.max(Ticket.number)).where(Ticket.tenant_id == tenant_id))
    return int(current or 0) + 1


def create_ticket(
    db: OrmSession,
    *,
    tenant_id: UUID,
    category: str,
    subject: str,
    summary: str,
    source: str,
    contact_id: UUID | None = None,
    conversation_id: UUID | None = None,
    priority: str = "normal",
    order_ref_external: str | None = None,
    assigned_user_id: UUID | None = None,
) -> Ticket:
    _check(category, TICKET_CATEGORIES, "category")
    _check(priority, TICKET_PRIORITIES, "priority")
    _check(source, TICKET_SOURCES, "source")
    clean_subject = _text(subject, SUBJECT_MAX)
    if not clean_subject:
        raise TicketError("empty subject")
    now = _now()
    ticket = Ticket(
        tenant_id=tenant_id,
        number=_next_number(db, tenant_id),
        contact_id=contact_id,
        conversation_id=conversation_id,
        category=category,
        status="open",
        priority=priority,
        subject=clean_subject,
        summary=_text(summary, SUMMARY_MAX),
        order_ref_external=(order_ref_external or None),
        source=source,
        assigned_user_id=assigned_user_id,
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.flush()
    return ticket


def add_note(
    db: OrmSession,
    ticket: Ticket,
    *,
    author_type: str,
    text_value: str,
    author_user_id: UUID | None = None,
    limit: int = NOTE_MAX,
) -> TicketNote:
    _check(author_type, NOTE_AUTHORS, "author_type")
    body = _text(text_value, min(limit, NOTE_MAX))
    if not body:
        raise TicketError("empty note")
    note = TicketNote(
        tenant_id=ticket.tenant_id,
        ticket_id=ticket.id,
        author_type=author_type,
        author_user_id=author_user_id,
        text=body,
        created_at=_now(),
    )
    ticket.updated_at = note.created_at
    db.add(note)
    db.flush()
    return note


def get_ticket(db: OrmSession, tenant_id: UUID, ticket_id: UUID) -> Ticket | None:
    return db.scalar(select(Ticket).where(Ticket.tenant_id == tenant_id, Ticket.id == ticket_id))


def get_ticket_by_number(db: OrmSession, tenant_id: UUID, number: int) -> Ticket | None:
    return db.scalar(select(Ticket).where(Ticket.tenant_id == tenant_id, Ticket.number == number))


def list_tickets(
    db: OrmSession,
    tenant_id: UUID,
    *,
    status: str | None = None,
    contact_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Ticket]:
    query = select(Ticket).where(Ticket.tenant_id == tenant_id)
    if status is not None:
        query = query.where(Ticket.status == _check(status, TICKET_STATUSES, "status"))
    if contact_id is not None:
        query = query.where(Ticket.contact_id == contact_id)
    query = query.order_by(Ticket.created_at.desc(), Ticket.number.desc())
    return list(db.scalars(query.limit(max(1, min(limit, 100))).offset(max(0, offset))).all())


def list_notes(db: OrmSession, ticket: Ticket, *, limit: int = 200) -> list[TicketNote]:
    return list(
        db.scalars(
            select(TicketNote)
            .where(TicketNote.tenant_id == ticket.tenant_id, TicketNote.ticket_id == ticket.id)
            .order_by(TicketNote.created_at, TicketNote.id)
            .limit(limit)
        ).all()
    )


def count_notes(db: OrmSession, ticket: Ticket, *, author_type: str | None = None) -> int:
    query = (
        select(func.count())
        .select_from(TicketNote)
        .where(TicketNote.tenant_id == ticket.tenant_id, TicketNote.ticket_id == ticket.id)
    )
    if author_type is not None:
        query = query.where(TicketNote.author_type == author_type)
    return int(db.scalar(query) or 0)


def update_ticket(
    db: OrmSession,
    ticket: Ticket,
    *,
    status: Any = UNSET,
    priority: Any = UNSET,
    assigned_user_id: Any = UNSET,
) -> dict[str, Any]:
    """Apply the given changes; returns ``{field: [before, after]}`` for the changed ones.

    The caller checks that ``assigned_user_id`` is an active member of the tenant.
    """
    changes: dict[str, Any] = {}
    if status is not UNSET and status != ticket.status:
        _check(status, TICKET_STATUSES, "status")
        changes["status"] = [ticket.status, status]
        ticket.status = status
        ticket.resolved_at = _now() if status in _DONE_STATUSES else None
    if priority is not UNSET and priority != ticket.priority:
        _check(priority, TICKET_PRIORITIES, "priority")
        changes["priority"] = [ticket.priority, priority]
        ticket.priority = priority
    if assigned_user_id is not UNSET and assigned_user_id != ticket.assigned_user_id:
        changes["assigned_user_id"] = [
            str(ticket.assigned_user_id) if ticket.assigned_user_id else None,
            str(assigned_user_id) if assigned_user_id else None,
        ]
        ticket.assigned_user_id = assigned_user_id
    if changes:
        ticket.updated_at = _now()
        db.flush()
    return changes


# --- refund requests -------------------------------------------------------------------------


@dataclass(frozen=True)
class RefundLine:
    title: str
    quantity: int
    unit_price: Decimal


@dataclass(frozen=True)
class RefundOutcome:
    request: RefundRequest
    ticket: Ticket
    created: bool  # False: an open request for this order already existed


def open_refund_for_order(
    db: OrmSession, tenant_id: UUID, order_external_id: str
) -> RefundRequest | None:
    return db.scalar(
        select(RefundRequest).where(
            RefundRequest.tenant_id == tenant_id,
            RefundRequest.order_external_id == order_external_id,
            RefundRequest.status == "requested",
        )
    )


def refund_for_ticket(db: OrmSession, ticket: Ticket) -> RefundRequest | None:
    return db.scalar(
        select(RefundRequest)
        .where(RefundRequest.tenant_id == ticket.tenant_id, RefundRequest.ticket_id == ticket.id)
        .order_by(RefundRequest.created_at.desc())
        .limit(1)
    )


def _existing(db: OrmSession, request: RefundRequest) -> RefundOutcome:
    ticket = get_ticket(db, request.tenant_id, request.ticket_id)
    assert ticket is not None  # FK with CASCADE: a request always has its ticket
    return RefundOutcome(request=request, ticket=ticket, created=False)


def create_refund_request(
    db: OrmSession,
    *,
    tenant_id: UUID,
    order_external_id: str,
    order_number: str,
    currency: str,
    order_total: Decimal,
    lines: list[RefundLine],
    reason: str,
    customer_note: str = "",
    contact_id: UUID | None = None,
    conversation_id: UUID | None = None,
) -> RefundOutcome:
    """Create the refund request and its ticket (category refund), or return the open one.

    Order facts must come from the store (server side), never from the model.
    """
    _check(reason, REFUND_REASONS, "reason")
    existing = open_refund_for_order(db, tenant_id, order_external_id)
    if existing is not None:
        return _existing(db, existing)
    number_text = clean_text(order_number, 40)
    stored_lines = [
        {
            "title": clean_text(line.title, 120),
            "quantity": int(line.quantity),
            "unit_price": str(line.unit_price),
        }
        for line in lines[:20]
    ]
    items_text = ", ".join(f"{ln['quantity']} x {ln['title']}" for ln in stored_lines)
    savepoint = db.begin_nested()
    try:
        ticket = create_ticket(
            db,
            tenant_id=tenant_id,
            category="refund",
            priority="normal",
            source="agent",
            subject=f"Refund request for order #{number_text}",
            summary=(
                f"Refund requested. Reason: {reason}. Order #{number_text}, "
                f"total {order_total} {clean_text(currency, 8)}. Items: {items_text or 'all'}."
            ),
            contact_id=contact_id,
            conversation_id=conversation_id,
            order_ref_external=order_external_id,
        )
        request = RefundRequest(
            tenant_id=tenant_id,
            ticket_id=ticket.id,
            contact_id=contact_id,
            conversation_id=conversation_id,
            order_external_id=order_external_id,
            order_number=number_text,
            currency=clean_text(currency, 8),
            order_total=order_total,
            requested_lines=stored_lines,
            reason=reason,
            customer_note=_text(customer_note, CUSTOMER_NOTE_MAX),
            status="requested",
            created_at=_now(),
        )
        db.add(request)
        db.flush()
        savepoint.commit()
    except IntegrityError:
        # A concurrent request for the same order won the unique partial index.
        savepoint.rollback()
        existing = open_refund_for_order(db, tenant_id, order_external_id)
        if existing is None:
            raise
        return _existing(db, existing)
    return RefundOutcome(request=request, ticket=ticket, created=True)


class RefundAlreadyDecided(Exception):
    pass


def decide_refund_request(
    db: OrmSession,
    request: RefundRequest,
    *,
    decision: str,
    user_id: UUID,
    note: str | None = None,
) -> RefundRequest:
    """Record a staff decision. This never calls a store and never moves money (V-D4/R1):
    an approval tells the business to act in its own store."""
    if decision not in ("approve", "reject"):
        raise TicketError("bad decision")
    if request.status != "requested":
        raise RefundAlreadyDecided(request.status)
    request.status = "approved" if decision == "approve" else "rejected"
    request.decided_by = user_id
    request.decided_at = _now()
    request.decision_note = _text(note, DECISION_NOTE_MAX) or None
    ticket = get_ticket(db, request.tenant_id, request.ticket_id)
    if ticket is not None:
        add_note(
            db,
            ticket,
            author_type="system",
            text_value=(
                f"Refund request {request.status} by staff. No money was moved by Business "
                "Mind; any refund is done in the store."
            ),
        )
    db.flush()
    return request
