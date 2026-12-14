"""The assistant's automation reads and on/off switch (W6, native since D4a).

Facebook and Instagram comment automations are read and turned on or off natively
(``app.meta.automations``), with the same rules as the automations API.

D8 (switch-off): this module used to call Many through the server-side proxy (``many.py``);
that path is removed with Many. WhatsApp campaigns are not offered by the assistant any more:
the native WhatsApp campaign API has no assistant toggle yet (listed in
docs/cutover/D8-SWITCH-OFF.md).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.core.errors import ApiError
from app.db.models import Tenant, User
from app.meta.automations import service as automation_service

# Platforms whose automations the assistant can list and switch.
NATIVE_PLATFORMS = frozenset({"facebook", "instagram"})
# Organization permission needed to switch an automation of each platform.
PERMISSION_FOR = {
    "instagram": "campaigns.manage",
    "facebook": "campaigns.manage",
}


def automations_available(settings: Settings, tenant: Tenant) -> bool:
    """Whether the assistant can reach automations (the native engine is on)."""
    del tenant
    return settings.meta_native_enabled


def _native_rows(db: OrmSession, tenant: Tenant) -> list[dict[str, Any]]:
    """Comment automations (Facebook and Instagram) from the native tables: id, platform,
    name, enabled, sent, failed."""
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
    del user, fingerprint, session_token
    if not settings.meta_native_enabled:
        return []
    return _native_rows(db, tenant)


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
    del fingerprint, session_token
    if not settings.meta_native_enabled or platform not in NATIVE_PLATFORMS:
        raise ApiError(404, "NOT_FOUND", "That automation no longer exists.")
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
