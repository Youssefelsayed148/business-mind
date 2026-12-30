"""request_refund: open a refund REQUEST for a person to review (design V-D4, phase 5).

The agent never refunds. This tool:

1. resolves the order ref issued in this conversation;
2. re-reads the order from the store with the verified customer id (``get_order`` returns None
   for someone else's order) and re-checks ``order.customer_id``;
3. refuses unless the order is ``paid`` or ``partially_refunded``;
4. checks the requested items against the order lines read from the store;
5. creates the refund request and a refund ticket (one open request per order), and
6. hands the conversation to a person (``handover="refund_requested"``).

No store write is ever called. Shadow mode stops before step 5 with ``shadow_skipped``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.agent import policy, refs
from app.agent.connectors.base import Order
from app.agent.context import L1, AgentContext
from app.agent.tickets import service
from app.agent.tools.base import Arg, Tool, ToolResult
from app.agent.tools.tickets import view
from app.db.models.tickets import REFUND_REASONS

REFUNDABLE = ("paid", "partially_refunded")
NOTE_LIMIT = 500
REVIEW_MESSAGE = (
    "A person from the team will review this refund request and reply. Do not promise a "
    "refund, an amount or a date."
)
ALREADY_MESSAGE = (
    "A refund request for this order is already waiting for review by a person. Do not "
    "promise a refund, an amount or a date."
)


def _lines(order: Order, items: list[dict[str, Any]] | None) -> list[service.RefundLine] | None:
    """The requested lines with store prices, or None when an item is not in the order."""
    if not items:
        return [service.RefundLine(ln.title, ln.quantity, ln.unit_price) for ln in order.lines]
    wanted: dict[str, int] = {}
    for item in items:
        key = item["title"].casefold()
        wanted[key] = wanted.get(key, 0) + int(item["quantity"])
    out: list[service.RefundLine] = []
    for key, quantity in wanted.items():
        line = next((ln for ln in order.lines if ln.title.casefold() == key), None)
        if line is None or quantity > line.quantity:
            return None
        out.append(service.RefundLine(line.title, quantity, line.unit_price))
    return out


def _run(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if ctx.connector is None:
        return ToolResult("refused", {"error": "store_not_connected"}, "no store")
    customer_id = ctx.verification.customer_id
    if ctx.verification.level < L1 or not customer_id:
        return ToolResult("needs_verification", {"error": "needs_verification"}, "not verified")
    order_id = refs.resolve(ctx.db, ctx.tenant_id, ctx.conversation.id, "order", args["order"])
    if order_id is None:
        return ToolResult("not_found", {"error": "order_not_found"}, "order ref not found")
    order = ctx.connector.get_order(customer_id, order_id)
    if order is None or order.customer_id != customer_id:
        return ToolResult("refused", {"error": "order_not_found"}, "order not owned")
    if order.financial_status not in REFUNDABLE:
        return ToolResult(
            "refused",
            {"error": "order_not_paid", "payment_status": order.financial_status},
            f"refund refused payment_status={order.financial_status}",
        )
    lines = _lines(order, args.get("items"))
    if lines is None:
        return ToolResult("refused", {"error": "item_not_in_order"}, "item not in order")
    existing = service.open_refund_for_order(ctx.db, ctx.tenant_id, order.id)
    if existing is not None:
        ticket = service.get_ticket(ctx.db, ctx.tenant_id, existing.ticket_id)
        data: dict[str, Any] = {"status": "requested", "message": ALREADY_MESSAGE}
        if ticket is not None:
            data = {**view(ctx, ticket), **data}
        return ToolResult("already_requested", data, "refund already requested")
    if not policy.writes_execute(ctx):
        return ToolResult(
            "shadow_skipped",
            {"would": "request_refund", "reason": args["reason"], "items": len(lines)},
            f"shadow: would request a refund reason={args['reason']}",
        )
    outcome = service.create_refund_request(
        ctx.db,
        tenant_id=ctx.tenant_id,
        order_external_id=order.id,
        order_number=order.number,
        currency=order.currency,
        order_total=Decimal(order.total),
        lines=lines,
        reason=args["reason"],
        customer_note=args.get("note", ""),
        contact_id=ctx.contact_id,
        conversation_id=ctx.conversation.id,
    )
    ticket_view = view(ctx, outcome.ticket)
    if not outcome.created:
        return ToolResult(
            "already_requested",
            {**ticket_view, "status": "requested", "message": ALREADY_MESSAGE},
            "refund already requested",
        )
    return ToolResult(
        "ok",
        {**ticket_view, "refund_status": "requested", "message": REVIEW_MESSAGE},
        f"refund requested ticket #{outcome.ticket.number} reason={args['reason']}",
        handover="refund_requested",
    )


REQUEST_REFUND = Tool(
    name="request_refund",
    tier="write",
    description=(
        'request_refund {"order": "O1", "reason": "damaged|wrong_item|missing_item|late|'
        'not_as_described|changed_mind|other", "items"?: [{"title": str, "quantity": int}], '
        '"note"?: str} — send a refund request to the team (a person decides)'
    ),
    args={
        "order": Arg("ref", ref_kind="order"),
        "reason": Arg("enum", choices=REFUND_REASONS),
        "items": Arg("items", required=False, max=10),
        "note": Arg("str", required=False, max_len=NOTE_LIMIT),
    },
    run=_run,
    verify=L1,
    needs_store=True,
    max_per_turn=1,
)

TOOLS: list[Tool] = [REQUEST_REFUND]
