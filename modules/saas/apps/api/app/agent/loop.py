"""The bounded agent loop (design section 4).

The model proposes one step at a time; ``policy.check`` and the tool decide what happens.
Bounds: at most ``policy.MAX_TOOL_STEPS`` tool steps, ``MAX_MODEL_CALLS`` model calls, one
repair attempt for an invalid step. Any store failure, bound hit, invalid output or blocked
reply ends in a handover with a safe reply. Steps are logged without customer text.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.agent import options, policy, prompts, reply_filter
from app.agent.connectors.base import StoreError
from app.agent.context import AgentContext
from app.agent.sanitize import clean_text, wrap_data
from app.agent.steps import InvalidStep, parse
from app.agent.tools.base import BadArgs, check_args
from app.agent.tools.registry import REGISTRY
from app.chat.deadline import TurnBudget
from app.chat.providers import ChatModel, ProviderError
from app.db.models import AgentTurn

logger = logging.getLogger(__name__)

MAX_MODEL_CALLS = 6
MAX_OUTPUT_TOKENS = 500
MAX_HISTORY = 10
MAX_HISTORY_CHARS = 1500


@dataclass
class AgentResult:
    reply: str
    outcome: str  # reply | handover
    handover_reason: str | None = None
    handover_summary: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    proposals: list[dict[str, Any]] = field(default_factory=list)
    model_calls: int = 0
    choices: list[str] = field(default_factory=list)


def _messages(
    ctx: AgentContext, history: list[dict[str, str]], question: str
) -> list[dict[str, str]]:
    out = [{"role": "system", "content": prompts.system_prompt(ctx)}]
    for turn in history[-MAX_HISTORY:]:
        role = "assistant" if turn.get("role") == "assistant" else "user"
        out.append(
            {"role": role, "content": clean_text(str(turn.get("content", "")), MAX_HISTORY_CHARS)}
        )
    out.append({"role": "user", "content": clean_text(question, MAX_HISTORY_CHARS)})
    return out


def _choices(ctx: AgentContext, labels: tuple[str, ...]) -> list[str]:
    """The model's choices as button labels, or none when they are not usable."""
    cleaned = [" ".join(clean_text(label, options.MAX_LABEL).split()) for label in labels]
    first: dict[str, str] = {}
    for label in filter(None, cleaned):
        first.setdefault(label.casefold(), label)
    unique = list(first.values())
    if not options.MIN_CHOICES <= len(unique) <= options.MAX_CHOICES:
        return []
    return unique if all(reply_filter.check_reply(ctx, label).ok for label in unique) else []


def _handover(
    ctx: AgentContext, result: AgentResult, reason: str, summary: str = ""
) -> AgentResult:
    result.outcome = "handover"
    result.handover_reason = reason
    result.handover_summary = clean_text(summary, 300)
    result.reply = prompts.fallback_reply(ctx.language)
    return result


def run_agent(
    ctx: AgentContext, *, question: str, history: list[dict[str, str]], model: ChatModel
) -> AgentResult:
    result = AgentResult(reply="", outcome="reply")
    ctx.tool_calls.clear()  # per-turn limits
    ctx.proposals.clear()
    messages = _messages(ctx, history, question)
    repaired = False
    from app.chat.service import _set_call_timeout

    budget = TurnBudget.start(ctx.settings)
    while True:
        if budget.remaining() <= 0:
            return _handover(ctx, result, "turn_deadline")
        if result.model_calls >= MAX_MODEL_CALLS:
            return _handover(ctx, result, "model_call_limit")
        _set_call_timeout(model, budget.remaining())
        try:
            raw = model.complete(messages, json_mode=True, max_tokens=MAX_OUTPUT_TOKENS)
        except ProviderError:
            result.model_calls += 1
            return _handover(ctx, result, "provider_failure")
        result.model_calls += 1
        try:
            step = parse(raw)
        except InvalidStep as exc:
            result.steps.append({"step": "invalid", "detail": str(exc)})
            if repaired:
                return _handover(ctx, result, "invalid_output")
            repaired = True
            messages.append({"role": "assistant", "content": clean_text(raw, 500)})
            messages.append({"role": "user", "content": prompts.REPAIR})
            continue

        if step.kind == "handover":
            result.steps.append({"step": "handover", "reason": step.reason})
            return _handover(ctx, result, f"agent_{step.reason}", step.text)

        if step.kind == "reply":
            checked = reply_filter.check_reply(ctx, step.text)
            if not checked.ok:
                result.steps.append({"step": "reply_blocked", "reason": checked.reason})
                return _handover(ctx, result, f"reply_blocked_{checked.reason}")
            result.steps.append({"step": "reply"})
            result.reply = checked.text
            result.proposals = list(ctx.proposals)
            if not result.proposals:  # a proposal gets the server's own Yes / Change / No
                result.choices = _choices(ctx, step.options)
            if result.choices:
                result.steps.append({"step": "options", "summary": " | ".join(result.choices)})
            return result

        # tool step
        messages.append({"role": "assistant", "content": clean_text(raw, 800)})
        tool = REGISTRY.get(step.tool)
        if tool is None:
            result.steps.append({"step": "tool", "tool": step.tool[:40], "outcome": "unknown_tool"})
            messages.append(
                {"role": "user", "content": wrap_data("system", {"error": "unknown_tool"})}
            )
            continue
        try:
            args = check_args(tool, step.args)
        except BadArgs as exc:
            result.steps.append({"step": "tool", "tool": tool.name, "outcome": "bad_args"})
            messages.append(
                {
                    "role": "user",
                    "content": wrap_data(tool.name, {"error": "bad_args", "detail": str(exc)}),
                }
            )
            continue
        decision = policy.check(ctx, tool)
        if not decision.allowed:
            result.steps.append({"step": "tool", "tool": tool.name, "outcome": decision.code})
            if decision.code == "turn_limit":
                return _handover(ctx, result, "tool_step_limit")
            messages.append(
                {"role": "user", "content": wrap_data(tool.name, {"error": decision.code})}
            )
            continue
        ctx.tool_calls[tool.name] = ctx.tool_calls.get(tool.name, 0) + 1
        try:
            outcome = tool.run(ctx, args)
        except StoreError as exc:
            logger.warning("agent store error tool=%s code=%s", tool.name, exc.code)
            result.steps.append({"step": "tool", "tool": tool.name, "outcome": f"store_{exc.code}"})
            return _handover(ctx, result, "store_unavailable")
        result.steps.append(
            {
                "step": "tool",
                "tool": tool.name,
                "outcome": outcome.outcome,
                "summary": outcome.summary[:200],
            }
        )
        if outcome.handover:
            return _handover(ctx, result, outcome.handover)
        messages.append(
            {
                "role": "user",
                "content": wrap_data(tool.name, {"outcome": outcome.outcome, **outcome.data}),
            }
        )


def save_turn(
    ctx: AgentContext, result: AgentResult, *, visitor_message_id: Any, mode: str
) -> AgentTurn:
    turn = AgentTurn(
        tenant_id=ctx.tenant_id,
        conversation_id=ctx.conversation.id,
        visitor_message_id=visitor_message_id,
        mode=mode,
        steps=result.steps,
        reply=result.reply,
        outcome=result.outcome,
        handover_reason=result.handover_reason,
        handover_summary=result.handover_summary or None,
        model_calls=result.model_calls,
    )
    ctx.db.add(turn)
    ctx.db.flush()
    return turn
