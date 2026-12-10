"""Client list of native Meta accounts: GET /api/v1/tenants/{tenant_id}/meta/accounts.

Every member of the organization may read it (the Channels page is visible to all roles).
Tokens, credentials and Many fields are never part of the answer. 404 while the native
engine is off, exactly like an unknown route.
"""

from datetime import datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
from app.core.tenancy import TenantContextDep
from app.db.models import ChannelConnection, MetaChannelAccount
from app.identity.locations import location_filter

router = APIRouter()

MetaPlatform = Literal["whatsapp", "facebook", "instagram"]
MetaAccountStatus = Literal["connected", "needs_reauth", "disconnected"]


class MetaAccountOut(BaseModel):
    id: str
    platform: MetaPlatform
    external_id: str
    display_name: str
    status: MetaAccountStatus
    settings: dict[str, Any]
    created_at: datetime


class MetaAccountListOut(BaseModel):
    accounts: list[MetaAccountOut]


def require_meta_native(settings: Annotated[Settings, Depends(get_settings)]) -> Settings:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404)
    return settings


MetaNativeSettings = Annotated[Settings, Depends(require_meta_native)]


@router.get("/api/v1/tenants/{tenant_id}/meta/accounts", response_model=MetaAccountListOut)
def list_meta_accounts(
    _settings: MetaNativeSettings, context: TenantContextDep
) -> MetaAccountListOut:
    rows = context.db.scalars(
        select(MetaChannelAccount)
        .join(
            ChannelConnection,
            (ChannelConnection.id == MetaChannelAccount.connection_id)
            & (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id),
        )
        .where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            MetaChannelAccount.status != "disconnected",
            location_filter(ChannelConnection.location_id, context.location_ids),
        )
        .order_by(MetaChannelAccount.created_at, MetaChannelAccount.id)
    )
    return MetaAccountListOut(
        accounts=[
            MetaAccountOut(
                id=str(row.id),
                platform=cast(MetaPlatform, row.platform),
                external_id=row.external_id,
                display_name=row.display_name,
                status=cast(MetaAccountStatus, row.status),
                settings=dict(row.settings),
                created_at=row.created_at,
            )
            for row in rows
        ]
    )
