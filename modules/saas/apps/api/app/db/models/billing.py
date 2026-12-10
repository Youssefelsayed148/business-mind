"""Provider-neutral billing structure (Phase B5, docs/POST-D-PLAN.md).

No provider is chosen (owner decision D1) and nothing here charges anyone. `billing_events`
stores webhook deliveries once per (provider, external_event_id); `billing_accounts` will hold a
tenant's link to the provider's customer and subscription once a provider adapter exists.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

BILLING_EVENT_STATUSES = ("received", "processed", "ignored", "failed")


class BillingAccount(Base):
    """One organization's link to a payment provider (unused until D1 is decided)."""

    __tablename__ = "billing_accounts"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    external_customer_id: Mapped[str | None] = mapped_column(Text)
    external_subscription_id: Mapped[str | None] = mapped_column(Text)
    # The provider's subscription status as last reported (free text until a provider exists).
    subscription_status: Mapped[str | None] = mapped_column(Text)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        Index("uq_billing_accounts_tenant", "tenant_id", unique=True),
        Index("uq_billing_accounts_tenant_id", "tenant_id", "id", unique=True),
        Index(
            "uq_billing_accounts_provider_customer",
            "provider",
            "external_customer_id",
            unique=True,
            postgresql_where=text("external_customer_id IS NOT NULL"),
        ),
    )


class BillingEvent(Base):
    """One provider webhook delivery, stored once (idempotent on provider + event id)."""

    __tablename__ = "billing_events"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    external_event_id: Mapped[str] = mapped_column(Text, nullable=False)
    event_type: Mapped[str | None] = mapped_column(Text)
    # Resolved by a provider adapter later; NULL while no mapping exists.
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id", ondelete="SET NULL"))
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="received", server_default=text("'received'")
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_billing_events_provider_event", "provider", "external_event_id", unique=True),
        Index("ix_billing_events_tenant", "tenant_id", "received_at"),
        CheckConstraint(
            "status IN ('received', 'processed', 'ignored', 'failed')",
            name="ck_billing_events_status",
        ),
    )
