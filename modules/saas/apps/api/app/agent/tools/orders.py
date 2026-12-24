"""Order read tools. Level 1 needed; every order is fetched for the linked customer only and
its owner is checked again here (design 7.2)."""

from __future__ import annotations

import re
from typing import Any

from app.agent import refs
from app.agent.connectors.base import Order
from app.agent.context import L1, AgentContext
from app.agent.tools.base import Arg, Tool, ToolResult
from app.agent.tools.products import _allow


def owned_order(ctx: AgentContext, ref: object) -> Order | None:
    """Resolve an order ref and re-fetch it for the verified customer; None if not theirs."""
    assert ctx.connector is not None
    customer_id = ctx.verification.customer_id
    if customer_id is None:
        return None
    order_id = refs.resolve(ctx.db, ctx.tenant_id, ctx.conversation.id, "order", ref)
    if order_id is None:
        return None
    order = ctx.connector.get_order(customer_id, order_id)
    if order is None or order.customer_id != customer_id:
        return None
    return order


def _allow_number(ctx: AgentContext, value: str) -> None:
    runs = re.findall(r"\d+", value)
    ctx.allowed_numbers.update([*runs, "".join(runs)])


def order_brief(ctx: AgentContext, order: Order) -> dict[str, Any]:
    _allow_number(ctx, order.number)
    return {
        "ref": refs.issue(ctx.db, ctx.tenant_id, ctx.conversation.id, "order", order.id),
        "number": order.number,
        "status": order.status,
        "payment": order.financial_status,
        "fulfillment": order.fulfillment_status,
        "total": str(order.total),
        "currency": order.currency,
        "placed": order.created_at[:10],
    }


def _find_mine(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    assert ctx.connector is not None and ctx.verification.customer_id is not None
    orders = [
        o
        for o in ctx.connector.list_orders(ctx.verification.customer_id, limit=5)
        if o.customer_id == ctx.verification.customer_id
    ]
    items = [order_brief(ctx, o) for o in orders]
    return ToolResult("ok" if items else "not_found", {"orders": items}, f"{len(items)} orders")


def _get(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    order = owned_order(ctx, args["order"])
    if order is None:
        return ToolResult("refused", {"error": "unknown_ref"}, "order ref refused")
    data = order_brief(ctx, order)
    data["items"] = [
        {"title": ln.title, "quantity": ln.quantity, "unit_price": str(ln.unit_price)}
        for ln in order.lines
    ]
    data["tracking"] = list(order.tracking)
    for number in order.tracking:
        _allow_number(ctx, number)
    data["tracking_links"] = [u for u in (_allow(ctx, url) for url in order.tracking_urls) if u]
    data["ship_to_city"] = order.shipping_address.city if order.shipping_address else None
    data["can_cancel"] = order.cancellable and order.status == "open"
    return ToolResult("ok", data, "order details")


TOOLS = [
    Tool(
        name="find_my_orders",
        tier="read",
        description="find_my_orders {} — the verified customer's recent orders",
        args={},
        run=_find_mine,
        verify=L1,
        needs_store=True,
        max_per_turn=1,
    ),
    Tool(
        name="get_order",
        tier="read",
        description='get_order {"order": "O1"} — status, items, delivery and tracking of one order',
        args={"order": Arg("ref")},
        run=_get,
        verify=L1,
        needs_store=True,
    ),
]
