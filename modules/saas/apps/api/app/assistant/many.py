"""One thin caller to Many for the assistant (W6).

Mirrors ``identity.many_router._call_many`` but takes the HTTP method explicitly, because the
assistant reads (GET) from inside a POST request. The Many token is the signed-in person's own
(never a service identity), the workspace id comes from the tenant row, and the path is built
here from a fixed set of shapes, with ids validated as UUIDs. It is the only way the assistant
reaches Many, and it can only list automations and turn one on or off.

With META_NATIVE_ENABLED on (D4a), Facebook and Instagram comment automations are read and
turned on or off natively (`app.meta.automations`), with the same rules as the automations
API; only WhatsApp campaigns still go to Many.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session as OrmSession

from app.auth.security import hash_token
from app.core.config import Settings
from app.core.errors import ApiError
from app.db.models import Tenant, User
from app.identity import many_proxy
from app.meta.automations import service as automation_service

# Platforms whose automations are native comment automations once META_NATIVE_ENABLED is on.
NATIVE_PLATFORMS = frozenset({"facebook", "instagram"})

# (platform, action) -> (method, path template, body). The only writes the assistant can make.
_TOGGLES: dict[tuple[str, str], tuple[str, str, dict[str, str] | None]] = {
    ("instagram", "turn_on"): ("POST", "org-channels/automations/instagram/{id}/activate", None),
    ("instagram", "turn_off"): ("POST", "org-channels/automations/instagram/{id}/pause", None),
    ("facebook", "turn_on"): ("PATCH", "facebook/campaigns/{id}", {"status": "active"}),
    ("facebook", "turn_off"): ("PATCH", "facebook/campaigns/{id}", {"status": "paused"}),
    ("whatsapp", "turn_on"): ("POST", "whatsapp/campaigns/{id}/resume", None),
    ("whatsapp", "turn_off"): ("POST", "whatsapp/campaigns/{id}/pause", None),
}
# Permission the matching Many allowlist route requires (kept equal to identity/many_routes.py).
PERMISSION_FOR = {
    "instagram": "campaigns.manage",
    "facebook": "campaigns.manage",
    "whatsapp": "campaigns.run",
}


def _call(
    db: OrmSession,
    settings: Settings,
    *,
    user: User,
    tenant: Tenant,
    fingerprint: str,
    session_token: str | None,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> many_proxy.ManyResponse:
    if tenant.many_workspace_id is None:
        raise ApiError(409, "ASSISTANT_NOT_READY", "Channels are not set up for this workspace.")
    raw = json.dumps(body).encode() if body is not None else None
    headers = {"content-type": "application/json"} if raw else {}
    session_hash = hash_token(session_token) if session_token else None
    for attempt in (1, 2):
        try:
            token = many_proxy.many_token(
                db,
                settings,
                user,
                org_id=tenant.id,
                staff=False,
                fingerprint=fingerprint,
                session_token_hash=session_hash,
            )
            result = many_proxy.forward(
                settings,
                token=token,
                workspace_id=tenant.many_workspace_id,
                method=method,
                path=path,
                query="",
                request_headers=headers,
                body=raw,
            )
        except many_proxy.ManyUnavailable as exc:
            raise many_proxy.unavailable() from exc
        if result.status == 401 and attempt == 1:
            many_proxy.drop_token(
                many_proxy.token_key(user, org_id=tenant.id, staff=False, fingerprint=fingerprint)
            )
            continue
        if result.status == 401:
            raise many_proxy.unavailable()
        return result
    raise many_proxy.unavailable()  # pragma: no cover


def automations_available(settings: Settings, tenant: Tenant) -> bool:
    """Whether the assistant can reach automations: natively (D4a, META_NATIVE_ENABLED on) or
    through the tenant's Many workspace."""
    return settings.meta_native_enabled or tenant.many_workspace_id is not None


def _native_rows(db: OrmSession, tenant: Tenant) -> list[dict[str, Any]]:
    """Comment automations (Facebook and Instagram) from the native tables, in the shape the
    Many listing has (id, platform, name, enabled, sent, failed)."""
    return [
        {
            "id": str(row.id),
            "platform": row.platform,
            "name": row.name,
            "enabled": row.status == "active",
            "sent": row.successful_sends,
            "failed": row.failed_sends,
        }
        for row in automation_service.tenant_automations(db, tenant.id)
    ]


def list_automations(
    db: OrmSession,
    settings: Settings,
    *,
    user: User,
    tenant: Tenant,
    fingerprint: str,
    session_token: str | None,
) -> list[dict[str, Any]]:
    if settings.meta_native_enabled:
        # Comment automations are native; WhatsApp campaigns still come from Many when the
        # workspace has one.
        rows = _native_rows(db, tenant)
        if tenant.many_workspace_id is not None:
            many_rows = _many_automations(
                db,
                settings,
                user=user,
                tenant=tenant,
                fingerprint=fingerprint,
                session_token=session_token,
            )
            rows += [
                r for r in many_rows if isinstance(r, dict) and r.get("platform") == "whatsapp"
            ]
        return rows
    return _many_automations(
        db,
        settings,
        user=user,
        tenant=tenant,
        fingerprint=fingerprint,
        session_token=session_token,
    )


def _many_automations(
    db: OrmSession,
    settings: Settings,
    *,
    user: User,
    tenant: Tenant,
    fingerprint: str,
    session_token: str | None,
) -> list[dict[str, Any]]:
    result = _call(
        db,
        settings,
        user=user,
        tenant=tenant,
        fingerprint=fingerprint,
        session_token=session_token,
        method="GET",
        path="org-channels/automations",
        body=None,
    )
    if result.status != 200:
        raise many_proxy.unavailable()
    try:
        rows = json.loads(result.body)
    except ValueError as exc:
        raise many_proxy.unavailable() from exc
    return rows if isinstance(rows, list) else []


def toggle(
    db: OrmSession,
    settings: Settings,
    *,
    user: User,
    tenant: Tenant,
    fingerprint: str,
    session_token: str | None,
    platform: str,
    action: str,
    automation_id: UUID,
) -> None:
    if settings.meta_native_enabled and platform in NATIVE_PLATFORMS:
        _toggle_native(db, user=user, tenant=tenant, action=action, automation_id=automation_id)
        return
    method, template, body = _TOGGLES[(platform, action)]
    result = _call(
        db,
        settings,
        user=user,
        tenant=tenant,
        fingerprint=fingerprint,
        session_token=session_token,
        method=method,
        path=template.format(id=str(automation_id)),
        body=body,
    )
    if result.status == 404:
        raise ApiError(404, "NOT_FOUND", "That automation no longer exists.")
    if result.status >= 400:
        raise ApiError(409, "ASSISTANT_APPLY_FAILED", "The change could not be applied.")


def _toggle_native(
    db: OrmSession, *, user: User, tenant: Tenant, action: str, automation_id: UUID
) -> None:
    """Turn a native comment automation on or off (same rules as the automations API; the
    confirm route commits)."""
    found = automation_service.campaign_with_account(db, tenant.id, automation_id, lock=True)
    if found is None:
        raise ApiError(404, "NOT_FOUND", "That automation no longer exists.")
    campaign, account = found
    automation_service.change_status(
        db,
        campaign,
        account,
        "active" if action == "turn_on" else "paused",
        actor_user_id=user.id,
        via="assistant",
    )
