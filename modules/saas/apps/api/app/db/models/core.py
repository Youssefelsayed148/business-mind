"""Foundation schema tables (P1-02, docs/04, ADR-009/010).

Tenant-owned tables carry ``tenant_id``; composite uniqueness on
``(tenant_id, id)`` lets later child tables reference them without
cross-tenant joins. RLS is not used (ADR-010) — isolation is enforced
by app-layer tenant scoping plus these composite keys.
"""

from datetime import datetime
from typing import Literal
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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utcnow
from app.db.models.types import CITEXT

ClientRole = Literal["admin", "editor", "viewer"]
ROLE_VALUES = ("admin", "editor", "viewer")
BOT_STATUS_VALUES = ("draft", "active", "paused", "archived")
TENANT_STATUS_VALUES = ("active", "archived")
PROVISIONING_MODE_VALUES = ("platform", "self_service")
PROVISIONING_STATUS_VALUES = ("requested", "provisioning", "ready", "failed")


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(CITEXT, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    is_platform_staff: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    # Identity storage (0033). Behavior arrives with the identity flag.
    display_name: Mapped[str | None] = mapped_column(Text)
    locale: Mapped[str | None] = mapped_column(Text)
    mfa_enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    legacy_many_user_id: Mapped[UUID | None] = mapped_column()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Above 1: an agency account, which may create organizations up to this many.
    organization_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    # W1.2: when the owner of the address proved control of it (NULL = not verified).
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("legacy_many_user_id", name="uq_users_legacy_many_user_id"),
        CheckConstraint("failed_login_count >= 0", name="ck_users_failed_login_count"),
        CheckConstraint("organization_limit >= 1", name="ck_users_organization_limit"),
    )

    memberships: Mapped[list["Membership"]] = relationship(back_populates="user")


class Session(Base):
    """Server-side session; ``token_hash`` is the SHA-256 of the opaque cookie value."""

    __tablename__ = "sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip_hash: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)

    user: Mapped[User] = relationship()


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    # The Owner's refusal of AI (MCP) access (0050).
    mcp_access_blocked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    # Areas the Owner refuses to assistants (0052).
    mcp_blocked_areas: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[\"inbox\"]'::jsonb")
    )
    # Message retention override (P4-04, docs/14 §7): NULL = deployment default.
    retention_days: Mapped[int | None] = mapped_column()
    # Internal plan label for platform operations (P7-01); entitlements are
    # enforced separately by P7-02. No billing provider is implied (ADR-008).
    plan_label: Mapped[str] = mapped_column(
        Text, nullable=False, default="starter", server_default=text("'starter'")
    )
    quota_overrides: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    # Authoritative link to the Many workspace (design 4.1); NULL until mapped.
    many_workspace_id: Mapped[UUID | None] = mapped_column()
    # Phase B2 lifecycle (trial, payment_required, active, past_due, suspended). Read only
    # while ENTITLEMENTS_ENFORCED is on; existing organizations are `active`. Server default only,
    # so inserts written against older schemas (migration tests) do not name the column.
    lifecycle_state: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'active'")
    )
    lifecycle_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("status IN ('active', 'archived')", name="ck_tenants_status"),
        UniqueConstraint("many_workspace_id", name="uq_tenants_many_workspace_id"),
        CheckConstraint(
            "lifecycle_state IN ('trial', 'payment_required', 'active', 'past_due', 'suspended')",
            name="ck_tenants_lifecycle_state",
        ),
    )

    memberships: Mapped[list["Membership"]] = relationship(back_populates="tenant")


class Membership(Base):
    __tablename__ = "memberships"

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, primary_key=True
    )
    # ADR-009: admin / editor / viewer.
    role: Mapped[ClientRole] = mapped_column(Text, nullable=False, default="viewer")
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    # New role vocabulary (0032/0034). NULL = derive from the legacy role.
    org_role: Mapped[str | None] = mapped_column(Text)
    location_scope: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'all'"))

    __table_args__ = (
        CheckConstraint("role IN ('admin', 'editor', 'viewer')", name="ck_memberships_role"),
        CheckConstraint(
            "org_role IS NULL OR org_role IN ('owner','admin','manager','agent','viewer')",
            name="ck_memberships_org_role",
        ),
        CheckConstraint(
            "location_scope IN ('all','limited')", name="ck_memberships_location_scope"
        ),
        CheckConstraint("status IN ('active', 'revoked')", name="ck_memberships_status"),
        Index("ix_memberships_tenant_id", "tenant_id"),
        Index("ix_memberships_user_id", "user_id"),
    )

    tenant: Mapped[Tenant] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(back_populates="memberships")


