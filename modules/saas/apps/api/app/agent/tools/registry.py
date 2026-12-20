"""All agent tools, by name. A tool not listed here does not exist for the model."""

from __future__ import annotations

from app.agent.tools import changes, identity, knowledge, orders, products, refunds, tickets
from app.agent.tools.base import Tool

REGISTRY: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    if tool.name in REGISTRY:  # pragma: no cover - programming error
        raise RuntimeError(f"duplicate tool {tool.name}")
    REGISTRY[tool.name] = tool


register(knowledge.TOOL)
for _tool in (
    *identity.TOOLS,
    *products.TOOLS,
    *orders.TOOLS,
    *changes.TOOLS,
    *tickets.TOOLS,
    *refunds.TOOLS,
):
    register(_tool)
