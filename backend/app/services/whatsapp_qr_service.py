"""Meta-managed WhatsApp QR codes: create, list, delete.

The QR code makes the customer send the prefilled text. When that text is a
configured opt-in keyword, the existing inbound webhook path grants consent and
opens the 24-hour service window; nothing here sends a message.
"""
import re
import uuid

from sqlalchemy.orm import Session

from app.integrations.meta.whatsapp_management_client import WhatsappManagementClient, WhatsappManagementResult
from app.models.whatsapp_account import WhatsappAccount
from app.models.whatsapp_qr_code import WhatsappQrCode
from app.services.whatsapp_webhook_service import normalize_keyword

MAX_PREFILL = 140
_TAG_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


class QrValidationError(ValueError):
    """Bad input (422)."""


class QrConflict(Exception):
    """State prevents the action (409). args[0] is a machine code."""


def build_prefilled_message(account: WhatsappAccount, keyword: str | None, tag: str | None) -> str:
    configured = [k for k in (account.opt_in_keywords or []) if isinstance(k, str) and normalize_keyword(k)]
    if not configured:
        raise QrConflict("opt_in_keywords_not_configured")
    if keyword is None:
        chosen = configured[0]
    else:
        wanted = normalize_keyword(keyword)
        match = next((k for k in configured if normalize_keyword(k) == wanted), None)
        if match is None:
            raise QrValidationError("keyword is not one of the configured opt-in keywords")
        chosen = match
    if tag is not None and not _TAG_RE.match(tag):
        raise QrValidationError("tag may only contain letters, digits, '_' and '-' (max 40)")
    message = f"{chosen} {tag}" if tag else chosen
    if len(message) > MAX_PREFILL:
        raise QrValidationError(f"prefilled message exceeds {MAX_PREFILL} characters")
    return message


def create_qr_code(
    db: Session,
    *,
    account: WhatsappAccount,
    access_token: str,
    label: str,
    keyword: str | None,
    tag: str | None,
    actor_id: uuid.UUID | None,
    client: WhatsappManagementClient | None = None,
) -> tuple[WhatsappQrCode | None, WhatsappManagementResult]:
    label = (label or "").strip()
    if not label or len(label) > 100:
        raise QrValidationError("label must be 1-100 characters")
    if tag is not None:
        tag = tag.strip() or None
    if tag is not None:
        clash = (
            db.query(WhatsappQrCode.id)
            .filter(
                WhatsappQrCode.whatsapp_account_id == account.id,
                WhatsappQrCode.deleted_at.is_(None),
                WhatsappQrCode.tag.ilike(tag),
            )
            .first()
        )
        if clash:
            raise QrConflict("qr_tag_in_use")
    prefilled = build_prefilled_message(account, keyword, tag)

    owned = client is None
    client = client or WhatsappManagementClient()
    try:
        result = client.create_qr_code(access_token, account.phone_number_id, prefilled)
    finally:
        if owned:
            client.close()
    if not result.success:
        return None, result
    data = result.data if isinstance(result.data, dict) else {}
    code, link = data.get("code"), data.get("deep_link_url")
    if not isinstance(code, str) or not isinstance(link, str):
        return None, WhatsappManagementResult(success=False, error_message="Unexpected QR response from Meta")
    row = WhatsappQrCode(
        id=uuid.uuid4(), workspace_id=account.workspace_id, whatsapp_account_id=account.id,
        code=code, label=label, tag=tag, prefilled_message=prefilled, deep_link_url=link,
        created_by=actor_id,
    )
    db.add(row)
    db.flush()
    return row, result


def delete_qr_code(
    db: Session, *, row: WhatsappQrCode, account: WhatsappAccount, access_token: str,
    client: WhatsappManagementClient | None = None,
) -> WhatsappManagementResult:
    from datetime import datetime, timezone

    owned = client is None
    client = client or WhatsappManagementClient()
    try:
        result = client.delete_qr_code(access_token, account.phone_number_id, row.code)
    finally:
        if owned:
            client.close()
    # Meta code 803 = already gone there; treat it as deleted locally too.
    if result.success or result.meta_error_code == 803:
        row.deleted_at = datetime.now(timezone.utc)
        db.flush()
        return WhatsappManagementResult(success=True, data=result.data)
    return result
