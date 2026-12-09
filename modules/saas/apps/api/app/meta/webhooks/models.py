"""`meta_webhook_deliveries`: stored Meta webhook deliveries, one row per change (migration 0042).

Why not `channel_events`: its rows require a tenant and a connection, but a raw Meta delivery
is verified and stored before (and independently of) routing; it may address an unknown asset
or several assets at once. Here each change of a delivery is one row with a unique hashed
dedupe key (Many's `webhook_events` + `processed_webhook_events` in one table); the tenant is
set only when the addressed account resolved at receive time. A delivery with no supported
change keeps one `kind = 'delivery'` row so it is still recorded (and deduplicated) once.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

DELIVERY_STATUSES = ("received", "processed", "ignored", "unrouted", "failed")


class MetaWebhookDelivery(Base):
    __tablename__ = "meta_webhook_deliveries"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # sha256 of the raw body: groups the changes of one delivery.
    delivery_digest: Mapped[str] = mapped_column(Text, nullable=False)
    # "sha256:v1:<hex>" of the raw per-change key; never the identifiers themselves.
    event_key: Mapped[str] = mapped_column(Text, nullable=False)
    object: Mapped[str | None] = mapped_column(Text)
    platform: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    external_account_id: Mapped[str | None] = mapped_column(Text)
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    # The account resolved at receive time (informational; routing is re-checked on processing).
    account_id: Mapped[UUID | None] = mapped_column()
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The change itself; cleared by the 30-day retention purge (dedupe columns stay).
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="received")
    # Short reason code only (exception class / enum), never content.
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requeued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "status IN ('received', 'processed', 'ignored', 'unrouted', 'failed')",
            name="ck_meta_webhook_deliveries_status",
        ),
        CheckConstraint(
            "platform IS NULL OR platform IN ('whatsapp', 'facebook', 'instagram')",
            name="ck_meta_webhook_deliveries_platform",
        ),
        CheckConstraint(
            "status <> 'received' OR tenant_id IS NOT NULL",
            name="ck_meta_webhook_deliveries_routed",
        ),
        Index("uq_meta_webhook_deliveries_event_key", "event_key", unique=True),
        Index("ix_meta_webhook_deliveries_status_received", "status", "received_at"),
        Index("ix_meta_webhook_deliveries_tenant_received", "tenant_id", "received_at"),
        Index("ix_meta_webhook_deliveries_digest", "delivery_digest"),
    )


__all__ = ["DELIVERY_STATUSES", "MetaWebhookDelivery"]
