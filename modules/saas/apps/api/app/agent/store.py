"""Which store connector a tenant uses (design section 6).

The default factory loads the tenant's ``agent_store_connections`` row (status ``active``),
decrypts the credential with AGENT_STORE_ENCRYPTION_KEYS and builds the Shopify or custom
connector. No row, a disabled/error row or missing keys = no store (``None``).

Seams for tests: ``connector_factory`` (replace the whole lookup, e.g. with a FakeStore) and
``http_transport`` (an ``httpx.MockTransport`` used by every connector built here).
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

import httpx
from sqlalchemy.orm import Session as OrmSession

from app.agent.connectors.base import StoreConnector
from app.agent.connectors.custom import CustomStoreConnector, UnsafeStoreUrl
from app.agent.connectors.secrets import StoreKeysMissing, decrypt_credential
from app.agent.connectors.shopify import ShopifyConnector
from app.core.config import Settings
from app.db.models import AgentStoreConnection

# Seam: tests set an httpx.MockTransport here; None = real network (never in tests).
http_transport: httpx.BaseTransport | None = None


def build_connector(
    kind: str, endpoint: str, credential: str, api_version: str | None, settings: Settings
) -> StoreConnector:
    if kind == "shopify":
        return ShopifyConnector(
            endpoint, credential, api_version=api_version, transport=http_transport
        )
    if kind == "custom":
        return CustomStoreConnector(
            endpoint,
            credential,
            transport=http_transport,
            allow_any_port=settings.environment == "test",
        )
    raise ValueError("Unknown store kind.")


def connector_from_row(row: AgentStoreConnection, settings: Settings) -> StoreConnector | None:
    """Build from a row whatever its status (the settings test button uses this)."""
    try:
        credential = decrypt_credential(row.credential_encrypted, settings)
        return build_connector(row.kind, row.endpoint, credential, row.api_version, settings)
    except (StoreKeysMissing, UnsafeStoreUrl, ValueError):
        return None


def _from_database(db: OrmSession, settings: Settings, tenant_id: UUID) -> StoreConnector | None:
    row = db.get(AgentStoreConnection, tenant_id)
    if row is None or row.status != "active":
        return None
    return connector_from_row(row, settings)


# Seam: replaced in tests by a fake store.
connector_factory: Callable[[OrmSession, Settings, UUID], StoreConnector | None] = _from_database


def connector_for(db: OrmSession, settings: Settings, tenant_id: UUID) -> StoreConnector | None:
    return connector_factory(db, settings, tenant_id)
