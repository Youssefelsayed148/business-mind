"""Customer verification level for a conversation (design 7.1). Phase 1: always L0."""

from __future__ import annotations

from app.agent.context import AgentContext, Verification


def current(ctx: AgentContext) -> Verification:
    return Verification()
