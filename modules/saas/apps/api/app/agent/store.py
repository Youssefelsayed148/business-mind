"""Which store connector a tenant uses. Phase 1: none (tests install one through the seam)."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session as OrmSession

from app.agent.connectors.base import StoreConnector
from app.core.config import Settings


def _none(db: OrmSession, settings: Settings, tenant_id: UUID) -> StoreConnector | None:
    return None


# Seam: replaced in tests by a fake store; replaced in phase 2 by stored connections.
connector_factory: Callable[[OrmSession, Settings, UUID], StoreConnector | None] = _none


def connector_for(db: OrmSession, settings: Settings, tenant_id: UUID) -> StoreConnector | None:
    return connector_factory(db, settings, tenant_id)
