"""Parse and validate one model step (design 7.3 layer 7)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.agent.prompts import HANDOVER_REASONS

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


@dataclass(frozen=True)
class Step:
    kind: str  # tool | reply | handover
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    text: str = ""
    reason: str = ""


class InvalidStep(Exception):
    pass


def parse(raw: str) -> Step:
    text = _FENCE.sub("", raw.strip())
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise InvalidStep("not json") from exc
    if not isinstance(data, dict):
        raise InvalidStep("not an object")
    keys = set(data)
    if keys <= {"tool", "args"} and "tool" in keys:
        if not isinstance(data["tool"], str) or not re.fullmatch(r"[a-z_]{2,40}", data["tool"]):
            raise InvalidStep("bad tool name")
        args = data.get("args", {})
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise InvalidStep("bad args")
        return Step("tool", tool=data["tool"], args=args)
    if keys == {"reply"}:
        if not isinstance(data["reply"], str) or not data["reply"].strip():
            raise InvalidStep("bad reply")
        return Step("reply", text=data["reply"])
    if "handover" in keys and keys <= {"handover", "summary"}:
        reason = data["handover"]
        if reason not in HANDOVER_REASONS:
            reason = "other"
        summary = data.get("summary", "")
        return Step(
            "handover", reason=reason, text=summary[:300] if isinstance(summary, str) else ""
        )
    raise InvalidStep("unknown shape")
