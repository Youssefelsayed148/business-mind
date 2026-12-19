"""``/mcp``: Streamable HTTP, stateless (docs/PLAN-MCP-ACCESS.md, PLAN-MCP-WRITE-OAUTH.md).

A read tool is a GET on an existing API route from ``ALLOWED_ROUTES``; acting tools are in
``actions``. Each is, made inside this process
with the token's person in the request scope. Role, tenant, location and plan checks are
therefore the API's own; this module only narrows them: by token level and organization list.
"""

import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from typing import Any
from uuid import UUID

import anyio.to_thread
from fastapi import FastAPI
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import enforce_or_429
from app.db.models import Membership, Tenant
from app.db.session import get_session
from app.identity.roles import org_role_of
from app.mcp_access import acting, oauth, tokens
from app.mcp_access.actions import ACTIONS
from app.mcp_access.actions.base import Request as Request_
from app.mcp_access.execute import ToolFailed, perform

logger = logging.getLogger(__name__)
RATE_LIMIT_PER_MINUTE = 120
_ORG = "/api/v1/tenants/{tenant_id}"
_BOT = _ORG + "/bots/{bot_id}"

# Every route a tool may read. GET only.
ALLOWED_ROUTES = frozenset(
    {
        _ORG,
        _ORG + "/summary",
        _ORG + "/quota",
        _ORG + "/entitlements",
        _ORG + "/bots",
        _BOT,
        _BOT + "/readiness",
        _BOT + "/sources",
        _ORG + "/channels",
        _ORG + "/meta/accounts",
        _ORG + "/meta/automations",
        _ORG + "/meta/whatsapp/campaigns",
        _BOT + "/analytics/summary",
        _BOT + "/analytics/volume",
    }
)


class _Call:
    """One tool call for one token."""

    def __init__(self, app: FastAPI, access: tokens.TokenAccess, args: dict[str, Any]) -> None:
        self.app = app
        self.user_id = access.user.id
        self.tenant_ids = access.tenant_ids
        self.args = args

    def _uuid(self, name: str) -> UUID:
        try:
            return UUID(str(self.args.get(name)))
        except ValueError:
            raise ToolFailed("VALIDATION_ERROR", f"{name} must be an ID.") from None

    def organization(self) -> UUID:
        tenant_id = self._uuid("organization_id")
        if tenant_id not in self.tenant_ids:
            raise ToolFailed("NOT_FOUND", "Resource not found.")
        return tenant_id

    async def get(self, route: str, tenant_id: UUID, **params: str) -> Any:
        if route not in ALLOWED_ROUTES:
            raise RuntimeError(f"Route is not allowed for MCP: {route}")
        path = route.replace("{tenant_id}", str(tenant_id))
        if "{bot_id}" in path:
            path = path.replace("{bot_id}", str(self._uuid("bot_id")))

        return await perform(self.app, self.user_id, Request_("GET", path, params, None, None))

    async def optional(self, route: str, tenant_id: UUID) -> Any:
        """A section that may be switched off or closed to this role: None then."""
        try:
            return await self.get(route, tenant_id)
        except ToolFailed as failed:
            if failed.code in ("NOT_AVAILABLE", "NOT_FOUND", "FORBIDDEN"):
                return None
            raise


def _require_area(tenant_id: UUID, area: str) -> None:
    with contextmanager(get_session)() as db:
        tenant = db.get(Tenant, tenant_id)
        if tenant is None or area in tenant.mcp_blocked_areas:
            raise ToolFailed(
                "AREA_BLOCKED", "The organization's Owner has not turned this on for assistants."
            )


def _my_organizations(user_id: UUID, tenant_ids: frozenset[UUID]) -> list[dict[str, Any]]:
    with contextmanager(get_session)() as db:
        rows = db.execute(
            select(Tenant, Membership)
            .join(Membership, Membership.tenant_id == Tenant.id)
            .where(Membership.user_id == user_id, Tenant.id.in_(tenant_ids))
            .order_by(Tenant.created_at)
        ).all()
        return [
            {
                "organization_id": str(tenant.id),
                "name": tenant.name,
                "my_role": org_role_of(membership.role, membership.org_role),
            }
            for tenant, membership in rows
        ]


async def _list_organizations(call: _Call) -> Any:
    rows = await anyio.to_thread.run_sync(_my_organizations, call.user_id, call.tenant_ids)
    return {"organizations": rows}


async def _list_bots(call: _Call) -> Any:
    bots = await call.get(_ORG + "/bots", call.organization())
    # The directory every level may see: names, IDs and status only.
    return {"bots": [{"bot_id": b["id"], "name": b["name"], "status": b["status"]} for b in bots]}