class Bot(Base):
    __tablename__ = "bots"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="draft", server_default=text("'draft'")
    )
    # Validated by a Pydantic settings schema when bot settings endpoints land (docs/04).
    config: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Opaque public widget locator (P4-01, docs/04/05): NOT a secret — the
    # public widget endpoints resolve the bot ONLY through it and never accept
    # a caller-supplied tenant_id (docs/06). Assigned at creation.
    widget_locator: Mapped[str | None] = mapped_column(Text)
    # Set on knowledge publish (P2-03); NULL until the bot has published knowledge.
    published_revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("knowledge_revisions.id", ondelete="SET NULL")
    )
    retrieval_mode: Mapped[str] = mapped_column(Text, default="hybrid", server_default="hybrid")
    active_embedding_model: Mapped[str | None] = mapped_column(Text)
    embedding_ready: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    generation_provider: Mapped[str] = mapped_column(
        Text, default="openrouter", server_default="openrouter"
    )
    generation_model: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[str] = mapped_column(Text, default="standard", server_default="standard")
    rag_limits: Mapped[dict[str, int | None] | None] = mapped_column(JSONB)
    # Staff-only tone and style notes (#15); fenced into the prompt after the
    # fixed rules. NULL = none. Never exposed to tenant members.
    tone_and_rules: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("retrieval_mode IN ('hybrid','fts_only')", name="ck_bots_retrieval_mode"),
        CheckConstraint(
            "generation_provider IN ('openrouter','openai')", name="ck_bots_generation_provider"
        ),
        CheckConstraint("tier IN ('standard','premium')", name="ck_bots_tier"),
        CheckConstraint(
            "tone_and_rules IS NULL OR char_length(tone_and_rules) <= 2000",
            name="ck_bots_tone_and_rules_length",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'paused', 'archived')", name="ck_bots_status"
        ),
        # unique(tenant_id, id): anchor for later composite FKs (docs/03, ADR-010).
        Index("uq_bots_tenant_id_id", "tenant_id", "id", unique=True),
        Index("ix_bots_tenant_id", "tenant_id"),
        Index("uq_bots_widget_locator", "widget_locator", unique=True),
    )


class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    role: Mapped[ClientRole] = mapped_column(Text, nullable=False, default="viewer")
    # Only the SHA-256 hash of the one-time link token is stored (docs/14 s19).
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    org_role: Mapped[str | None] = mapped_column(Text)
    location_scope: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'all'"))
    new_account: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    __table_args__ = (
        CheckConstraint("role IN ('admin', 'editor', 'viewer')", name="ck_invitations_role"),
        CheckConstraint(
            "org_role IS NULL OR org_role IN ('owner','admin','manager','agent','viewer')",
            name="ck_invitations_org_role",
        ),
        CheckConstraint(
            "location_scope IN ('all','limited')", name="ck_invitations_location_scope"
        ),
        Index("ix_invitations_tenant_id", "tenant_id"),
        Index("ix_invitations_email", "email"),
    )


class ProvisioningRequest(Base):
    """Durable onboarding record (P4-06, docs/04: provisioning_requests).

    One row per (mode, idempotency_key); retried submissions RE-READ the same
    row instead of creating a second tenant/bot. The payload holds
    configuration words only; no secrets and no raw file content (uploads go
    through the standard generated storage keys)."""

    __tablename__ = "provisioning_requests"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id", ondelete="SET NULL"))
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="requested")
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    payload_hash: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    result: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "mode IN ('platform', 'self_service')", name="ck_provisioning_requests_mode"
        ),
        CheckConstraint(
            "status IN ('requested', 'provisioning', 'ready', 'failed')",
            name="ck_provisioning_requests_status",
        ),
        UniqueConstraint("mode", "idempotency_key", name="uq_provisioning_scope_key"),
        Index("ix_provisioning_requests_created", "created_at"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id", ondelete="SET NULL"))
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("ix_audit_events_tenant_id", "tenant_id", "created_at"),)


__all__ = [
    "AuditEvent",
    "Bot",
    "Invitation",
    "Membership",
    "ProvisioningRequest",
    "Session",
    "Tenant",
    "User",
]
