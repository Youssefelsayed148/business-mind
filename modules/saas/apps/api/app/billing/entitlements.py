"""Entitlement keys per plan and the one server-side check (Phase B1, B3).

What a plan *unlocks* lives here; how much it allows lives in ``app/quotas`` (limits), and
whether the organization is paid up lives on ``tenants.lifecycle_state``. The three stay
separate so a provider (owner decision D1) and the free-plan rules (D2) can be set later
without a redesign.

Everything is PLACEHOLDER and inert: while ENTITLEMENTS_ENFORCED is off (the default)
``require_entitlement`` returns at once and every gated route behaves exactly as before.
"""

from typing import Any, Final

from fastapi import Depends

from app.billing.lifecycle import LOCKED_STATES
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import Tenant
from app.quotas.plans import PLAN_LABELS

# Entitlement keys and the label the web shows for each (neutral wording, no prices).
ENTITLEMENT_KEYS: Final[dict[str, str]] = {
    "channels_meta": "Connect WhatsApp and Facebook",
    "data_export": "Export organization data and contacts",
    "followups": "Scheduled follow-ups",
}

# PLACEHOLDER per-plan entitlements (owner decision D2 open). Keyed by ``tenants.plan_label``.
PLACEHOLDER_PLAN_ENTITLEMENTS: Final[dict[str, frozenset[str]]] = {
    "free": frozenset(),
    "starter": frozenset({"channels_meta", "data_export"}),
    "pro": frozenset({"channels_meta", "data_export", "followups"}),
    "business": frozenset({"channels_meta", "data_export", "followups"}),
}
assert set(PLACEHOLDER_PLAN_ENTITLEMENTS) == set(PLAN_LABELS)
assert all(keys <= set(ENTITLEMENT_KEYS) for keys in PLACEHOLDER_PLAN_ENTITLEMENTS.values())

# The reviewed list of gated routes (B3). tests/test_pb_flag_off.py proves the app gates exactly
# these and that, with the flag off, each answers as it did before.
GATED_ROUTES: Final[dict[tuple[str, str], str]] = {
    ("GET", "/api/v1/tenants/{tenant_id}/meta/whatsapp/connect/start"): "channels_meta",
    ("POST", "/api/v1/tenants/{tenant_id}/meta/whatsapp/connect/callback"): "channels_meta",
    ("GET", "/api/v1/tenants/{tenant_id}/meta/facebook/connect/start"): "channels_meta",
    ("POST", "/api/v1/tenants/{tenant_id}/meta/facebook/connect/callback"): "channels_meta",
    ("GET", "/api/v1/tenants/{tenant_id}/meta/instagram/connect/start"): "channels_meta",
    ("POST", "/api/v1/tenants/{tenant_id}/meta/instagram/connect/callback"): "channels_meta",
    ("GET", "/api/v1/tenants/{tenant_id}/data/export"): "data_export",
    ("GET", "/api/v1/tenants/{tenant_id}/contacts/export.csv"): "data_export",
    ("POST", "/api/v1/tenants/{tenant_id}/follow-ups"): "followups",
}


def entitlements_for(plan_label: str) -> frozenset[str]:
    """The keys a plan unlocks; an unknown label unlocks nothing."""
    return PLACEHOLDER_PLAN_ENTITLEMENTS.get(plan_label, frozenset())


def require_entitlement(
    tenant: Tenant, key: str, *, settings: Settings, is_staff: bool = False
) -> None:
    """Refuse unless ``tenant`` may use ``key``. A no-op while ENTITLEMENTS_ENFORCED is off.

    Platform staff are never refused (support work in a locked organization). A locked
    lifecycle state answers 402 PAYMENT_REQUIRED before the plan is looked at; a plan without
    the key answers 403 PLAN_LOCKED.
    """
    if key not in ENTITLEMENT_KEYS:
        raise ApiError(500, "INTERNAL_ERROR", "Unknown entitlement referenced.")
    if not settings.entitlements_enforced or is_staff:
        return
    if tenant.lifecycle_state in LOCKED_STATES:
        raise ApiError(
            402,
            "PAYMENT_REQUIRED",
            "This organization needs a payment before this feature can be used.",
            details={"lifecycle_state": tenant.lifecycle_state, "entitlement": key},
        )
    if key not in entitlements_for(tenant.plan_label):
        raise ApiError(
            403,
            "PLAN_LOCKED",
            "This feature is not included in the organization's plan.",
            details={"entitlement": key, "plan_label": tenant.plan_label},
        )


def requires_entitlement(key: str) -> Any:
    """FastAPI dependency form: ``dependencies=[requires_entitlement("data_export")]``.

    It resolves the same (cached) tenant context as the route, so authentication and the
    tenant 404 come first and anonymous callers still get 401.
    """
    if key not in ENTITLEMENT_KEYS:
        raise ValueError(f"Unknown entitlement key: {key}")

    def check_entitlement(context: TenantContextDep) -> None:
        _check(context, key)

    check_entitlement.entitlement_key = key  # type: ignore[attr-defined]
    return Depends(check_entitlement)


def _check(context: TenantContext, key: str) -> None:
    require_entitlement(
        context.tenant,
        key,
        settings=context.settings or get_settings(),
        is_staff=bool(context.user.is_platform_staff),
    )


def entitlement_status(tenant: Tenant) -> dict[str, Any]:
    """What the web needs to decide which lock states to show (enforcement on only)."""
    unlocked = entitlements_for(tenant.plan_label)
    return {
        "enforced": True,
        "placeholder": True,
        "plan_label": tenant.plan_label,
        "lifecycle_state": tenant.lifecycle_state,
        "locked": tenant.lifecycle_state in LOCKED_STATES,
        "entitlements": {key: key in unlocked for key in ENTITLEMENT_KEYS},
        "labels": dict(ENTITLEMENT_KEYS),
        "plans": {label: sorted(keys) for label, keys in PLACEHOLDER_PLAN_ENTITLEMENTS.items()},
    }
