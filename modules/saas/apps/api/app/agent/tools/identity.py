"""Verification tools (design 7.1). Answers never reveal whether an order exists."""

from __future__ import annotations

from typing import Any

from app.agent import verification
from app.agent.context import L1, L2, AgentContext
from app.agent.tools.base import Arg, Tool, ToolResult


def _locked(ctx: AgentContext) -> ToolResult | None:
    if verification.locked_out(ctx):
        return ToolResult(
            "refused", {"error": "too_many_attempts"}, "verification locked", "verification_locked"
        )
    return None


def _verify_customer(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if (stop := _locked(ctx)) is not None:
        return stop
    if not args.get("email") and not args.get("phone"):
        return ToolResult("refused", {"error": "need_email_or_phone"}, "missing contact detail")
    ok = verification.verify_by_order(
        ctx, order_number=args["order_number"], email=args.get("email"), phone=args.get("phone")
    )
    if not ok:
        return ToolResult(
            "refused",
            {"verified": False, "message": "No match. Check the order number and contact detail."},
            "order match failed",
        )
    return ToolResult("ok", {"verified": True, "level": ctx.verification.level}, "verified L1")


def _send_code(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if ctx.verification.level >= L2:
        return ToolResult("ok", {"already_verified": True}, "already L2")
    if (stop := _locked(ctx)) is not None:
        return stop
    status = verification.send_code(ctx)
    if status == "unavailable":
        return ToolResult(
            "refused",
            {"error": "codes_unavailable"},
            "code sender unavailable",
            "verification_unavailable",
        )
    if status == "no_contact":
        return ToolResult(
            "refused",
            {"error": "no_contact_on_file"},
            "no contact on file",
            "verification_unavailable",
        )
    channel = status.split(":", 1)[1]
    return ToolResult("ok", {"sent": True, "via": channel}, f"code sent via {channel}")


def _check_code(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if (stop := _locked(ctx)) is not None:
        return stop
    if verification.check_code(ctx, args["code"]):
        return ToolResult("ok", {"verified": True, "level": 2}, "verified L2")
    return ToolResult("refused", {"verified": False}, "code check failed")


TOOLS = [
    Tool(
        name="verify_customer",
        tier="identity",
        description=(
            'verify_customer {"order_number": str, "email"?: str, "phone"?: str} — prove who the '
            "customer is with an order number and the email or phone used on that order"
        ),
        args={
            "order_number": Arg("str", max_len=30),
            "email": Arg("str", required=False, max_len=120),
            "phone": Arg("str", required=False, max_len=30),
        },
        run=_verify_customer,
        needs_store=True,
        max_per_turn=2,
    ),
    Tool(
        name="send_verification_code",
        tier="identity",
        description=(
            "send_verification_code {} — send a one-time code to the contact details on file "
            "(needed for cancelling or changing an order)"
        ),
        args={},
        run=_send_code,
        verify=L1,
        needs_store=True,
        max_per_turn=1,
    ),
    Tool(
        name="check_verification_code",
        tier="identity",
        description='check_verification_code {"code": str} — check the 6-digit code received',
        args={"code": Arg("str", max_len=10)},
        run=_check_code,
        verify=L1,
        needs_store=True,
        max_per_turn=1,
    ),
]
