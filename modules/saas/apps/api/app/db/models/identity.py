"""Identity tables (Phase 3, migrations 0032 and 0033).

Locations belong to one tenant. An agency is its own entity and never a
tenant: nothing links an agency to a client except an ``agency_grants`` row
(docs/IDENTITY-DESIGN.md section 4.3).
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

LOCATION_STATUS_VALUES = ("active", "archived")
AGENCY_STATUS_VALUES = ("active", "suspended")
AGENCY_ROLE_VALUES = ("agency_admin", "agency_member")
GRANT_ROLE_CAPS = ("admin", "manager", "agent", "viewer")


class Location(Base):
    __tablename__ = "locations"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("status IN ('active','archived')", name="ck_locations_status"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_locations_name"),
        UniqueConstraint("tenant_id", "id", name="uq_locations_tenant_id_id"),
        UniqueConstraint("tenant_id", "name", name="uq_locations_tenant_name"),
    )


class MembershipLocation(Base):
    __tablename__ = "membership_locations"

    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    user_id: Mapped[UUID] = mapped_column(nullable=False)
    location_id: Mapped[UUID] = mapped_column(nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "user_id", "location_id"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["memberships.tenant_id", "memberships.user_id"],
            name="fk_membership_locations_member",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "location_id"],
            ["locations.tenant_id", "locations.id"],
            name="fk_membership_locations_location",
            ondelete="CASCADE",
        ),
    )


class InvitationLocation(Base):
    """The locations a ``limited`` invitation grants once it is accepted (design 4.2)."""

    __tablename__ = "invitation_locations"

    invitation_id: Mapped[UUID] = mapped_column(nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    location_id: Mapped[UUID] = mapped_column(nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("invitation_id", "location_id"),
        ForeignKeyConstraint(
            ["invitation_id"],
            ["invitations.id"],
            name="fk_invitation_locations_invitation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "location_id"],
            ["locations.tenant_id", "locations.id"],
            name="fk_invitation_locations_location",
            ondelete="CASCADE",
        ),
    )


class Agency(Base):
    __tablename__ = "agencies"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("status IN ('active','suspended')", name="ck_agencies_status"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_agencies_name"),
    )


class AgencyMembership(Base):
    __tablename__ = "agency_memberships"

    agency_id: Mapped[UUID] = mapped_column(
        ForeignKey("agencies.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(
        Text, nullable=False, default="agency_member", server_default=text("'agency_member'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "role IN ('agency_admin','agency_member')", name="ck_agency_memberships_role"
        ),
        Index("ix_agency_memberships_user", "user_id"),
    )


class AgencyGrant(Base):
    __tablename__ = "agency_grants"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    agency_id: Mapped[UUID] = mapped_column(
        ForeignKey("agencies.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    role_cap: Mapped[str] = mapped_column(Text, nullable=False)
    # 'limited' with no agency_grant_locations rows means no access (fail closed).
    location_scope: Mapped[str] = mapped_column(
        Text, nullable=False, default="all", server_default=text("'all'")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    granted_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    revoked_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "role_cap IN ('admin','manager','agent','viewer')", name="ck_agency_grants_role_cap"
        ),
        CheckConstraint("status IN ('active','revoked')", name="ck_agency_grants_status"),
        CheckConstraint(
            "location_scope IN ('all','limited')", name="ck_agency_grants_location_scope"
        ),
        CheckConstraint(
            "(status = 'revoked') = (revoked_at IS NOT NULL)", name="ck_agency_grants_revoked"
        ),
        UniqueConstraint("id", "tenant_id", name="uq_agency_grants_id_tenant"),
        Index(
            "uq_agency_grants_active",
            "agency_id",
            "tenant_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_agency_grants_tenant", "tenant_id"),
    )


class AgencyGrantAssignee(Base):
    __tablename__ = "agency_grant_assignees"

    grant_id: Mapped[UUID] = mapped_column(
        ForeignKey("agency_grants.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("ix_agency_grant_assignees_user", "user_id"),)


class AgencyGrantLocation(Base):
    __tablename__ = "agency_grant_locations"

    grant_id: Mapped[UUID] = mapped_column(nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    location_id: Mapped[UUID] = mapped_column(nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("grant_id", "location_id"),
        ForeignKeyConstraint(
            ["grant_id", "tenant_id"],
            ["agency_grants.id", "agency_grants.tenant_id"],
            name="fk_agency_grant_locations_grant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "location_id"],
            ["locations.tenant_id", "locations.id"],
            name="fk_agency_grant_locations_location",
            ondelete="CASCADE",
        ),
    )


class UserMfa(Base):
    __tablename__ = "user_mfa"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    secret_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    secret_key_version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_step: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class UserRecoveryCode(Base):
    __tablename__ = "user_recovery_codes"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("ix_user_recovery_codes_user", "user_id"),)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("ix_password_reset_tokens_user", "user_id"),)


class EmailVerificationToken(Base):
    """W1.2: a single-use, hashed proof-of-address token (same pattern as password reset)."""

    __tablename__ = "email_verification_tokens"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # The address the token was issued for: confirming checks it still matches the user.
    email: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("ix_email_verification_tokens_user", "user_id"),)


class OnboardingState(Base):
    """W1.4: what a customer chose to skip or dismiss in the setup wizard (one row per tenant).

    Whether a step is DONE is never stored: it is derived from real data (a bot exists,
    knowledge exists, a channel is connected), so it cannot drift.
    """

    __tablename__ = "onboarding_state"

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    skipped_steps: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
