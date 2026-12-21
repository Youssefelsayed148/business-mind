"""Ticket tools: create_ticket, get_ticket, add_ticket_note (design section 5, phase 3).

* The model names tickets by refs (T1) issued in this conversation, or by the ticket number the
  customer quotes. Either way the ticket must belong to THIS customer: the conversation's
  contact, or this conversation when there is no contact. Anything else reads as not found.
* Linking an order needs verification level 1 and an order ref issued in this conversation.
* Shadow mode never writes: a write tool returns ``shadow_skipped`` with what it would do.
* Results carry refs, number, status, category and subject; never internal ids.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from app.agent import policy, refs
from app.agent.context import L1, AgentContext
from app.agent.tickets import service
from app.agent.tools.base import Arg, Tool, ToolResult
from app.db.models import Ticket
from app.db.models.tickets import TICKET_CATEGORIES

MAX_AGENT_TICKETS_PER_CONVERSATION = 3
MAX_AGENT_NOTES_PER_TICKET = 20
SUBJECT_LIMIT = 200
SUMMARY_LIMIT = 1000
NOTE_LIMIT = 1000


def owns(ctx: AgentContext, ticket: Ticket) -> bool:
    if ticket.tenant_id != ctx.tenant_id:
        return False
    if ctx.contact_id is not None:
        return ticket.contact_id == ctx.contact_id
    return ticket.conversation_id == ctx.conversation.id


def view(ctx: AgentContext, ticket: Ticket) -> dict[str, Any]:
    """What the model may see about a ticket (no internal ids)."""
    ref = refs.issue(ctx.db, ctx.tenant_id, ctx.conversation.id, "ticket", str(ticket.id))
    return {
        "ticket": ref,
        "number": ticket.number,
        "status": ticket.status,
        "category": ticket.category,
        "subject": ticket.subject,
    }


def _not_found() -> ToolResult:
    return ToolResult("not_found", {"error": "ticket_not_found"}, "ticket not found")


def _load(ctx: AgentContext, args: dict[str, Any]) -> Ticket | None:
    ticket: Ticket | None = None
    if "ticket" in args:
        raw = refs.resolve(ctx.db, ctx.tenant_id, ctx.conversation.id, "ticket", args["ticket"])
        if raw is None:
            return None
        try:
            ticket = service.get_ticket(ctx.db, ctx.tenant_id, UUID(raw))
        except ValueError:
            return None
    elif "number" in args:
        ticket = service.get_ticket_by_number(ctx.db, ctx.tenant_id, args["number"])
    if ticket is None or not owns(ctx, ticket):
        return None
    return ticket


# --- create_ticket ---------------------------------------------------------------------------


def _create(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    order_id: str | None = None
    if "order" in args:
        if ctx.verification.level < L1:
            return ToolResult(
                "needs_verification",
                {"error": "needs_verification", "detail": "linking an order needs verification"},
                "create_ticket order link needs verification",
            )
        order_id = refs.resolve(ctx.db, ctx.tenant_id, ctx.conversation.id, "order", args["order"])
        if order_id is None:
            return ToolResult("not_found", {"error": "order_not_found"}, "order ref not found")
    opened = ctx.db.scalar(
        select(func.count())
        .select_from(Ticket)
        .where(
            Ticket.tenant_id == ctx.tenant_id,
            Ticket.conversation_id == ctx.conversation.id,
            Ticket.source == "agent",
        )
    )
    if int(opened or 0) >= MAX_AGENT_TICKETS_PER_CONVERSATION:
        return ToolResult("refused", {"error": "ticket_limit"}, "ticket limit reached")
    if not policy.writes_execute(ctx):
        return ToolResult(
            "shadow_skipped",
            {"would": "create_ticket", "category": args["category"], "order": "order" in args},
            f"shadow: would create ticket category={args['category']}",
        )
    ticket = service.create_ticket(
        ctx.db,
        tenant_id=ctx.tenant_id,
        category=args["category"],
        subject=args["subject"],
        summary=args["summary"],
        source="agent",
        contact_id=ctx.contact_id,
        conversation_id=ctx.conversation.id,
        order_ref_external=order_id,
    )
    return ToolResult(
        "ok",
        {**view(ctx, ticket), "created": True},
        f"ticket #{ticket.number} created category={ticket.category}",
    )


CREATE_TICKET = Tool(
    name="create_ticket",
    tier="write_low",
    description=(
        'create_ticket {"category": "order_issue|delivery|refund|product|account|complaint|'
        'other", "subject": str, "summary": str, "order"?: "O1"} — open a support ticket for '
        "the team"
    ),
    args={
        "category": Arg("enum", choices=TICKET_CATEGORIES),
        "subject": Arg("str", max_len=SUBJECT_LIMIT),
        "summary": Arg("str", max_len=SUMMARY_LIMIT),
        "order": Arg("ref", required=False, ref_kind="order"),
    },
    run=_create,
    max_per_turn=1,
)


# --- get_ticket ------------------------------------------------------------------------------


def _get(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if "ticket" not in args and "number" not in args:
        return ToolResult("refused", {"error": "ticket_or_number_needed"}, "no ticket given")
    ticket = _load(ctx, args)
    if ticket is None:
        return _not_found()
    return ToolResult("ok", view(ctx, ticket), f"ticket #{ticket.number} read")


GET_TICKET = Tool(
    name="get_ticket",
    tier="read",
    description=(
        'get_ticket {"ticket": "T1"} or {"number": int} — status of this customer\'s ticket'
    ),
    args={
        "ticket": Arg("ref", required=False, ref_kind="ticket"),
        "number": Arg("int", required=False, min=1, max=100_000_000),
    },
    run=_get,
)


# --- add_ticket_note -------------------------------------------------------------------------


def _add_note(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    ticket = _load(ctx, args)
    if ticket is None:
        return _not_found()
    if ticket.status == "closed":
        return ToolResult(
            "refused", {**view(ctx, ticket), "error": "ticket_closed"}, "ticket closed"
        )
    if service.count_notes(ctx.db, ticket, author_type="agent_ai") >= MAX_AGENT_NOTES_PER_TICKET:
        return ToolResult("refused", {"error": "note_limit"}, "note limit reached")
    if not policy.writes_execute(ctx):
        return ToolResult(
            "shadow_skipped",
            {"would": "add_ticket_note", **view(ctx, ticket)},
            f"shadow: would add a note to ticket #{ticket.number}",
        )
    service.add_note(
        ctx.db, ticket, author_type="agent_ai", text_value=args["text"], limit=NOTE_LIMIT
    )
    return ToolResult(
        "ok", {**view(ctx, ticket), "note_added": True}, f"note added to ticket #{ticket.number}"
    )


ADD_TICKET_NOTE = Tool(
    name="add_ticket_note",
    tier="write_low",
    description='add_ticket_note {"ticket": "T1", "text": str} — add details to a ticket',
    args={
        "ticket": Arg("ref", ref_kind="ticket"),
        "text": Arg("str", max_len=NOTE_LIMIT),
    },
    run=_add_note,
    max_per_turn=1,
)


TOOLS: list[Tool] = [CREATE_TICKET, GET_TICKET, ADD_TICKET_NOTE]
