"""v2 agent tickets, ticket notes and refund requests (docs/V2-AGENT-DESIGN.md, phases 3 and 5).

Revision ID: 0056_agent_tickets
Revises: 0055_agent_store

Additive only: three new tables, no change to existing ones. Refund requests record a request
and a staff decision; nothing here moves money (V-D4).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0056_agent_tickets"
down_revision = "0055_agent_store"
branch_labels = None
depends_on = None

_TIME = sa.DateTime(timezone=True)
_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB()


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "tenant_id", _UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )


def _set_null(name: str, table: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, _UUID, sa.ForeignKey(f"{table}.id", ondelete="SET NULL"))


def upgrade() -> None:
    op.create_table(
        "tickets",
        sa.Column("id", _UUID, primary_key=True),
        _tenant(),
        sa.Column("number", sa.Integer(), nullable=False),
        # Erasure: a ticket goes with the person or conversation it is about (notes and
        # refund requests cascade from the ticket).
        sa.Column("contact_id", _UUID, sa.ForeignKey("contacts.id", ondelete="CASCADE")),
        sa.Column("conversation_id", _UUID, sa.ForeignKey("conversations.id", ondelete="CASCADE")),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'open'")),
        sa.Column("priority", sa.Text(), nullable=False, server_default=sa.text("'normal'")),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("order_ref_external", sa.Text()),
        sa.Column("source", sa.Text(), nullable=False),
        _set_null("assigned_user_id", "users"),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("updated_at", _TIME, nullable=False),
        sa.Column("resolved_at", _TIME),
        sa.UniqueConstraint("tenant_id", "number", name="uq_tickets_number"),
        sa.CheckConstraint(
            "category IN ('order_issue', 'delivery', 'refund', 'product', 'account', "
            "'complaint', 'other')",
            name="ck_tickets_category",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'pending', 'resolved', 'closed')", name="ck_tickets_status"
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')", name="ck_tickets_priority"
        ),
        sa.CheckConstraint("source IN ('agent', 'staff')", name="ck_tickets_source"),
        sa.CheckConstraint("char_length(subject) <= 200", name="ck_tickets_subject_len"),
        sa.CheckConstraint("char_length(summary) <= 2000", name="ck_tickets_summary_len"),
    )
    op.create_index("ix_tickets_tenant_status", "tickets", ["tenant_id", "status", "created_at"])
    op.create_index("ix_tickets_tenant_contact", "tickets", ["tenant_id", "contact_id"])

    op.create_table(
        "ticket_notes",
        sa.Column("id", _UUID, primary_key=True),
        _tenant(),
        sa.Column(
            "ticket_id", _UUID, sa.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("author_type", sa.Text(), nullable=False),
        _set_null("author_user_id", "users"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", _TIME, nullable=False),
        sa.CheckConstraint(
            "author_type IN ('customer', 'agent_ai', 'staff', 'system')",
            name="ck_ticket_notes_author",
        ),
        sa.CheckConstraint("char_length(text) <= 2000", name="ck_ticket_notes_text_len"),
    )
    op.create_index("ix_ticket_notes_ticket", "ticket_notes", ["ticket_id", "created_at"])

    op.create_table(
        "refund_requests",
        sa.Column("id", _UUID, primary_key=True),
        _tenant(),
        sa.Column(
            "ticket_id", _UUID, sa.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
        ),
        _set_null("contact_id", "contacts"),
        _set_null("conversation_id", "conversations"),
        sa.Column("order_external_id", sa.Text(), nullable=False),
        sa.Column("order_number", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("order_total", sa.Numeric(12, 2), nullable=False),
        sa.Column("requested_lines", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("customer_note", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'requested'")),
        _set_null("decided_by", "users"),
        sa.Column("decided_at", _TIME),
        sa.Column("decision_note", sa.Text()),
        sa.Column("created_at", _TIME, nullable=False),
        sa.CheckConstraint(
            "reason IN ('damaged', 'wrong_item', 'missing_item', 'late', 'not_as_described', "
            "'changed_mind', 'other')",
            name="ck_refund_requests_reason",
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'approved', 'rejected', 'cancelled')",
            name="ck_refund_requests_status",
        ),
        sa.CheckConstraint(
            "char_length(customer_note) <= 1000", name="ck_refund_requests_note_len"
        ),
    )
    op.create_index(
        "uq_refund_requests_open_order",
        "refund_requests",
        ["tenant_id", "order_external_id"],
        unique=True,
        postgresql_where=sa.text("status = 'requested'"),
    )
    op.create_index(
        "ix_refund_requests_tenant_status",
        "refund_requests",
        ["tenant_id", "status", "created_at"],
    )
    op.create_index("ix_refund_requests_ticket", "refund_requests", ["ticket_id"])


def downgrade() -> None:
    op.drop_index("ix_refund_requests_ticket", table_name="refund_requests")
    op.drop_index("ix_refund_requests_tenant_status", table_name="refund_requests")
    op.drop_index("uq_refund_requests_open_order", table_name="refund_requests")
    op.drop_table("refund_requests")
    op.drop_index("ix_ticket_notes_ticket", table_name="ticket_notes")
    op.drop_table("ticket_notes")
    op.drop_index("ix_tickets_tenant_contact", table_name="tickets")
    op.drop_index("ix_tickets_tenant_status", table_name="tickets")
    op.drop_table("tickets")
