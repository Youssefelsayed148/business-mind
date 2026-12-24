"""Automation messages in the inbox, and editable follow-card buttons.

`messages.sender_type` gains 'automation' (what a comment automation sent, and the comment or
button tap it answered) with its label in `messages.automation`. `conversations.automation_only`
marks a conversation in which nobody has written yet, so Insights can leave it out.

Revision ID: 0062_automation_messages
Revises: 0061_message_options
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0062_automation_messages"
down_revision = "0061_message_options"
branch_labels = None
depends_on = None

NAME = "ck_messages_sender_type"
OLD = "sender_type IN ('visitor', 'ai', 'agent', 'system')"
NEW = "sender_type IN ('visitor', 'ai', 'agent', 'system', 'automation')"


def _swap_check(condition: str) -> None:
    # NOT VALID then VALIDATE: the full scan does not block reads and writes of messages.
    op.drop_constraint(NAME, "messages", type_="check")
    op.execute(f"ALTER TABLE messages ADD CONSTRAINT {NAME} CHECK ({condition}) NOT VALID")
    op.execute(f"ALTER TABLE messages VALIDATE CONSTRAINT {NAME}")


def upgrade() -> None:
    op.add_column("messages", sa.Column("automation", postgresql.JSONB(none_as_null=True)))
    op.add_column(
        "conversations",
        sa.Column("automation_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("comment_campaigns", sa.Column("follow_prompt_button_label", sa.Text()))
    op.add_column("comment_campaigns", sa.Column("follow_prompt_profile_label", sa.Text()))
    _swap_check(NEW)


def downgrade() -> None:
    # The old schema cannot hold these rows: the recorded automation messages are removed.
    op.execute("DELETE FROM messages WHERE sender_type = 'automation'")
    _swap_check(OLD)
    op.drop_column("comment_campaigns", "follow_prompt_profile_label")
    op.drop_column("comment_campaigns", "follow_prompt_button_label")
    op.drop_column("conversations", "automation_only")
    op.drop_column("messages", "automation")
