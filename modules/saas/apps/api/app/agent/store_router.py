"""Store connection API, mounted at ``/api/v1/agent/{tenant_id}/store`` (flag off = 404).

* GET: ``channels.read``. Shows kind, endpoint, status, last error code. Never the credential.
* PUT: ``channels.connect``. Validates the shop domain or custom URL (SSRF rules), encrypts the
  credential (409 STORE_KEYS_MISSING without keys) and audits ``agent.store_connected``.
* DELETE: ``channels.disconnect``; audits ``agent.store_disconnected``.
* POST /test: ``channels.connect``; one ``search_products("", limit=1)`` call, answers ok or an
  error code only (never the store's body).
Writes need CSRF. The credential is never logged, returned or put in the audit.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.agent import store
from app.agent.connectors.base import StoreError
from app.agent.connectors.custom import UnsafeStoreUrl, validate_store_url
from app.agent.connectors.secrets import encrypt_credential
from app.agent.connectors.shopify import API_VERSION, valid_shop_domain
from app.agent.router import CsrfOk, CurrentSettings, CurrentUser, DbSession, gate
from app.core.audit import record_audit
from app.core.errors import ApiError
from app.db.models import AgentStoreConnection

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


class StoreBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["shopify", "custom"]
    endpoint: str = Field(min_length=4, max_length=500)
    credential: str = Field(min_length=8, max_length=4096, repr=False)
    api_version: str | None = Field(default=None, max_length=20)


def _out(row: AgentStoreConnection | None) -> dict[str, Any]:
    if row is None:
        return {"connected": False}
    return {
        "connected": True,
        "kind": row.kind,
        "endpoint": row.endpoint,
        "api_version": row.api_version,
        "status": row.status,
        "last_error_code": row.last_error_code,
        "updated_at": row.updated_at.isoformat(),
    }


def _invalid(message: str) -> ApiError:
    return ApiError(422, "VALIDATION_ERROR", message)


@router.get("/{tenant_id}/store")
def get_store(
    tenant_id: UUID, db: DbSession, settings: CurrentSettings, user: CurrentUser
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "channels.read")
    return _out(db.get(AgentStoreConnection, tenant.id))


@router.put("/{tenant_id}/store")
def put_store(
    tenant_id: UUID,
    body: StoreBody,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "channels.connect")
    api_version: str | None = None
    if body.kind == "shopify":
        endpoint = body.endpoint.strip().lower()
        if not valid_shop_domain(endpoint):
            raise _invalid("Use the shop's myshopify.com domain, e.g. name.myshopify.com.")
        if body.api_version is not None:
            if not API_VERSION.fullmatch(body.api_version):
                raise _invalid("Invalid Shopify API version.")
            api_version = body.api_version
    else:
        if body.api_version is not None:
            raise _invalid("api_version is only for Shopify.")
        if len(body.credential) < 32:
            raise _invalid("The signing key must be at least 32 characters.")
        try:
            endpoint = validate_store_url(
                body.endpoint.strip(), allow_any_port=settings.environment == "test"
            )
        except UnsafeStoreUrl:
            raise ApiError(
                422, "STORE_URL_REFUSED", "The store URL must be a public https address."
            ) from None
    ciphertext = encrypt_credential(body.credential, settings)
    now = datetime.now(UTC)
    row = db.get(AgentStoreConnection, tenant.id)
    replaced = row is not None
    if row is None:
        row = AgentStoreConnection(tenant_id=tenant.id, created_by=user.id, created_at=now)
        db.add(row)
    row.kind = body.kind
    row.endpoint = endpoint
    row.credential_encrypted = ciphertext
    row.api_version = api_version
    row.status = "active"
    row.last_error_code = None
    row.updated_by = user.id
    row.updated_at = now
    record_audit(
        db,
        action="agent.store_connected",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="agent_store_connection",
        target_id=str(tenant.id),
        metadata={"kind": body.kind, "endpoint": endpoint, "replaced": replaced},
    )
    db.commit()
    return _out(row)


@router.delete("/{tenant_id}/store")
def delete_store(
    tenant_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "channels.disconnect")
    row = db.get(AgentStoreConnection, tenant.id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    kind, endpoint = row.kind, row.endpoint
    db.delete(row)
    record_audit(
        db,
        action="agent.store_disconnected",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="agent_store_connection",
        target_id=str(tenant.id),
        metadata={"kind": kind, "endpoint": endpoint},
    )
    db.commit()
    return {"connected": False}


@router.post("/{tenant_id}/store/test")
def test_store(
    tenant_id: UUID,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    tenant, _ = gate(db, settings, user, tenant_id, "channels.connect")
    row = db.get(AgentStoreConnection, tenant.id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    connector = store.connector_from_row(row, settings)
    if connector is None:
        code: str | None = "STORE_KEYS_MISSING"
    else:
        try:
            connector.search_products("", limit=1)
            code = None
        except StoreError as exc:
            code = exc.code
    if code is None:
        row.last_error_code = None
        if row.status == "error":
            row.status = "active"
    else:
        row.last_error_code = code
        if code == "AUTH" and row.status == "active":
            row.status = "error"
    row.updated_at = datetime.now(UTC)
    record_audit(
        db,
        action="agent.store_tested",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        target_type="agent_store_connection",
        target_id=str(tenant.id),
        metadata={"ok": code is None, "code": code},
    )
    db.commit()
    return {"ok": code is None, "code": code}