async def _get_organization(call: _Call) -> Any:
    org = call.organization()
    return {
        "organization": await call.get(_ORG, org),
        "my_role": await call.optional(_ORG + "/summary", org),
        "usage": await call.optional(_ORG + "/quota", org),
        "plan": await call.optional(_ORG + "/entitlements", org),
    }


async def _get_bot(call: _Call) -> Any:
    org = call.organization()
    return {
        "bot": await call.get(_BOT, org),
        "readiness": await call.optional(_BOT + "/readiness", org),
    }


async def _list_knowledge(call: _Call) -> Any:
    return {"sources": await call.get(_BOT + "/sources", call.organization())}


async def _list_channels(call: _Call) -> Any:
    org = call.organization()
    return {
        "meta_accounts": await call.optional(_ORG + "/meta/accounts", org),
        "channel_connections": await call.optional(_ORG + "/channels", org),
    }


async def _list_automations(call: _Call) -> Any:
    return await call.get(_ORG + "/meta/automations", call.organization())


async def _list_campaigns(call: _Call) -> Any:
    return await call.get(_ORG + "/meta/whatsapp/campaigns", call.organization())


async def _get_analytics(call: _Call) -> Any:
    org = call.organization()
    window = {k: str(call.args[k]) for k in ("from", "to") if call.args.get(k)}
    return {
        "summary": await call.get(_BOT + "/analytics/summary", org, **window),
        "volume": await call.get(_BOT + "/analytics/volume", org, **window),
    }


Handler = Callable[[_Call], Awaitable[Any]]
_DIRECTORY = ("list_organizations", "list_bots")
_ORG_ARG = ("organization_id",)
_BOT_ARGS = ("organization_id", "bot_id")
# name -> (handler, description, required arguments, optional arguments)
TOOLS: dict[str, tuple[Handler, str, tuple[str, ...], tuple[str, ...]]] = {
    "list_organizations": (
        _list_organizations,
        "The organizations this token can reach, with your role in each.",
        (),
        (),
    ),
    "list_bots": (_list_bots, "Bots of one organization: name, ID, status.", _ORG_ARG, ()),
    "get_organization": (
        _get_organization,
        "One organization: details, plan, usage and limits.",
        _ORG_ARG,
        (),
    ),
    "get_bot": (_get_bot, "One bot's settings and readiness.", _BOT_ARGS, ()),
    "list_knowledge": (
        _list_knowledge,
        "A bot's knowledge sources and their ingestion status.",
        _BOT_ARGS,
        (),
    ),
    "list_channels": (
        _list_channels,
        "Connected WhatsApp, Facebook, Instagram and website channels.",
        _ORG_ARG,
        (),
    ),
    "list_automations": (_list_automations, "Comment automations and their state.", _ORG_ARG, ()),
    "list_campaigns": (_list_campaigns, "WhatsApp campaigns and their totals.", _ORG_ARG, ()),
    "get_analytics": (
        _get_analytics,
        "A bot's summary and daily volume. Dates are YYYY-MM-DD.",
        _BOT_ARGS,
        ("from", "to"),
    ),
}


# The area each read tool belongs to; the two directory tools (names and IDs) have none.
_READ_AREAS = {
    "get_organization": "team",
    "get_bot": "bots",
    "list_knowledge": "bots",
    "get_analytics": "bots",
    "list_channels": "channels",
    "list_automations": "channels",
    "list_campaigns": "campaigns",
}


def tools_for(access_level: str, areas: list[str] | None = None) -> list[str]:
    """``write`` sees only the directory: it can name things but not read them."""
    reading = [
        name
        for name in (_DIRECTORY if access_level == "write" else TOOLS)
        if name in _DIRECTORY or _READ_AREAS[name] in (areas or [])
    ]
    acting_names = [
        name
        for name, action in ACTIONS.items()
        if acting.allowed(action, access_level, areas or [])
    ]
    return reading + acting_names


def _tool(name: str) -> types.Tool:
    if name in ACTIONS:
        action = ACTIONS[name]
        note = " Needs a person's approval in Business Mind." if action.approval else ""
        return types.Tool(
            name=name,
            description=action.description + note,
            input_schema=action.schema(),
            annotations=types.ToolAnnotations(read_only_hint=action.reads),
        )
    _handler, description, required, optional = TOOLS[name]
    return types.Tool(
        name=name,
        description=description,
        input_schema={
            "type": "object",
            "properties": {arg: {"type": "string"} for arg in required + optional},
            "required": list(required),
            "additionalProperties": False,
        },
        annotations=types.ToolAnnotations(read_only_hint=True),
    )


