"""Order changes (design phase 4): place_order, cancel_order, change_address.

Tools only PROPOSE. The proposal summary is written here from store data, never from model
text; the customer confirms with a plain "yes" when it is the only open request and was the
last thing they were sent, else with ``YES <code>`` (ledger.confirm_*). The store call runs
in the executors below with the ledger's idempotency key. The customer id is bound into the
action at proposal time, so execution never depends on who is chatting later.
Shadow mode proposes nothing (outcome ``shadow_skipped``). Business limits are checked here.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.agent import ledger, messages, policy, refs, signing
from app.agent.connectors.base import Address, CartLine, StoreConnector
from app.agent.context import L0, L2, AgentContext
from app.agent.tools.base import Arg, Tool, ToolResult
from app.agent.tools.orders import owned_order
from app.db.models import AgentAction, AgentSettings

DEFAULT_MAX_ITEMS = 20
DEFAULT_ORDERS_PER_DAY = 3
DEFAULT_CANCEL_WINDOW_HOURS = 24


def _shadow(what: str) -> ToolResult:
    return ToolResult("shadow_skipped", {"note": "shadow mode: nothing proposed"}, f"would {what}")


def _proposal(ctx: AgentContext, action: AgentAction) -> ToolResult:
    code = signing.confirm_code(ctx.signing_key, action.id)
    ctx.proposals.append({"action_id": str(action.id), "summary": action.summary, "code": code})
    return ToolResult(
        "proposed",
        {
            "proposed": True,
            "summary": action.summary,
            "note": "The system adds this summary and how to confirm under your reply. Do not "
            "repeat it and do not say it is done. Write one short friendly sentence.",
        },
        f"proposed {action.tool}",
    )


def _propose(
    ctx: AgentContext,
    tool: str,
    kind: str | None,
    object_id: str | None,
    args: dict[str, Any],
    summary: str,
) -> ToolResult:
    action = ledger.propose(
        ctx.db,
        tenant_id=ctx.tenant_id,
        conversation_id=ctx.conversation.id,
        contact_id=ctx.contact_id,
        tool=tool,
        object_kind=kind,
        object_id=object_id,
        arguments=args,
        summary=summary,
        now=ctx.now,
    )
    if action.status in ("done", "running", "confirmed", "unknown"):
        return ToolResult(
            "refused", {"error": "already_" + action.status}, f"{tool} already {action.status}"
        )
    return _proposal(ctx, action)


# --- place_order --------------------------------------------------------------------------


def _orders_today(ctx: AgentContext) -> int:
    if ctx.contact_id is None:
        filters = [AgentAction.conversation_id == ctx.conversation.id]
    else:
        filters = [AgentAction.contact_id == ctx.contact_id]
    return int(
        ctx.db.scalar(
            select(func.count())
            .select_from(AgentAction)
            .where(
                AgentAction.tenant_id == ctx.tenant_id,
                AgentAction.tool == "place_order",
                AgentAction.status.in_(("confirmed", "running", "done", "unknown")),
                AgentAction.created_at > ctx.now - timedelta(days=1),
                *filters,
            )
        )
        or 0
    )


def _place_order(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    assert ctx.connector is not None
    if not policy.writes_execute(ctx):
        return _shadow("propose an order")
    if _orders_today(ctx) >= policy.limit_int(
        ctx, "orders_per_contact_day", DEFAULT_ORDERS_PER_DAY
    ):
        return ToolResult("refused", {"error": "order_limit"}, "order limit reached", "order_limit")
    lines: list[dict[str, Any]] = []
    summary_parts: list[str] = []
    total = Decimal("0")
    currency = ""
    count = 0
    for item in args["lines"]:
        product_id = refs.resolve(
            ctx.db, ctx.tenant_id, ctx.conversation.id, "product", item["product"]
        )
        if product_id is None:
            return ToolResult(
                "refused", {"error": "unknown_ref", "ref": item["product"][:8]}, "bad product ref"
            )
        product = ctx.connector.get_product(product_id)
        if product is None or not product.variants:
            return ToolResult("refused", {"error": "product_unavailable"}, "product gone")
        wanted = (item.get("variant") or "").strip().casefold()
        variants = [v for v in product.variants if not wanted or v.title.casefold() == wanted]
        if not wanted and len(product.variants) > 1:
            return ToolResult(
                "refused",
                {"error": "choose_variant", "options": [v.title for v in product.variants]},
                "variant needed",
            )
        if not variants:
            return ToolResult("refused", {"error": "unknown_variant"}, "unknown variant")
        variant = variants[0]
        if not variant.available:
            return ToolResult(
                "refused", {"error": "out_of_stock", "title": product.title}, "out of stock"
            )
        if currency and product.currency != currency:
            return ToolResult("refused", {"error": "mixed_currency"}, "mixed currency")
        currency = product.currency
        count += item["quantity"]
        total += variant.price * item["quantity"]
        lines.append({"variant_id": variant.id, "quantity": item["quantity"]})
        label = (
            product.title if len(product.variants) == 1 else f"{product.title} ({variant.title})"
        )
        summary_parts.append(f"{item['quantity']} x {label}")
    if count > policy.limit_int(ctx, "max_items", DEFAULT_MAX_ITEMS):
        return ToolResult("refused", {"error": "too_many_items"}, "max items", "order_over_limit")
    max_value = policy.limit_decimal(ctx, "max_order_value")
    if max_value is not None and total > max_value:
        return ToolResult("refused", {"error": "over_value_limit"}, "max value", "order_over_limit")
    summary = messages.summary(
        "place_order",
        ctx.language,
        items=", ".join(summary_parts),
        total=f"{total:.2f}",
        currency=currency,
    )
    stored = {"customer_id": ctx.verification.customer_id, "lines": lines}
    return _propose(ctx, "place_order", None, None, stored, summary)


def _run_place(connector: StoreConnector, action: AgentAction) -> dict[str, Any]:
    lines = [
        CartLine(str(ln["variant_id"]), int(ln["quantity"])) for ln in action.arguments["lines"]
    ]
    draft = connector.create_draft_order(
        action.arguments.get("customer_id"), lines, idempotency_key=action.idempotency_key
    )
    return {
        "draft_id": draft.id,
        "checkout_url": draft.checkout_url,
        "total": str(draft.total),
        "currency": draft.currency,
    }


def _reread_place(connector: StoreConnector, action: AgentAction) -> bool:
    # Draft creation is idempotent on the key: asking again returns the same draft or makes it.
    _run_place(connector, action)
    return True


def _check_order_limit(db: OrmSession, action: AgentAction, now: datetime) -> str | None:
    """The daily order limit again at execution: several proposals may be waiting."""
    ledger.lock_customer(db, action)
    agent = db.get(AgentSettings, action.tenant_id)
    raw = (agent.limits or {}).get("orders_per_contact_day") if agent is not None else None
    limit = raw if isinstance(raw, int) and raw >= 0 else DEFAULT_ORDERS_PER_DAY
    same_customer = (
        AgentAction.contact_id == action.contact_id
        if action.contact_id is not None
        else AgentAction.conversation_id == action.conversation_id
    )
    placed = db.scalar(
        select(func.count())
        .select_from(AgentAction)
        .where(
            AgentAction.tenant_id == action.tenant_id,
            AgentAction.tool == "place_order",
            AgentAction.status.in_(("running", "done", "unknown")),
            AgentAction.updated_at > now - timedelta(days=1),
            AgentAction.id != action.id,
            same_customer,
        )
    )
    return "order_limit_reached" if int(placed or 0) >= limit else None


# --- cancel_order -------------------------------------------------------------------------


def _hours_since(created_at: str, now: datetime) -> float | None:
    try:
        placed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - placed).total_seconds() / 3600


def _cancel(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if not policy.writes_execute(ctx):
        return _shadow("propose a cancellation")
    order = owned_order(ctx, args["order"])
    if order is None:
        return ToolResult("refused", {"error": "unknown_ref"}, "order ref refused")
    if order.status != "open" or not order.cancellable:
        return ToolResult("refused", {"error": "not_cancellable"}, "not cancellable")
    window = policy.limit_int(ctx, "cancel_window_hours", DEFAULT_CANCEL_WINDOW_HOURS)
    age = _hours_since(order.created_at, ctx.now)
    if age is None or age > window:
        return ToolResult(
            "refused", {"error": "outside_cancel_window", "hours": window}, "outside window"
        )
    items = sum(ln.quantity for ln in order.lines)
    summary = messages.summary(
        "cancel_order",
        ctx.language,
        number=order.number,
        count=str(items),
        total=f"{order.total:.2f}",
        currency=order.currency,
    )
    stored = {"customer_id": ctx.verification.customer_id, "order_id": order.id}
    return _propose(ctx, "cancel_order", "order", order.id, stored, summary)


def _run_cancel(connector: StoreConnector, action: AgentAction) -> dict[str, Any]:
    order = connector.cancel_order(
        action.arguments["customer_id"],
        action.arguments["order_id"],
        idempotency_key=action.idempotency_key,
    )
    return {"order_number": order.number, "status": order.status}


def _reread_cancel(connector: StoreConnector, action: AgentAction) -> bool:
    order = connector.get_order(action.arguments["customer_id"], action.arguments["order_id"])
    return order is not None and order.status == "cancelled"


# --- change_address -----------------------------------------------------------------------


ADDRESS_FIELDS = ("name", "line1", "line2", "city", "region", "postal_code", "country", "phone")


def _change_address(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if not policy.writes_execute(ctx):
        return _shadow("propose an address change")
    order = owned_order(ctx, args["order"])
    if order is None:
        return ToolResult("refused", {"error": "unknown_ref"}, "order ref refused")
    if order.status != "open" or order.fulfillment_status != "unfulfilled":
        return ToolResult("refused", {"error": "already_shipped"}, "already fulfilled")
    country = args["country"].strip().upper()
    if len(country) != 2 or not country.isalpha():
        return ToolResult("refused", {"error": "country_must_be_2_letter_code"}, "bad country")
    address = {k: (args.get(k) or "").strip() for k in ADDRESS_FIELDS}
    address["country"] = country
    shown = ", ".join(v for k, v in address.items() if v and k != "phone")
    summary = messages.summary("change_address", ctx.language, number=order.number, address=shown)
    stored = {"customer_id": ctx.verification.customer_id, "order_id": order.id, "address": address}
    return _propose(ctx, "change_address", "order", order.id, stored, summary)


def _address(action: AgentAction) -> Address:
    a = action.arguments["address"]
    return Address(
        name=a["name"],
        line1=a["line1"],
        line2=a.get("line2", ""),
        city=a["city"],
        region=a.get("region", ""),
        postal_code=a.get("postal_code", ""),
        country=a["country"],
        phone=a.get("phone") or None,
    )


def _run_address(connector: StoreConnector, action: AgentAction) -> dict[str, Any]:
    order = connector.update_shipping_address(
        action.arguments["customer_id"],
        action.arguments["order_id"],
        _address(action),
        idempotency_key=action.idempotency_key,
    )
    return {"order_number": order.number}


def _reread_address(connector: StoreConnector, action: AgentAction) -> bool:
    order = connector.get_order(action.arguments["customer_id"], action.arguments["order_id"])
    if order is None or order.shipping_address is None:
        return False
    wanted = _address(action)
    return (order.shipping_address.line1, order.shipping_address.city) == (
        wanted.line1,
        wanted.city,
    )


ledger.CHECKS["place_order"] = _check_order_limit
ledger.EXECUTORS.update(
    {
        "place_order": (_run_place, _reread_place),
        "cancel_order": (_run_cancel, _reread_cancel),
        "change_address": (_run_address, _reread_address),
    }
)

TOOLS = [
    Tool(
        name="place_order",
        tier="write",
        description=(
            'place_order {"lines": [{"product": "P1", "variant"?: str, "quantity": int}]} — '
            "propose an order; the customer confirms, then gets a checkout link"
        ),
        args={"lines": Arg("lines", max=10)},
        run=_place_order,
        # A draft order plus the store's own checkout moves no money; the checkout collects
        # payment and details. Linked to the store customer when one is verified.
        verify=L0,
        needs_store=True,
        max_per_turn=1,
    ),
    Tool(
        name="cancel_order",
        tier="write",
        description='cancel_order {"order": "O1"} — propose cancelling an order',
        args={"order": Arg("ref")},
        run=_cancel,
        verify=L2,
        needs_store=True,
        max_per_turn=1,
    ),
    Tool(
        name="change_address",
        tier="write",
        description=(
            'change_address {"order": "O1", "name", "line1", "line2"?, "city", "region"?, '
            '"postal_code"?, "country": "EG", "phone"?} — propose a new delivery address'
        ),
        args={
            "order": Arg("ref"),
            "name": Arg("str", max_len=100),
            "line1": Arg("str", max_len=150),
            "line2": Arg("str", required=False, max_len=150),
            "city": Arg("str", max_len=80),
            "region": Arg("str", required=False, max_len=80),
            "postal_code": Arg("str", required=False, max_len=20),
            "country": Arg("str", max_len=2),
            "phone": Arg("str", required=False, max_len=30),
        },
        run=_change_address,
        verify=L2,
        needs_store=True,
        max_per_turn=1,
    ),
]
