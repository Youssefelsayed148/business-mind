"""Native Meta channel engine tables (Phase D, docs/PHASE-D-PLAN.md, ADR-028).

Ported from Many (`backend/app/models`): channel accounts and their encrypted tokens become
tenant-scoped rows next to `channel_connections`; Celery beat becomes `scheduled_tasks`;
the Redis OAuth state becomes `oauth_states`.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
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

META_PLATFORMS = ("whatsapp", "facebook", "instagram")
META_ACCOUNT_STATUSES = ("connected", "needs_reauth", "disconnected")
CREDENTIAL_KINDS = ("access_token", "page_token", "user_token")


class MetaChannelAccount(Base):
    """One connected Meta asset (WhatsApp number, Facebook Page, Instagram account).

    D0 decision 3: a live asset belongs to one organization only, so `(platform, external_id)`
    is unique across tenants while not disconnected.
    """

    __tablename__ = "meta_channel_accounts"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    connection_id: Mapped[UUID] = mapped_column(nullable=False)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    # phone_number_id / page_id / Instagram user id.
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    # WhatsApp business account id, or the business that owns the asset; NULL if not known.
    parent_external_id: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="connected")
    # Channel settings carried from Many (AI toggles, outreach limits, welcome text).
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    connected_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_meta_channel_accounts_connection",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "platform IN ('whatsapp', 'facebook', 'instagram')",
            name="ck_meta_channel_accounts_platform",
        ),
        CheckConstraint(
            "status IN ('connected', 'needs_reauth', 'disconnected')",
            name="ck_meta_channel_accounts_status",
        ),
        Index("uq_meta_channel_accounts_connection", "connection_id", unique=True),
        Index("uq_meta_channel_accounts_tenant_id", "tenant_id", "id", unique=True),
        Index(
            "uq_meta_channel_accounts_live_asset",
            "platform",
            "external_id",
            unique=True,
            postgresql_where=text("status <> 'disconnected'"),
        ),
        Index("ix_meta_channel_accounts_tenant", "tenant_id", "platform"),
    )


class ChannelCredential(Base):
    """An encrypted Meta token for one connection (MultiFernet, META_TOKEN_ENCRYPTION_KEYS)."""

    __tablename__ = "channel_credentials"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    connection_id: Mapped[UUID] = mapped_column(nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_channel_credentials_connection",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "kind IN ('access_token', 'page_token', 'user_token')",
            name="ck_channel_credentials_kind",
        ),
        CheckConstraint("key_version > 0", name="ck_channel_credentials_key_version"),
        Index("uq_channel_credentials_connection_kind", "connection_id", "kind", unique=True),
        Index("ix_channel_credentials_expiry", "expires_at"),
    )


class ScheduledTask(Base):
    """A periodic task claimed once across all worker replicas (ADR-028, replaces Celery beat)."""

    __tablename__ = "scheduled_tasks"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    interval_seconds: Mapped[int | None] = mapped_column(Integer)
    # Minutes after midnight UTC for daily tasks (Many's 03:30 = 210).
    daily_at_minute: Mapped[int | None] = mapped_column(Integer)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    leased_by: Mapped[str | None] = mapped_column(Text)
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # One-line reason; never secrets or payloads.
    last_error: Mapped[str | None] = mapped_column(Text)
    run_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    __table_args__ = (
        CheckConstraint(
            "(interval_seconds IS NULL) <> (daily_at_minute IS NULL)",
            name="ck_scheduled_tasks_one_rule",
        ),
        CheckConstraint(
            "interval_seconds IS NULL OR interval_seconds >= 30",
            name="ck_scheduled_tasks_interval",
        ),
        CheckConstraint(
            "daily_at_minute IS NULL OR (daily_at_minute >= 0 AND daily_at_minute < 1440)",
            name="ck_scheduled_tasks_daily",
        ),
        Index("ix_scheduled_tasks_due", "next_run_at"),
    )


class OAuthState(Base):
    """Single-use, short-lived OAuth `state` (replaces Many's Redis setex). Only a hash is kept."""

    __tablename__ = "oauth_states"

    state_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    # Non-secret context carried through the redirect (for example a connection id).
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "provider IN ('whatsapp', 'facebook', 'instagram')", name="ck_oauth_states_provider"
        ),
        Index("ix_oauth_states_expires", "expires_at"),
    )
