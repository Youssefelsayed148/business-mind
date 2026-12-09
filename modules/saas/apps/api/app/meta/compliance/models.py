"""Meta compliance tables (D4c, migration 0044_meta_compliance).

Ported from Many's `meta_authorizations` and `data_deletion_requests`. No raw Meta user id is
stored in clear: `subject_digest` is the lookup key, `subject_ciphertext` keeps the id encrypted
under META_TOKEN_ENCRYPTION_KEYS.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow

SUBJECT_NAMESPACES = ("app_user", "business_system_user", "unresolved")
REQUEST_KINDS = ("deauthorize", "deletion")
REQUEST_STATUSES = ("received", "completed")


class MetaGrant(Base):
    """The provider-verified Meta identity that granted one connection (saved at connect time).

    Tenant-owned: `(tenant_id, connection_id)` references `channel_connections`, so a grant can
    never point at another tenant's connection.
    """

    __tablename__ = "meta_grants"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    connection_id: Mapped[UUID] = mapped_column(nullable=False)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    app_id: Mapped[str] = mapped_column(Text, nullable=False)
    subject_digest: Mapped[str] = mapped_column(Text, nullable=False)
    subject_namespace: Mapped[str] = mapped_column(Text, nullable=False)
    subject_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    provider_context_ciphertext: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_meta_grants_connection",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "platform IN ('whatsapp', 'facebook', 'instagram')", name="ck_meta_grants_platform"
        ),
        CheckConstraint(
            "subject_namespace IN ('app_user', 'business_system_user', 'unresolved')",
            name="ck_meta_grants_namespace",
        ),
        Index("uq_meta_grants_connection", "connection_id", unique=True),
        Index("ix_meta_grants_subject", "app_id", "subject_namespace", "subject_digest"),
    )


class MetaComplianceRequest(Base):
    """A verified Meta deauthorize or data-deletion callback (app-level, not tenant-owned)."""

    __tablename__ = "meta_compliance_requests"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    request_digest: Mapped[str] = mapped_column(Text, nullable=False)
    app_id: Mapped[str] = mapped_column(Text, nullable=False)
    subject_digest: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    confirmation_code: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="received")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "kind IN ('deauthorize', 'deletion')", name="ck_meta_compliance_requests_kind"
        ),
        CheckConstraint(
            "status IN ('received', 'completed')", name="ck_meta_compliance_requests_status"
        ),
        Index("uq_meta_compliance_requests_digest", "request_digest", unique=True),
        Index("uq_meta_compliance_requests_code", "confirmation_code", unique=True),
        Index("ix_meta_compliance_requests_subject", "app_id", "subject_digest"),
    )
