"""Business Mind tickets and refund requests (migration 0056, docs/V2-AGENT-DESIGN.md phases 3, 5).

* ``tickets``: one support case of a tenant, numbered per tenant (1, 2, 3...). Opened by the
  agent (``source='agent'``) or by staff. Text is stored and shown as plain text only.
* ``ticket_notes``: the timeline of a ticket (customer, agent, staff, system).
* ``refund_requests``: a customer's refund request with server-read store facts. Approving or
  rejecting only RECORDS the decision; no money moves (V-D4, open decision R1).
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

TICKET_CATEGORIES = (
    "order_issue",
    "delivery",
    "refund",
    "product",
    "account",
    "complaint",
    "other",
)
TICKET_STATUSES = ("open", "pending", "resolved", "closed")
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")
TICKET_SOURCES = ("agent", "staff")
NOTE_AUTHORS = ("customer", "agent_ai", "staff", "system")
REFUND_REASONS = (
    "damaged",
    "wrong_item",
    "missing_item",
    "late",
    "not_as_described",
    "changed_mind",
    "other",
)
REFUND_STATUSES = ("requested", "approved", "rejected", "cancelled")

SUBJECT_MAX = 200
SUMMARY_MAX = 2000
NOTE_MAX = 2000
CUSTOMER_NOTE_MAX = 1000


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Erasure: the ticket (with notes and refund requests) goes with its person/conversation.
    contact_id: Mapped[UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    conversation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="open", server_default=text("'open'")
    )
    priority: Mapped[str] = mapped_column(
        Text, nullable=False, default="normal", server_default=text("'normal'")
    )
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    order_ref_external: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    assigned_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_tickets_number"),
        CheckConstraint(_in("category", TICKET_CATEGORIES), name="ck_tickets_category"),
        CheckConstraint(_in("status", TICKET_STATUSES), name="ck_tickets_status"),
        CheckConstraint(_in("priority", TICKET_PRIORITIES), name="ck_tickets_priority"),
        CheckConstraint(_in("source", TICKET_SOURCES), name="ck_tickets_source"),
        CheckConstraint(f"char_length(subject) <= {SUBJECT_MAX}", name="ck_tickets_subject_len"),
        CheckConstraint(f"char_length(summary) <= {SUMMARY_MAX}", name="ck_tickets_summary_len"),
        Index("ix_tickets_tenant_status", "tenant_id", "status", "created_at"),
        Index("ix_tickets_tenant_contact", "tenant_id", "contact_id"),
    )


class TicketNote(Base):
    __tablename__ = "ticket_notes"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    author_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(_in("author_type", NOTE_AUTHORS), name="ck_ticket_notes_author"),
        CheckConstraint(f"char_length(text) <= {NOTE_MAX}", name="ck_ticket_notes_text_len"),
        Index("ix_ticket_notes_ticket", "ticket_id", "created_at"),
    )


class RefundRequest(Base):
    __tablename__ = "refund_requests"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    contact_id: Mapped[UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    conversation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL")
    )
    order_external_id: Mapped[str] = mapped_column(Text, nullable=False)
    order_number: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    order_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # [{"title": str, "quantity": int, "unit_price": "180.00"}] — read from the store.
    requested_lines: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    customer_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="requested", server_default=text("'requested'")
    )
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(_in("reason", REFUND_REASONS), name="ck_refund_requests_reason"),
        CheckConstraint(_in("status", REFUND_STATUSES), name="ck_refund_requests_status"),
        CheckConstraint(
            f"char_length(customer_note) <= {CUSTOMER_NOTE_MAX}",
            name="ck_refund_requests_note_len",
        ),
        Index(
            "uq_refund_requests_open_order",
            "tenant_id",
            "order_external_id",
            unique=True,
            postgresql_where=text("status = 'requested'"),
        ),
        Index("ix_refund_requests_tenant_status", "tenant_id", "status", "created_at"),
        Index("ix_refund_requests_ticket", "ticket_id"),
    )
