"""Staff routes for the customer link (Phase 5A). All answer 404 while the flag is off.

Staff only. The routes return states, counts and ids, never a raw external id.

D8 (switch-off): the Many sync (``POST customer-links/sync``) and the Many channel claims
(``many-channel-claims``) are removed with Many. The ``customer_links`` rows the sync wrote
stay readable (historic data); ``many_channel_claims`` is kept in the database, unused.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.db.models import CustomerLink, Tenant
from app.db.session import get_session
from app.linking import audit_view
from app.platform.staff import PlatformStaffDep

router = APIRouter(prefix="/api/v1/platform/tenants/{tenant_id}", tags=["customer-links"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]


def _flag(settings: CurrentSettings) -> None:
    if not settings.data_unification_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


FlagOn = Annotated[None, Depends(_flag)]


def _tenant(db: OrmSession, tenant_id: UUID) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active":
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return tenant


class LinkOut(BaseModel):
    id: UUID
    platform: str
    many_channel_id: str
    state: str
    source: str
    contact_id: UUID | None
    many_lead_id: str | None


@router.get("/customer-links")
def list_links(
    tenant_id: UUID,
    _staff: PlatformStaffDep,
    db: DbSession,
    _flag_on: FlagOn,
    state: Annotated[str | None, Query(max_length=20)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, object]:
    _tenant(db, tenant_id)
    where = [CustomerLink.tenant_id == tenant_id]
    if state:
        where.append(CustomerLink.state == state)
    total = db.scalar(select(func.count()).select_from(CustomerLink).where(*where)) or 0
    rows = db.scalars(
        select(CustomerLink)
        .where(*where)
        .order_by(CustomerLink.created_at, CustomerLink.id)
        .limit(limit)
        .offset(offset)
    )
    return {
        "total": total,
        "items": [
            LinkOut(
                id=r.id,
                platform=r.platform,
                many_channel_id=r.many_channel_id,
                state=r.state,
                source=r.source,
                contact_id=r.contact_id,
                many_lead_id=r.many_lead_id,
            ).model_dump(mode="json")
            for r in rows
        ],
    }


audit_router = APIRouter(prefix="/api/v1/platform", tags=["customer-links"])


@audit_router.get("/combined-audit")
def combined_audit(
    staff: PlatformStaffDep,
    db: DbSession,
    settings: CurrentSettings,
    _flag_on: FlagOn,
    tenant_id: Annotated[UUID | None, Query()] = None,
    source: Annotated[Literal["all", "saas", "many"], Query()] = "all",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, object]:
    if tenant_id is not None:
        _tenant(db, tenant_id)
    del settings, staff
    return audit_view.combined(db, tenant_id=tenant_id, source=source, limit=limit)
