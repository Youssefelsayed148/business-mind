"""Tool definitions and argument checking.

A tool declares its tier, the verification level it needs, whether it needs a store, and an
argument schema. Arguments are checked here before the policy engine and the tool run; extra
keys, wrong types and over-long strings are refused. Refs are resolved inside the tool, which
also re-checks ownership against the store.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.agent.context import L0, AgentContext

TIERS = ("read", "identity", "write_low", "write", "control")


class BadArgs(Exception):
    pass


@dataclass(frozen=True)
class Arg:
    kind: str  # "str" | "int" | "ref" | "enum" | "lines" | "items"
    required: bool = True
    max_len: int = 200
    min: int = 0
    max: int = 0
    choices: tuple[str, ...] = ()
    ref_kind: str = ""


@dataclass
class ToolResult:
    outcome: str  # ok | refused | not_found | needs_verification | error | proposed
    data: dict[str, Any] = field(default_factory=dict)
    # Short, customer-text-free line for the staff step log.
    summary: str = ""
    handover: str | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    tier: str
    description: str  # one line for the system prompt
    args: dict[str, Arg]
    run: Callable[[AgentContext, dict[str, Any]], ToolResult]
    verify: int = L0
    needs_store: bool = False
    max_per_turn: int = 3


def _check_items(name: str, value: object, spec: Arg) -> list[dict[str, Any]]:
    """``items``: up to ``spec.max`` of ``{"title": str<=120, "quantity": 1..20}``."""
    if not isinstance(value, list) or not 1 <= len(value) <= spec.max:
        raise BadArgs(f"bad {name}")
    items = []
    for item in value:
        if (
            not isinstance(item, dict)
            or set(item) != {"title", "quantity"}
            or not isinstance(item["title"], str)
            or not 1 <= len(item["title"].strip()) <= 120
            or not isinstance(item["quantity"], int)
            or isinstance(item["quantity"], bool)
            or not 1 <= item["quantity"] <= 20
        ):
            raise BadArgs(f"bad {name}")
        items.append({"title": item["title"].strip(), "quantity": item["quantity"]})
    return items


def check_args(tool: Tool, raw: object) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise BadArgs("args must be an object")
    unknown = set(raw) - set(tool.args)
    if unknown:
        raise BadArgs(f"unknown args: {sorted(unknown)[:3]}")
    out: dict[str, Any] = {}
    for name, spec in tool.args.items():
        if name not in raw or raw[name] in (None, ""):
            if spec.required:
                raise BadArgs(f"missing {name}")
            continue
        value = raw[name]
        if spec.kind in ("str", "ref"):
            if not isinstance(value, str) or len(value) > (
                12 if spec.kind == "ref" else spec.max_len
            ):
                raise BadArgs(f"bad {name}")
            out[name] = value.strip()
        elif spec.kind == "int":
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not spec.min <= value <= spec.max
            ):
                raise BadArgs(f"bad {name}")
            out[name] = value
        elif spec.kind == "enum":
            if value not in spec.choices:
                raise BadArgs(f"bad {name}")
            out[name] = value
        elif spec.kind == "items":
            out[name] = _check_items(name, value, spec)
        elif spec.kind == "lines":
            if not isinstance(value, list) or not 1 <= len(value) <= spec.max:
                raise BadArgs(f"bad {name}")
            lines = []
            for item in value:
                if (
                    not isinstance(item, dict)
                    or set(item) - {"product", "variant", "quantity"}
                    or not isinstance(item.get("product"), str)
                    or not isinstance(item.get("quantity"), int)
                    or isinstance(item.get("quantity"), bool)
                    or not 1 <= item["quantity"] <= 20
                    or ("variant" in item and not isinstance(item["variant"], str))
                    or len(str(item.get("variant", ""))) > 80
                ):
                    raise BadArgs(f"bad {name}")
                lines.append(item)
            out[name] = lines
        else:  # pragma: no cover - programming error
            raise BadArgs("unknown arg kind")
    return out
