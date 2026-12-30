"""The deterministic policy engine (design 7.3 layer 6). Plain code, no model.

Decides whether a tool call may run at all. Business rules on objects (cancel window, order
value) live in the tools, which call the helpers here, so every limit is in code.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.agent.context import AgentContext
from app.agent.tools.base import Tool

# Always on when the agent is on; everything else must be switched on by the tenant.
ALWAYS_ON = ("search_knowledge", "handover")
WRITE_TIERS = ("write_low", "write")
MAX_TOOL_STEPS = 4


@dataclass(frozen=True)
class Decision:
    allowed: bool
    code: str = "ok"


def tool_enabled(ctx: AgentContext, name: str) -> bool:
    enabled = ctx.agent.tools or []
    if name in ALWAYS_ON or name in enabled:
        return True
    from app.agent.tools.registry import REGISTRY

    tool = REGISTRY.get(name)
    if tool is None or tool.tier != "identity":
        return False
    # Verification tools come with any enabled tool that needs a verified customer.
    needed = max((REGISTRY[t].verify for t in enabled if t in REGISTRY), default=0)
    if name in ("send_verification_code", "check_verification_code"):
        return needed >= 2  # one-time codes only matter for level-2 tools
    return needed >= 1


def check(ctx: AgentContext, tool: Tool) -> Decision:
    if not tool_enabled(ctx, tool.name):
        return Decision(False, "tool_disabled")
    if tool.needs_store and ctx.connector is None:
        return Decision(False, "store_not_connected")
    if ctx.verification.level < tool.verify:
        return Decision(False, "needs_verification")
    used = ctx.tool_calls.get(tool.name, 0)
    if used >= tool.max_per_turn:
        return Decision(False, "tool_limit")
    if sum(ctx.tool_calls.values()) >= MAX_TOOL_STEPS:
        return Decision(False, "turn_limit")
    return Decision(True)


def limit_decimal(ctx: AgentContext, key: str) -> Decimal | None:
    raw = (ctx.agent.limits or {}).get(key)
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        return None
    return value if value >= 0 else None


def limit_int(ctx: AgentContext, key: str, default: int) -> int:
    raw = (ctx.agent.limits or {}).get(key)
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    return default


def writes_execute(ctx: AgentContext) -> bool:
    """Shadow mode never performs or proposes customer-visible writes."""
    return ctx.mode in ("supervised", "autonomous")
