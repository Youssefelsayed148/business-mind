"""v2 agent tables (migration 0054, docs/V2-AGENT-DESIGN.md).

* ``agent_settings``: one row per tenant; no row = agent off for that tenant.
* ``agent_turns``: what the agent did on one visitor message (steps, reply, outcome). Shadow
  turns are staff-only: their reply is never sent.
* ``agent_refs``: short refs (O1, P1, T1) handed to the model, mapped to real ids on the server
  for ONE conversation. The model never sees or sends a raw id.
* ``agent_actions``: the ledger of every write the agent proposes or performs.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

AUTONOMY_LEVELS = ("shadow", "supervised", "autonomous")
ACTION_STATUSES = ("proposed", "confirmed", "running", "done", "failed", "expired", "unknown")


class AgentSettings(Base):
    __tablename__ = "agent_settings"

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    autonomy: Mapped[str] = mapped_column(
        Text, nullable=False, default="shadow", server_default=text("'shadow'")
    )
    # Tool names switched ON for this tenant (read tools are listed too: nothing is implicit).
    tools: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Business rules: max_order_value, max_items, cancel_window_hours, currency...
    limits: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "autonomy IN ('shadow', 'supervised', 'autonomous')", name="ck_agent_settings_autonomy"
        ),
    )


class AgentTurn(Base):
    __tablename__ = "agent_turns"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    visitor_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    # [{"tool": str, "args": {...}, "outcome": str, "summary": str}] — no customer text.
    steps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    reply: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    handover_reason: Mapped[str | None] = mapped_column(Text)
    model_calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "mode IN ('shadow', 'supervised', 'autonomous')", name="ck_agent_turns_mode"
        ),
        Index("ix_agent_turns_conversation", "tenant_id", "conversation_id", "created_at"),
    )


class AgentRef(Base):
    __tablename__ = "agent_refs"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        UniqueConstraint("conversation_id", "ref", name="uq_agent_refs_ref"),
        UniqueConstraint("conversation_id", "kind", "external_id", name="uq_agent_refs_object"),
        CheckConstraint(
            "kind IN ('order', 'product', 'ticket', 'refund')", name="ck_agent_refs_kind"
        ),
    )


class AgentAction(Base):
    __tablename__ = "agent_actions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    contact_id: Mapped[UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    tool: Mapped[str] = mapped_column(Text, nullable=False)
    object_kind: Mapped[str | None] = mapped_column(Text)
    object_id: Mapped[str | None] = mapped_column(Text)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Server-written text shown on the Confirm card (never model text).
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    result_code: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    confirmed_via: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_agent_actions_idempotency"),
        CheckConstraint(
            "status IN ('proposed', 'confirmed', 'running', 'done', 'failed', 'expired', "
            "'unknown')",
            name="ck_agent_actions_status",
        ),
        Index("ix_agent_actions_tenant", "tenant_id", "created_at"),
        Index("ix_agent_actions_conversation", "conversation_id", "status"),
    )


STORE_KINDS = ("shopify", "custom")
STORE_STATUSES = ("active", "error", "disabled")


class AgentStoreConnection(Base):
    """At most one store per tenant (migration 0055). ``credential_encrypted`` is a Fernet
    token made with AGENT_STORE_ENCRYPTION_KEYS; it is never logged, returned or audited."""

    __tablename__ = "agent_store_connections"

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # Shopify: shop domain (name.myshopify.com). Custom: https base URL.
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    credential_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    api_version: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    last_error_code: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("kind IN ('shopify', 'custom')", name="ck_agent_store_kind"),
        CheckConstraint("status IN ('active', 'error', 'disabled')", name="ck_agent_store_status"),
    )
