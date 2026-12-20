"""All agent tools, by name. A tool not listed here does not exist for the model."""

from __future__ import annotations

from app.agent.tools import knowledge
from app.agent.tools.base import Tool

REGISTRY: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    if tool.name in REGISTRY:  # pragma: no cover - programming error
        raise RuntimeError(f"duplicate tool {tool.name}")
    REGISTRY[tool.name] = tool


register(knowledge.TOOL)
