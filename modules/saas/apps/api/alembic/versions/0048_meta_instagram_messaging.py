"""Phase D5b: Instagram follow gate state on channel_comments.

Revision ID: 0048_meta_instagram_messaging
Revises: 0049_plans_entitlements (follows 0047 on d1a)

The Instagram follow gate (Many `send_follow_prompt_card` / `check_follow_and_deliver`) sends a
follow-prompt card first and the automation's DM only after the person taps the card's button
and follows the account. Many kept the two steps as two message rows; here one comment row
carries them, so it needs one more status between "queued" and "sent":

- prompt_sent: the follow-prompt card went out as the comment's private reply; the DM waits for
  the tap.

No table or column is added. Downgrade turns waiting rows into "skipped" (error code
"follow_gate_downgraded"; their DM will not be sent by the older code) and restores the
D4a constraint.
"""

from alembic import op

revision = "0048_meta_instagram_messaging"
down_revision = "0049_plans_entitlements"
branch_labels = None
depends_on = None

_D4A = (
    "status IN ('received', 'no_match', 'cooldown', 'queued', 'sending', 'sent', "
    "'failed', 'expired', 'skipped')"
)
_D5B = (
    "status IN ('received', 'no_match', 'cooldown', 'queued', 'sending', 'prompt_sent', "
    "'sent', 'failed', 'expired', 'skipped')"
)


def upgrade() -> None:
    op.drop_constraint("ck_channel_comments_status", "channel_comments", type_="check")
    op.create_check_constraint("ck_channel_comments_status", "channel_comments", _D5B)


def downgrade() -> None:
    op.execute(
        "UPDATE channel_comments SET status = 'skipped', error_code = 'follow_gate_downgraded' "
        "WHERE status = 'prompt_sent'"
    )
    op.drop_constraint("ck_channel_comments_status", "channel_comments", type_="check")
    op.create_check_constraint("ck_channel_comments_status", "channel_comments", _D4A)
