"""`GET/POST /api/meta/webhook` (ported from Many `api/routes_webhooks.py`, logic only).

GET answers Meta's subscription handshake (constant-time verify-token compare). POST counts the
caller's IP, reads the raw body under a size cap, checks `X-Hub-Signature-256` against every
configured app secret, then only stores, dedupes and enqueues; processing happens in the
`meta_webhook_process` job. Once a delivery is stored the answer is 200, whatever happens
later. With META_NATIVE_ENABLED off both methods answer exactly like an unknown route.
Nothing here logs secrets, tokens, bodies or phone numbers.
"""

import hashlib
import json
import logging
import secrets
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
from app.core.ratelimit import client_ip, rate_limit
from app.db.session import get_session
from app.meta.webhooks.signature import app_secrets, verify_any
from app.meta.webhooks.storage import store_delivery

logger = logging.getLogger(__name__)
router = APIRouter(tags=["meta-webhooks"])
DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]

WEBHOOK_PATH = "/api/meta/webhook"
MAX_BODY_BYTES = 1024 * 1024
# Many: WEBHOOK_IP_LIMIT=300 per WEBHOOK_IP_WINDOW_SECONDS=60.
IP_LIMIT = 300
IP_WINDOW_SECONDS = 60
MAX_CHALLENGE_LENGTH = 256


class _BodyTooLarge(Exception):
    pass


def _require_enabled(settings: Settings) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


def _refused(reason: str) -> Response:
    # The reason is an internal enum only.
    logger.info("Meta webhook refused (%s)", reason)
    return JSONResponse(
        status_code=403, content={"error": {"code": "FORBIDDEN", "message": "Forbidden."}}
    )


@router.get(WEBHOOK_PATH)
def verify_subscription(request: Request, settings: CurrentSettings) -> Response:
    _require_enabled(settings)
    params = request.query_params
    mode = params.get("hub.mode", "")
    token = params.get("hub.verify_token", "")
    challenge = params.get("hub.challenge", "")
    expected = settings.meta_webhook_verify_token
    if (
        mode == "subscribe"
        and expected is not None
        and expected.get_secret_value()
        and challenge
        and len(challenge) <= MAX_CHALLENGE_LENGTH
        and secrets.compare_digest(
            token.encode("utf-8"), expected.get_secret_value().encode("utf-8")
        )
    ):
        return PlainTextResponse(content=challenge, status_code=200)
    return _refused("verify_token")


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared:
        try:
            if int(declared) > MAX_BODY_BYTES:
                raise _BodyTooLarge
        except ValueError:
            raise _BodyTooLarge from None
    parts: list[bytes] = []
    size = 0
    async for part in request.stream():
        size += len(part)
        if size > MAX_BODY_BYTES:
            raise _BodyTooLarge
        parts.append(part)
    return b"".join(parts)


def _count_ip(db: OrmSession, ip: str) -> bool:
    """True when the caller is over the per-IP limit. The IP is stored hashed."""
    digest = hashlib.sha256(ip.encode("utf-8")).hexdigest()[:32]
    count, _remaining = rate_limit(
        db, key=f"meta-webhook:ip:{digest}", limit=IP_LIMIT, window_seconds=IP_WINDOW_SECONDS
    )
    db.commit()
    return count > IP_LIMIT


@router.post(WEBHOOK_PATH)
async def receive_delivery(request: Request, db: DbSession, settings: CurrentSettings) -> Response:
    _require_enabled(settings)
    if await run_in_threadpool(_count_ip, db, client_ip(request)):
        retry_after = max(1, IP_WINDOW_SECONDS - int(time.time()) % IP_WINDOW_SECONDS)
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={"error": {"code": "RATE_LIMITED", "message": "Too many webhook requests."}},
        )
    try:
        raw = await _read_body(request)
    except _BodyTooLarge:
        logger.info("Meta webhook refused (body_too_large)")
        return JSONResponse(
            status_code=413,
            content={"error": {"code": "PAYLOAD_TOO_LARGE", "message": "Body too large."}},
        )
    configured = app_secrets(settings.meta_app_secrets)
    if not configured:
        return _refused("no_app_secret_configured")
    if not verify_any(raw, request.headers.get("x-hub-signature-256"), configured):
        return _refused("signature")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = None
    if not isinstance(payload, dict):
        logger.info("Meta webhook refused (body_not_a_json_object)")
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "VALIDATION_ERROR", "message": "Invalid body."}},
        )
    result = await run_in_threadpool(store_delivery, db, settings, payload, raw)
    return JSONResponse(status_code=200, content={"status": result.status})
