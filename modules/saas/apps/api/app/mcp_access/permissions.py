"""Whether a person could make an action's request themselves, with the API's own role check."""

from types import SimpleNamespace
from typing import cast
from uuid import UUID

from fastapi import Request
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.permissions import TENANT_ROUTE_ROLES
from app.core.tenancy import get_tenant_context
from app.db.models import User
from app.mcp_access.actions.base import Action


def require_route(
    db: OrmSession, settings: Settings, user_id: UUID, tenant_id: UUID, action: Action
) -> None:
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    key = (action.method, action.route)
    route = SimpleNamespace(
        path=action.route, openapi_extra={"x-minimum-role": TENANT_ROUTE_ROLES[key]}
    )
    request = cast(Request, SimpleNamespace(method=action.method, scope={"route": route}))
    context = get_tenant_context(tenant_id, request, db, user, settings)
    # Organization-wide changes are closed to someone limited to some locations.
    if action.area != "inbox":
        context.require_every_location()
