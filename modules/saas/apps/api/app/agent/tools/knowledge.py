"""search_knowledge: the existing grounded Q&A brain, used as a tool."""

from __future__ import annotations

from typing import Any

from app.agent.context import AgentContext
from app.agent.tools.base import Arg, Tool, ToolResult


def _run(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if ctx.knowledge is None:
        return ToolResult("error", {"error": "knowledge_unavailable"}, "knowledge unavailable")
    reply = ctx.knowledge(args["query"])
    if reply is None:
        return ToolResult("error", {"error": "knowledge_unavailable"}, "knowledge unavailable")
    for citation in reply.citations or []:
        url = citation.get("source_url") if isinstance(citation, dict) else None
        if isinstance(url, str):
            from app.agent.reply_filter import host_of

            host = host_of(url)
            if host:
                ctx.allowed_hosts.add(host)
    return ToolResult(
        "ok" if reply.can_answer else "not_found",
        {"answer": reply.answer if reply.can_answer else "", "found": bool(reply.can_answer)},
        f"knowledge {'found' if reply.can_answer else 'not found'}",
    )


TOOL = Tool(
    name="search_knowledge",
    tier="read",
    description=(
        'search_knowledge {"query": str} — policies, FAQ, menu, hours, delivery info'
    ),
    args={"query": Arg("str", max_len=300)},
    run=_run,
    max_per_turn=2,
)
