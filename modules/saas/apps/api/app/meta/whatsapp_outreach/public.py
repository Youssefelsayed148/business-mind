"""Public opt-in endpoint for the signed opt-in link (Many `public_opt_in`, served by
Business Mind). No login: the signed token is the capability.

The answer is the same for a new and a known number and contains no personal data; a bad,
expired or revoked token answers 404. Limits (Many's defaults): 10 requests per IP and 100
per account per hour, Postgres-backed. The number is recorded as `opt_in_unverified`:
consent becomes active only when the customer sends the prepared keyword on WhatsApp.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import client_ip, rate_limit
from app.db.models import ChannelConnection, MetaChannelAccount
from app.db.session import get_session
from app.meta.graph import mask_wa_id, normalize_wa_id
from app.meta.whatsapp.consent import record_consent_event
from app.meta.whatsapp_outreach import opt_in, qr_service
from app.meta.whatsapp_outreach.consent_service import explicit_wa_id, get_or_create

logger = logging.getLogger(__name__)

router = APIRouter(tags=["meta-whatsapp-opt-in"])
DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
OPT_IN_PATH = "/api/meta/whatsapp/opt-in/{token}"
IP_LIMIT = 10
ACCOUNT_LIMIT = 100
WINDOW_SECONDS = 3600
INVALID = "This opt-in link is not valid any more."


class PublicOptInIn(BaseModel):
    phone: str = Field(min_length=1, max_length=32)


class PublicOptInOut(BaseModel):
    accepted: bool
    message: str
    click_to_chat_url: str | None


def _limited(db: OrmSession, key: str, limit: int) -> bool:
    count, _ = rate_limit(db, key=key, limit=limit, window_seconds=WINDOW_SECONDS)
    db.commit()
    return count > limit


@router.post(OPT_IN_PATH, response_model=PublicOptInOut, status_code=status.HTTP_202_ACCEPTED)
def public_whatsapp_opt_in(
    token: str,
    payload: PublicOptInIn,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
) -> PublicOptInOut:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")
    ip = client_ip(request)
    ip_hash = opt_in.hash_ip(settings, ip)
    # Counted before the token check so token guessing is limited too.
    if _limited(db, f"meta-whatsapp:public-opt-in:ip:{ip_hash}", IP_LIMIT):
        raise ApiError(429, "RATE_LIMITED", "Too many opt-in requests. Please try again later.")
    parsed = opt_in.parse(token)
    if parsed is None:
        raise ApiError(404, "NOT_FOUND", INVALID)
    account = db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.id == parsed.account_id,
            MetaChannelAccount.platform == "whatsapp",
            MetaChannelAccount.status == "connected",
        )
    )
    try:
        valid = account is not None and opt_in.verify(
            settings,
            parsed,
            tenant_id=account.tenant_id,
            salt=(account.settings or {}).get("opt_in_link_salt"),
        )
    except opt_in.OptInLinkUnavailable:
        valid = False
    if account is None or not valid:
        raise ApiError(404, "NOT_FOUND", INVALID)
    connection = db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
            ChannelConnection.status == "active",
        )
    )
    if connection is None:
        raise ApiError(404, "NOT_FOUND", INVALID)
    keywords = qr_service.configured_opt_in_keywords(dict(account.settings or {}))
    if not keywords:
        raise ApiError(
            409,
            "OPT_IN_KEYWORD_REQUIRED",
            "This opt-in link is disabled until the business configures an opt-in keyword.",
        )
    if _limited(db, f"meta-whatsapp:public-opt-in:account:{account.id}", ACCOUNT_LIMIT):
        raise ApiError(429, "RATE_LIMITED", "Too many opt-in requests. Please try again later.")
    wa_id = explicit_wa_id(payload.phone)
    if wa_id is None:
        raise ApiError(
            422, "PHONE_INVALID", "Enter the number in international format, starting with +."
        )
    row, _ = get_or_create(db, connection, wa_id)
    record_consent_event(
        db,
        row,
        event_type="opt_in_unverified",
        source="web_form",
        evidence={
            "ip_sha256": ip_hash,
            "user_agent": (request.headers.get("user-agent") or "")[:300],
            "request_path": "/api/meta/whatsapp/opt-in/{token}",
            "submitted_at": datetime.now(UTC).isoformat(),
            "account_id": str(account.id),
            "token_expires_at": parsed.expires_at,
        },
    )
    db.commit()
    logger.info(
        "WhatsApp public opt-in recorded",
        extra={"account_id": str(account.id), "sender_wa_id": mask_wa_id(wa_id)},
    )
    business = normalize_wa_id((account.settings or {}).get("display_phone_number"))
    click_url = f"https://wa.me/{business}?text={quote(keywords[0])}" if business else None
    # Identical response for a new or an already-known number.
    return PublicOptInOut(
        accepted=True,
        message="Open WhatsApp and send the prepared message to confirm opt-in.",
        click_to_chat_url=click_url,
    )
