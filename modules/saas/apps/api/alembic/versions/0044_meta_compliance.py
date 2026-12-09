"""Phase D4c: Meta compliance callbacks (deauthorize, data deletion).

Revision ID: 0044_meta_compliance
Revises: 0041_meta_foundations (re-chained at integration)

- meta_grants: the provider-verified Meta identity that granted one connection (digest for lookup,
  the id itself encrypted), tenant-owned through (tenant_id, connection_id).
- meta_compliance_requests: verified Meta callbacks with their opaque confirmation code
  (app-level, no personal data).

Downgrade drops both tables (grant identities and callback receipts are lost).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0044_meta_compliance"
down_revision = "0041_meta_foundations"
branch_labels = None
depends_on = None


def _uuid(name: str, *args: object, **kw: object) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)  # type: ignore[arg-type]


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "meta_grants",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", nullable=False),
        _uuid("connection_id", nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("subject_digest", sa.Text(), nullable=False),
        sa.Column("subject_namespace", sa.Text(), nullable=False),
        sa.Column("subject_ciphertext", sa.Text(), nullable=False),
        sa.Column("provider_context_ciphertext", sa.Text(), nullable=True),
        _ts("verified_at", nullable=False),
        _ts("created_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_meta_grants_connection",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "platform IN ('whatsapp', 'facebook', 'instagram')", name="ck_meta_grants_platform"
        ),
        sa.CheckConstraint(
            "subject_namespace IN ('app_user', 'business_system_user', 'unresolved')",
            name="ck_meta_grants_namespace",
        ),
    )
    op.create_index("uq_meta_grants_connection", "meta_grants", ["connection_id"], unique=True)
    op.create_index(
        "ix_meta_grants_subject", "meta_grants", ["app_id", "subject_namespace", "subject_digest"]
    )

    op.create_table(
        "meta_compliance_requests",
        _uuid("id", primary_key=True),
        sa.Column("request_digest", sa.Text(), nullable=False),
        sa.Column("app_id", sa.Text(), nullable=False),
        sa.Column("subject_digest", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("confirmation_code", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        _ts("created_at", nullable=False),
        _ts("completed_at"),
        sa.CheckConstraint(
            "kind IN ('deauthorize', 'deletion')", name="ck_meta_compliance_requests_kind"
        ),
        sa.CheckConstraint(
            "status IN ('received', 'completed')", name="ck_meta_compliance_requests_status"
        ),
    )
    op.create_index(
        "uq_meta_compliance_requests_digest",
        "meta_compliance_requests",
        ["request_digest"],
        unique=True,
    )
    op.create_index(
        "uq_meta_compliance_requests_code",
        "meta_compliance_requests",
        ["confirmation_code"],
        unique=True,
    )
    op.create_index(
        "ix_meta_compliance_requests_subject",
        "meta_compliance_requests",
        ["app_id", "subject_digest"],
    )


def downgrade() -> None:
    op.drop_table("meta_compliance_requests")
    op.drop_table("meta_grants")
