"""The v2 agent's shadow turn runs as a background job.

Revision ID: 0059_agent_shadow_job
Revises: 0058_assistant_usage

``ck_jobs_type`` also allows ``agent_shadow_turn``. Downgrade deletes those jobs.
"""

from alembic import op

revision = "0059_agent_shadow_job"
down_revision = "0058_assistant_usage"
branch_labels = None
depends_on = None

_BEFORE = (
    "'ingest_batch', 'retention_purge', 'follow_up_delivery', 'sentiment_classify', "
    "'reembed_backfill', 'channel_inbound', 'channel_send', 'channel_health_poll'"
)


def _allow(types: str) -> None:
    op.drop_constraint("ck_jobs_type", "jobs", type_="check")
    op.create_check_constraint(
        "ck_jobs_type", "jobs", f"type IN ({types}) OR left(type, 5) = 'meta_'"
    )


def upgrade() -> None:
    _allow(f"{_BEFORE}, 'agent_shadow_turn'")


def downgrade() -> None:
    op.execute("DELETE FROM jobs WHERE type = 'agent_shadow_turn'")
    _allow(_BEFORE)
