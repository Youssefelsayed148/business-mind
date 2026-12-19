"""One MCP tool that acts: a single call to an existing API route.

The route keeps doing the validation and the role checks. This module only turns tool
arguments into that request, so an argument that is not declared here cannot be sent.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

ORG = "/api/v1/tenants/{tenant_id}"
BOT = ORG + "/bots/{bot_id}"
# Areas a connection may be given, and an organization Owner may switch off.
AREAS = ("bots", "channels", "campaigns", "inbox", "team")
# Off for an organization until its Owner turns them on (customer data goes to the provider).
DEFAULT_BLOCKED_AREAS = ("inbox",)

_PATH_PARAM = re.compile(r"\{(\w+)\}")
_PATH_VALUE = re.compile(r"[A-Za-z0-9_-]{1,100}")


class BadArguments(Exception):
    pass


@dataclass(frozen=True)
class Action:
    name: str
    area: str
    description: str
    method: str
    route: str  # starts with ORG; other {names} become required arguments
    body: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # name -> JSON schema
    query: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    required: tuple[str, ...] = ()  # required body or query arguments
    fixed: Mapping[str, Any] = field(default_factory=dict)  # always sent, never chosen
    # True: a person approves in Business Mind before anything happens.
    approval: bool = False
    # Set for a multipart route: arguments "filename" and "content" are sent as this file.
    upload_field: str | None = None

    @property
    def path_params(self) -> tuple[str, ...]:
        return tuple(p for p in _PATH_PARAM.findall(self.route) if p != "tenant_id")

    @property
    def reads(self) -> bool:
        return self.method == "GET"

    def schema(self) -> dict[str, Any]:
        text = {"type": "string"}
        properties: dict[str, Any] = {"organization_id": text}
        properties.update({name: text for name in self.path_params})
        if self.upload_field:
            properties.update({"filename": text, "content": text})
        properties.update({k: dict(v) for k, v in {**self.query, **self.body}.items()})
        required = ["organization_id", *self.path_params, *self.required]
        if self.upload_field:
            required += ["filename", "content"]
        if not self.reads:
            properties["idempotency_key"] = {
                "type": "string",
                "description": "Send the same value when retrying, so it happens once.",
            }
        return {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    query: dict[str, str]
    json: dict[str, Any] | None
    files: dict[str, tuple[str, bytes, str]] | None


def build_request(action: Action, tenant_id: UUID, args: Mapping[str, Any]) -> Request:
    """Check the arguments and fill the route. Raises ``BadArguments``."""
    schema = action.schema()
    unknown = sorted(set(args) - set(schema["properties"]))
    if unknown:
        raise BadArguments(f"Unknown arguments: {', '.join(unknown)}.")
    missing = [name for name in schema["required"] if args.get(name) is None]
    if missing:
        raise BadArguments(f"Missing arguments: {', '.join(missing)}.")
    path = action.route.replace("{tenant_id}", str(tenant_id))
    for name in action.path_params:
        value = str(args[name])
        if not _PATH_VALUE.fullmatch(value):
            raise BadArguments(f"{name} is not a valid ID.")
        path = path.replace("{" + name + "}", value)
    query = {name: str(args[name]) for name in action.query if args.get(name) is not None}
    files = None
    body: dict[str, Any] | None = None
    if action.upload_field:
        filename, content = str(args["filename"]), str(args["content"])
        if not filename or "/" in filename or "\\" in filename or len(filename) > 200:
            raise BadArguments("filename must be a plain file name.")
        files = {action.upload_field: (filename, content.encode("utf-8"), "text/plain")}
    elif action.method in ("POST", "PUT", "PATCH") or action.body or action.fixed:
        body = {name: args[name] for name in action.body if name in args}
        body.update(action.fixed)
    return Request(action.method, path, query, body, files)
