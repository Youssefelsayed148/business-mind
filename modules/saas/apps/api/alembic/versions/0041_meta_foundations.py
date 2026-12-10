"""Phase D1a: native Meta engine foundations (ADR-028, docs/PHASE-D-PLAN.md).

Revision ID: 0041_meta_foundations
Revises: 0040_onboarding_state

- jobs: bot_id nullable for 'meta_*' job types only (ck_jobs_bot_required); the type whitelist
  also admits 'meta_*' types so each ported channel task needs no further migration.
- channel_connections: mode ('delegated' today, 'native' after the port); Many fields
  (many_base_url, secret_ciphertext) become nullable, required for delegated rows.
- New tables: meta_channel_accounts, channel_credentials, scheduled_tasks, oauth_states.

Downgrade refuses while native rows or bot-less jobs exist (it would have to delete data).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0041_meta_foundations"
down_revision = "0040_onboarding_state"
branch_labels = None
depends_on = None

_OLD_JOB_TYPES = (
    "type IN ('ingest_batch', 'retention_purge', 'follow_up_delivery', "
    "'sentiment_classify', 'reembed_backfill', 'channel_inbound', "
    "'channel_send', 'channel_health_poll')"
)


def _uuid(name: str, *args: object, **kw: object) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)  # type: ignore[arg-type]


def _ts(name: str, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    # --- jobs ---
    op.drop_constraint("ck_jobs_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_type", "jobs", f"{_OLD_JOB_TYPES} OR left(type, 5) = 'meta_'"
    )
    op.alter_column("jobs", "bot_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.create_check_constraint(
        "ck_jobs_bot_required", "jobs", "bot_id IS NOT NULL OR left(type, 5) = 'meta_'"
    )

    # --- channel_connections ---
    op.add_column(
        "channel_connections",
        sa.Column("mode", sa.Text(), nullable=False, server_default=sa.text("'delegated'")),
    )
    op.create_check_constraint(
        "ck_channel_connections_mode", "channel_connections", "mode IN ('delegated', 'native')"
    )
    op.alter_column("channel_connections", "many_base_url", existing_type=sa.Text(), nullable=True)
    op.alter_column(
        "channel_connections", "secret_ciphertext", existing_type=sa.Text(), nullable=True
    )
    op.create_check_constraint(
        "ck_channel_connections_delegated_fields",
        "channel_connections",
        "mode = 'native' OR (many_base_url IS NOT NULL AND secret_ciphertext IS NOT NULL)",
    )

    # --- meta_channel_accounts ---
    op.create_table(
        "meta_channel_accounts",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", nullable=False),
        _uuid("connection_id", nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("parent_external_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "settings", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        _uuid("connected_by", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_meta_channel_accounts_connection",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "platform IN ('whatsapp', 'facebook', 'instagram')",
            name="ck_meta_channel_accounts_platform",
        ),
        sa.CheckConstraint(
            "status IN ('connected', 'needs_reauth', 'disconnected')",
            name="ck_meta_channel_accounts_status",
        ),
    )
    op.create_index(
        "uq_meta_channel_accounts_connection",
        "meta_channel_accounts",
        ["connection_id"],
        unique=True,
    )
    op.create_index(
        "uq_meta_channel_accounts_tenant_id",
        "meta_channel_accounts",
        ["tenant_id", "id"],
        unique=True,
    )
    op.create_index(
        "uq_meta_channel_accounts_live_asset",
        "meta_channel_accounts",
        ["platform", "external_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'disconnected'"),
    )
    op.create_index(
        "ix_meta_channel_accounts_tenant", "meta_channel_accounts", ["tenant_id", "platform"]
    )

    # --- channel_credentials ---
    op.create_table(
        "channel_credentials",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", nullable=False),
        _uuid("connection_id", nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ciphertext", sa.Text(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        _ts("expires_at"),
        sa.Column(
            "scopes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "connection_id"],
            ["channel_connections.tenant_id", "channel_connections.id"],
            name="fk_channel_credentials_connection",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "kind IN ('access_token', 'page_token', 'user_token')",
            name="ck_channel_credentials_kind",
        ),
        sa.CheckConstraint("key_version > 0", name="ck_channel_credentials_key_version"),
    )
    op.create_index(
        "uq_channel_credentials_connection_kind",
        "channel_credentials",
        ["connection_id", "kind"],
        unique=True,
    )
    op.create_index("ix_channel_credentials_expiry", "channel_credentials", ["expires_at"])

    # --- scheduled_tasks ---
    op.create_table(
        "scheduled_tasks",
        sa.Column("name", sa.Text(), primary_key=True),
        sa.Column("interval_seconds", sa.Integer(), nullable=True),
        sa.Column("daily_at_minute", sa.Integer(), nullable=True),
        _ts("next_run_at", nullable=False),
        _ts("lease_expires_at"),
        sa.Column("leased_by", sa.Text(), nullable=True),
        _ts("last_started_at"),
        _ts("last_finished_at"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("run_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.CheckConstraint(
            "(interval_seconds IS NULL) <> (daily_at_minute IS NULL)",
            name="ck_scheduled_tasks_one_rule",
        ),
        sa.CheckConstraint(
            "interval_seconds IS NULL OR interval_seconds >= 30",
            name="ck_scheduled_tasks_interval",
        ),
        sa.CheckConstraint(
            "daily_at_minute IS NULL OR (daily_at_minute >= 0 AND daily_at_minute < 1440)",
            name="ck_scheduled_tasks_daily",
        ),
    )
    op.create_index("ix_scheduled_tasks_due", "scheduled_tasks", ["next_run_at"])

    # --- oauth_states ---
    op.create_table(
        "oauth_states",
        sa.Column("state_hash", sa.Text(), primary_key=True),
        _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        _uuid("user_id", sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column(
            "context", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        _ts("expires_at", nullable=False),
        _ts("used_at"),
        _ts("created_at", nullable=False),
        sa.CheckConstraint(
            "provider IN ('whatsapp', 'facebook', 'instagram')", name="ck_oauth_states_provider"
        ),
    )
    op.create_index("ix_oauth_states_expires", "oauth_states", ["expires_at"])


def downgrade() -> None:
    bind = op.get_bind()
    native = bind.execute(
        sa.text("SELECT count(*) FROM channel_connections WHERE mode = 'native'")
    ).scalar_one()
    botless = bind.execute(sa.text("SELECT count(*) FROM jobs WHERE bot_id IS NULL")).scalar_one()
    if native or botless:
        raise RuntimeError(
            "Refusing to downgrade 0041: native channel connections or Meta jobs exist; "
            "remove them deliberately first."
        )
    op.drop_table("oauth_states")
    op.drop_table("scheduled_tasks")
    op.drop_table("channel_credentials")
    op.drop_table("meta_channel_accounts")
    op.drop_constraint(
        "ck_channel_connections_delegated_fields", "channel_connections", type_="check"
    )
    op.alter_column(
        "channel_connections", "secret_ciphertext", existing_type=sa.Text(), nullable=False
    )
    op.alter_column("channel_connections", "many_base_url", existing_type=sa.Text(), nullable=False)
    op.drop_constraint("ck_channel_connections_mode", "channel_connections", type_="check")
    op.drop_column("channel_connections", "mode")
    op.drop_constraint("ck_jobs_bot_required", "jobs", type_="check")
    op.alter_column("jobs", "bot_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.drop_constraint("ck_jobs_type", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_type", "jobs", _OLD_JOB_TYPES)
