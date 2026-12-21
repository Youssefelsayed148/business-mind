"""Catalog tools: public product data, no verification needed."""

from __future__ import annotations

from typing import Any

from app.agent import refs
from app.agent.connectors.base import Product
from app.agent.context import AgentContext
from app.agent.reply_filter import host_of
from app.agent.tools.base import Arg, Tool, ToolResult


def _allow(ctx: AgentContext, url: str | None) -> str | None:
    if not url or not url.lower().startswith("https://"):
        return None
    host = host_of(url)
    if host:
        ctx.allowed_hosts.add(host)
    return url


def _brief(ctx: AgentContext, product: Product) -> dict[str, Any]:
    price = product.price_from
    return {
        "ref": refs.issue(ctx.db, ctx.tenant_id, ctx.conversation.id, "product", product.id),
        "title": product.title,
        "price_from": str(price) if price is not None else None,
        "currency": product.currency,
        "available": any(v.available for v in product.variants),
        "url": _allow(ctx, product.url),
    }


def _search(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    assert ctx.connector is not None
    found = ctx.connector.search_products(args["query"], limit=5)
    items = [_brief(ctx, p) for p in found]
    return ToolResult("ok" if items else "not_found", {"products": items}, f"{len(items)} products")


def _get(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    assert ctx.connector is not None
    product_id = refs.resolve(
        ctx.db, ctx.tenant_id, ctx.conversation.id, "product", args["product"]
    )
    if product_id is None:
        return ToolResult("refused", {"error": "unknown_ref"}, "unknown product ref")
    product = ctx.connector.get_product(product_id)
    if product is None:
        return ToolResult("not_found", {"error": "not_found"}, "product gone")
    data = _brief(ctx, product)
    data["description"] = product.description
    data["variants"] = [
        {"title": v.title, "price": str(v.price), "available": v.available}
        for v in product.variants
    ]
    return ToolResult("ok", data, "product details")


TOOLS = [
    Tool(
        name="search_products",
        tier="read",
        description='search_products {"query": str} — find products: price, availability, link',
        args={"query": Arg("str", max_len=120)},
        run=_search,
        needs_store=True,
    ),
    Tool(
        name="get_product",
        tier="read",
        description='get_product {"product": "P1"} — one product with its variants (sizes/options)',
        args={"product": Arg("ref")},
        run=_get,
        needs_store=True,
    ),
]