def _audit(access: tokens.TokenAccess, tool: str, args: dict[str, Any], result: str) -> None:
    """One row per organization concerned. Never into an organization outside the token."""
    if tool in ACTIONS or "organization_id" in TOOLS.get(tool, (None, "", (), ()))[2]:
        named = str(args.get("organization_id"))
        targets: list[UUID | None] = [t for t in access.tenant_ids if str(t) == named] or [None]
    else:
        targets = list(access.tenant_ids) or [None]
    with contextmanager(get_session)() as db:
        for tenant_id in targets:
            record_audit(
                db,
                action="mcp.tool_call",
                tenant_id=tenant_id,
                actor_user_id=access.user.id,
                target_type="api_token",
                target_id=str(access.token.id),
                metadata={"tool": tool[:64], "result": result},
            )
        db.commit()


def _build_server(app: FastAPI, settings: Settings, access: tokens.TokenAccess) -> Server:
    async def on_list_tools(context: Any, params: Any) -> types.ListToolsResult:
        names = tools_for(access.token.access_level, access.token.areas)
        return types.ListToolsResult(tools=[_tool(n) for n in names])

    async def on_call_tool(
        context: Any, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        name, args = params.name, dict(params.arguments or {})
        result, failed = "ok", False
        try:
            if name not in TOOLS and name not in ACTIONS:
                raise ToolFailed("NOT_FOUND", "Unknown tool.")
            if name not in tools_for(access.token.access_level, access.token.areas):
                raise ToolFailed("FORBIDDEN", "This connection was not given that permission.")
            if name in ACTIONS:
                data = await acting.run(app, settings, access, ACTIONS[name], args)
            else:
                call = _Call(app, access, args)
                if name in _READ_AREAS:
                    await anyio.to_thread.run_sync(
                        _require_area, call.organization(), _READ_AREAS[name]
                    )
                data = await TOOLS[name][0](call)
        except ToolFailed as error:
            result, failed = error.code, True
            data = {"error": {"code": error.code, "message": error.message}}
        except Exception:
            # Still audited below; no exception text reaches the client.
            logger.exception("MCP tool %s failed", name)
            result, failed = "INTERNAL_ERROR", True
            data = {"error": {"code": result, "message": "The request failed."}}
        await anyio.to_thread.run_sync(_audit, access, name, args, result)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(data))], is_error=failed
        )

    return Server("business-mind", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


def _authenticate(settings: Settings, raw: str) -> tokens.TokenAccess:
    with contextmanager(get_session)() as db:
        access = tokens.authenticate(db, settings, raw)
        enforce_or_429(
            db,
            key=f"mcp:{access.token.id}",
            limit=RATE_LIMIT_PER_MINUTE,
            window_seconds=60,
            message="Too many requests for this token. Try again in a minute.",
        )
        db.commit()
        # Keep the loaded values readable after the session closes.
        db.refresh(access.token)
        db.refresh(access.user)
        db.expunge_all()
        return access


def _refusal(settings: Settings, status: int, code: str, message: str) -> Response:
    headers = None
    if status == 401:
        challenge = "Bearer"
        if settings.mcp_oauth_enabled:
            where = oauth.issuer(settings) + "/.well-known/oauth-protected-resource/mcp"
            challenge = f'Bearer resource_metadata="{where}"'
        headers = {"WWW-Authenticate": challenge}
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers)


class McpEndpoint:
    def __init__(self, app: FastAPI) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        settings = self.app.dependency_overrides.get(get_settings, get_settings)()
        request = Request(scope)
        refusal: Response | None = None
        access: tokens.TokenAccess | None = None
        scheme, _, raw = request.headers.get("authorization", "").partition(" ")
        if not settings.mcp_enabled:
            refusal = JSONResponse({"detail": "Not Found"}, 404)
        elif "origin" in request.headers:
            # Command-line clients send none. A browser page has no business here.
            refusal = _refusal(settings, 403, "FORBIDDEN", "Browser requests are not accepted.")
        elif scheme.lower() != "bearer" or not raw.strip():
            refusal = _refusal(settings, 401, "TOKEN_INVALID", "An access token is required.")
        else:
            try:
                access = await anyio.to_thread.run_sync(_authenticate, settings, raw.strip())
            except ApiError as error:
                refusal = _refusal(settings, error.status_code, error.code, error.message)
        if refusal is None and request.method != "POST":
            # Stateless: there is no stream to open with GET and no session to DELETE.
            refusal = JSONResponse({"detail": "Method Not Allowed"}, 405, {"Allow": "POST"})
        if refusal is not None or access is None:
            assert refusal is not None
            await refusal(scope, receive, send)
            return
        # Stateless: a fresh server per request, so nothing is shared between tokens.
        manager = StreamableHTTPSessionManager(
            _build_server(self.app, settings, access),
            stateless=True,
            json_response=True,
            # Origin is refused above and every request needs a token; no Host list to keep.
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        async with manager.run():
            await manager.handle_request(scope, receive, send)


def install_mcp(app: FastAPI) -> None:
    """A plain route: it is not part of the REST API or its schema."""
    app.router.routes.append(Route("/mcp", endpoint=McpEndpoint(app)))
