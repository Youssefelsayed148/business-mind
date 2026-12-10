"""WhatsApp campaign tables (Many `whatsapp_campaigns`, `whatsapp_campaign_recipients`, and the
Redis token bucket / defer gates moved to Postgres, ADR-028 point 4).

Templates are not a table here: D2b owns the template catalogue. A campaign keeps a snapshot of
its template (name, language, category, components, Meta status) that the hourly template sync
refreshes from Meta, so a campaign never sends a template Meta no longer approves.

The audience is the account's `whatsapp_consent` rows (D2a); a recipient row points at one.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

CAMPAIGN_STATUSES = ("draft", "scheduled", "running", "paused", "completed", "cancelled", "failed")
RECIPIENT_STATUSES = (
    "pending",
    "sending",
    "sent",
    "delivered",
    "read",
    "failed",
    "skipped_not_eligible",
)
TEMPLATE_STATUSES = ("unknown", "pending", "approved", "rejected", "paused", "disabled", "missing")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _counter() -> Mapped[int]:
    return mapped_column(Integer, nullable=False, default=0, server_default=text("0"))


class WhatsappCampaign(Base):
    __tablename__ = "whatsapp_campaigns"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    account_id: Mapped[UUID] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    template_name: Mapped[str] = mapped_column(Text, nullable=False)
    template_language: Mapped[str] = mapped_column(Text, nullable=False)
    template_category: Mapped[str | None] = mapped_column(Text)
    template_status: Mapped[str] = mapped_column(Text, nullable=False, default="unknown")
    template_components: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    template_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    variable_mapping: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    throttle_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the campaign is paused: operator, circuit_breaker, account_health.
    paused_reason: Mapped[str | None] = mapped_column(Text)
    # Campaign defer gate (Many's Redis `defer:campaign` key with a TTL).
    defer_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    defer_reason: Mapped[str | None] = mapped_column(Text)
    # Dispatch heartbeat for the watchdog (Many's `dispatch:` key).
    last_dispatch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    total_recipients: Mapped[int] = _counter()
    sent_count: Mapped[int] = _counter()
    delivered_count: Mapped[int] = _counter()
    read_count: Mapped[int] = _counter()
    failed_count: Mapped[int] = _counter()
    skipped_count: Mapped[int] = _counter()
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["meta_channel_accounts.tenant_id", "meta_channel_accounts.id"],
            name="fk_whatsapp_campaigns_account",
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("status", CAMPAIGN_STATUSES), name="ck_whatsapp_campaigns_status"),
        CheckConstraint(
            _in("template_status", TEMPLATE_STATUSES), name="ck_whatsapp_campaigns_template"
        ),
        CheckConstraint(
            "throttle_per_minute BETWEEN 1 AND 1000", name="ck_whatsapp_campaigns_throttle"
        ),
        Index("uq_whatsapp_campaigns_tenant_id", "tenant_id", "id", unique=True),
        Index("ix_whatsapp_campaigns_tenant_account", "tenant_id", "account_id"),
        Index("ix_whatsapp_campaigns_status", "status"),
    )


class WhatsappCampaignRecipient(Base):
    __tablename__ = "whatsapp_campaign_recipients"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    campaign_id: Mapped[UUID] = mapped_column(nullable=False)
    consent_id: Mapped[UUID] = mapped_column(
        ForeignKey("whatsapp_consent.id", ondelete="CASCADE"), nullable=False
    )
    # Snapshot of the WA id at audience freeze (the consent row may be erased later).
    wa_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    # Definite Meta rate-limit answers put the row back to pending; bounded by MAX_SEND_ATTEMPTS.
    attempts: Mapped[int] = _counter()
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    # Set when the row is claimed for a send (the stale-send reaper reads it).
    reserved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "campaign_id"],
            ["whatsapp_campaigns.tenant_id", "whatsapp_campaigns.id"],
            name="fk_whatsapp_campaign_recipients_campaign",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            _in("status", RECIPIENT_STATUSES), name="ck_whatsapp_campaign_recipients_status"
        ),
        Index("uq_whatsapp_campaign_recipients_consent", "campaign_id", "consent_id", unique=True),
        Index("ix_whatsapp_campaign_recipients_status", "campaign_id", "status"),
        Index("ix_whatsapp_campaign_recipients_provider", "provider_message_id"),
        Index("ix_whatsapp_campaign_recipients_sending", "status", "reserved_at"),
    )


class WhatsappOutreachBucket(Base):
    """Per-account token bucket and account defer gate (Many's Redis bucket + defer keys).

    Updated only under a row lock, so concurrent dispatch jobs never overspend tokens.
    """

    __tablename__ = "whatsapp_outreach_buckets"

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("meta_channel_accounts.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    tokens: Mapped[float] = mapped_column(Float, nullable=False)
    refilled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    defer_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    defer_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_whatsapp_outreach_buckets_tenant", "tenant_id"),)
