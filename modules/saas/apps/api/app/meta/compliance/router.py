"""Public Meta compliance callbacks on the API host (D4c, ported from Many
`api/routes_meta_compliance.py`).

- `POST /api/meta/compliance/deauthorize`   (Meta "Deauthorize callback URL")
- `POST /api/meta/compliance/data-deletion` (Meta "Data deletion request URL"), answers
  `{url, confirmation_code}`
- `GET  /api/meta/compliance/status/{code}` an opaque receipt page, no personal data

No session or CSRF: Meta's `signed_request` is the only authentication. With META_NATIVE_ENABLED
off every path answers exactly like an unknown route.
"""

import re
from typing import Annotated
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.db.session import get_session
from app.meta.compliance.models import MetaComplianceRequest
from app.meta.compliance.service import CallbackKind, receive_callback
from app.meta.compliance.signed_request import MAX_SIGNED_REQUEST, InvalidSignedRequest

router = APIRouter(prefix="/api/meta/compliance", tags=["meta-compliance"])
DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
}
_CODE = re.compile(r"[A-Za-z0-9_-]{43}")


def _native_enabled(settings: CurrentSettings) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


NativeOn = Annotated[None, Depends(_native_enabled)]


def _invalid() -> ApiError:
    # One answer for every refusal: no oracle on which check failed or whose id it was.
    return ApiError(403, "INVALID_CALLBACK", "Invalid callback.")


async def _signed_form(request: Request) -> str:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        raise _invalid()
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_SIGNED_REQUEST + 128:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "Callback too large.")
        body.extend(chunk)
    try:
        data = parse_qs(body.decode("ascii"), strict_parsing=True, max_num_fields=4)
    except (ValueError, UnicodeError):
        raise _invalid() from None
    values = data.get("signed_request", [])
    if set(data) != {"signed_request"} or len(values) != 1 or not values[0]:
        raise _invalid()
    return values[0]


def _status_base(settings: Settings) -> str:
    base = settings.meta_public_base_url.strip().rstrip("/")
    parts = urlsplit(base)
    if (
        not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.scheme not in ("http", "https")
        or (settings.environment == "production" and parts.scheme != "https")
    ):
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Callback service unavailable.")
    return base


def _receive(db: OrmSession, settings: Settings, kind: CallbackKind, value: str) -> str:
    try:
        row = receive_callback(db, settings, kind=kind, signed_request=value)
        code = row.confirmation_code
        db.commit()
    except InvalidSignedRequest:
        db.rollback()
        raise _invalid() from None
    return code


@router.post("/deauthorize")
async def deauthorize(
    _on: NativeOn, request: Request, db: DbSession, settings: CurrentSettings
) -> JSONResponse:
    value = await _signed_form(request)
    await run_in_threadpool(_receive, db, settings, "deauthorize", value)
    return JSONResponse({"status": "received"}, headers=_HEADERS)


@router.post("/data-deletion")
async def data_deletion(
    _on: NativeOn, request: Request, db: DbSession, settings: CurrentSettings
) -> JSONResponse:
    base = _status_base(settings)
    value = await _signed_form(request)
    code = await run_in_threadpool(_receive, db, settings, "deletion", value)
    return JSONResponse(
        {"url": f"{base}/api/meta/compliance/status/{code}", "confirmation_code": code},
        headers=_HEADERS,
    )


_PAGE = (
    "<!doctype html><html lang='en'><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width'><title>Deletion request</title>"
    "<main><h1>{title}</h1><p>{text}</p></main></html>"
)


@router.get("/status/{code}", response_class=HTMLResponse)
def deletion_status(_on: NativeOn, code: str, db: DbSession) -> HTMLResponse:
    row = None
    if _CODE.fullmatch(code):
        row = db.scalar(
            select(MetaComplianceRequest).where(
                MetaComplianceRequest.confirmation_code == code,
                MetaComplianceRequest.kind == "deletion",
            )
        )
    if row is None:
        page = _PAGE.format(title="Request unavailable", text="No deletion request has this code.")
        return HTMLResponse(page, status_code=404, headers=_HEADERS)
    text = (
        "Deletion completed. The data this service held for this request has been removed."
        if row.status == "completed"
        else "Request received. Deletion is in progress."
    )
    return HTMLResponse(_PAGE.format(title="Deletion request", text=text), headers=_HEADERS)
