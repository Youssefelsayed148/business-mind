"""Meta-managed WhatsApp message QR codes: create, delete, tag lookup
(Many `whatsapp_qr_service.py`).

The QR code makes the customer send the prefilled text '<opt-in keyword> [tag]'. The inbound
processor grants consent through `apply_keyword_consent`, which asks `tag_is_active` (wired as
`app.meta.whatsapp.consent.qr_tag_resolver`) whether the tag belongs to this number. Nothing
here sends a message.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.db.models import MetaChannelAccount
from app.meta.graph import WhatsappManagementClient, WhatsappManagementResult
from app.meta.whatsapp.consent import normalize_keyword
from app.meta.whatsapp_outreach.models import WhatsappQrCode

MAX_PREFILL = 140
_TAG_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
ALREADY_GONE_CODE = 803  # Meta: the code no longer exists there.


class QrValidationError(ValueError):
    """Bad input (422)."""


class QrConflict(Exception):
    """State prevents the action (409). args[0] is a machine code."""


def configured_opt_in_keywords(settings: Mapping[str, Any]) -> list[str]:
    value = settings.get("opt_in_keywords")
    if not isinstance(value, list):
        return []
    return [k for k in value if isinstance(k, str) and normalize_keyword(k) is not None]


def build_prefilled_message(
    account_settings: Mapping[str, Any], keyword: str | None, tag: str | None
) -> str:
    configured = configured_opt_in_keywords(account_settings)
    if not configured:
        raise QrConflict("opt_in_keywords_not_configured")
    if keyword is None:
        chosen = configured[0]
    else:
        wanted = normalize_keyword(keyword)
        match = next((k for k in configured if normalize_keyword(k) == wanted), None)
        if match is None:
            raise QrValidationError("qr_keyword_not_configured")
        chosen = match
    if tag is not None and not _TAG_RE.match(tag):
        raise QrValidationError("qr_tag_invalid")
    message = f"{chosen} {tag}" if tag else chosen
    if len(message) > MAX_PREFILL:
        raise QrValidationError("qr_prefilled_message_too_long")
    return message


def tag_is_active(db: OrmSession, tenant_id: UUID, connection_id: UUID, tag: str) -> bool:
    found = db.scalar(
        select(WhatsappQrCode.id)
        .where(
            WhatsappQrCode.tenant_id == tenant_id,
            WhatsappQrCode.connection_id == connection_id,
            WhatsappQrCode.deleted_at.is_(None),
            func.lower(WhatsappQrCode.tag) == tag.lower(),
        )
        .limit(1)
    )
    return found is not None


def create_qr_code(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    access_token: str,
    label: str,
    keyword: str | None,
    tag: str | None,
    actor_id: UUID | None,
    client: WhatsappManagementClient,
) -> tuple[WhatsappQrCode | None, WhatsappManagementResult]:
    label = (label or "").strip()
    if not label or len(label) > 100:
        raise QrValidationError("qr_label_invalid")
    tag = (tag.strip() or None) if tag is not None else None
    if tag is not None and tag_is_active(db, account.tenant_id, account.connection_id, tag):
        raise QrConflict("qr_tag_in_use")
    prefilled = build_prefilled_message(dict(account.settings or {}), keyword, tag)
    result = client.create_qr_code(access_token, account.external_id, prefilled)
    if not result.success:
        return None, result
    data = result.data if isinstance(result.data, Mapping) else {}
    code, link = data.get("code"), data.get("deep_link_url")
    if not isinstance(code, str) or not code or not isinstance(link, str):
        return None, WhatsappManagementResult(
            success=False, error_message="Unexpected QR response from Meta"
        )
    row = WhatsappQrCode(
        tenant_id=account.tenant_id,
        connection_id=account.connection_id,
        code=code[:64],
        label=label,
        tag=tag,
        prefilled_message=prefilled,
        deep_link_url=link[:255],
        created_by=actor_id,
    )
    db.add(row)
    db.flush()
    return row, result


def delete_qr_code(
    db: OrmSession,
    *,
    row: WhatsappQrCode,
    account: MetaChannelAccount,
    access_token: str,
    client: WhatsappManagementClient,
) -> WhatsappManagementResult:
    result = client.delete_qr_code(access_token, account.external_id, row.code)
    if result.success or result.meta_error_code == ALREADY_GONE_CODE:
        row.deleted_at = datetime.now(UTC)
        db.flush()
        return WhatsappManagementResult(success=True, data=result.data)
    return result
