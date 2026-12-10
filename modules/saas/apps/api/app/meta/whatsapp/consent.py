"""Keyword consent and the messaging windows (Many `whatsapp_webhook_service._apply_consent`,
`whatsapp_consent_service.apply_keyword_consent`, `whatsapp_window_service`).

D2b: every consent change is also written to the ledger (`WhatsappConsentEvent`), and an
opt-in keyword followed by the tag of an active QR code of the same number ('start t5') is
recognised through `qr_tag_resolver` (registered by `app.meta.whatsapp_outreach`).
"""

import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import object_session

from app.db.models import ChannelConnection
from app.meta.whatsapp.models import WhatsappConsent, WhatsappConsentEvent

DEFAULT_OPT_OUT_KEYWORDS = frozenset(
    {"stop", "unsubscribe", "توقف", "إلغاء الاشتراك", "الغاء الاشتراك"}
)
DEFAULT_OPT_IN_KEYWORDS = frozenset({"start", "ابدأ"})
MAX_KEYWORD_LENGTH = 64
SERVICE_WINDOW = timedelta(hours=24)
FREE_ENTRY_WINDOW = timedelta(hours=72)


# (db, tenant_id, connection_id, normalized tag) -> True when an active QR code of that
# connection carries the tag. None (outreach lane not loaded) means tags are not recognised.
QrTagResolver = Callable[[OrmSession, UUID, UUID, str], bool]
qr_tag_resolver: QrTagResolver | None = None


def record_consent_event(
    db: OrmSession,
    row: WhatsappConsent,
    *,
    event_type: str,
    source: str,
    evidence: dict[str, Any],
    actor_user_id: UUID | None = None,
) -> WhatsappConsentEvent:
    """Append one ledger entry for `row` (the row must be flushed, so it has an id)."""
    event = WhatsappConsentEvent(
        tenant_id=row.tenant_id,
        consent_id=row.id,
        event_type=event_type,
        source=source,
        evidence=evidence,
        actor_user_id=actor_user_id,
    )
    db.add(event)
    return event


def normalize_keyword(value: str) -> str | None:
    normalized = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not normalized or len(normalized) > MAX_KEYWORD_LENGTH:
        return None
    return normalized


def keyword_set(override: object, defaults: frozenset[str]) -> set[str]:
    values = override if isinstance(override, list) else defaults
    return {
        normalized
        for value in values
        if isinstance(value, str) and (normalized := normalize_keyword(value)) is not None
    }


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def in_service_window(row: WhatsappConsent | None, *, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    last = _aware(row.last_inbound_at) if row else None
    return bool(last and last >= now - SERVICE_WINDOW)


def in_free_entry_window(row: WhatsappConsent | None, *, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    expires = _aware(row.free_entry_expires_at) if row else None
    return bool(expires and expires >= now)


def window_open(row: WhatsappConsent | None, *, now: datetime | None = None) -> bool:
    """A free-form message may go out (Many `saas_outbound._window_open` for WhatsApp)."""
    return in_service_window(row, now=now) or in_free_entry_window(row, now=now)


def opted_out_since_last_message(row: WhatsappConsent | None) -> bool:
    """Consent gate: the customer's latest word was STOP (nothing written after the opt-out).

    A customer who opted out of marketing and later writes again is answered (a service
    reply to their own message); a reply queued right after STOP is not sent.
    """
    if row is None or row.marketing_consent != "opted_out":
        return False
    opted_out = _aware(row.opted_out_at)
    last = _aware(row.last_inbound_at)
    return opted_out is not None and (last is None or last <= opted_out)


def find_consent(
    db: OrmSession, connection: ChannelConnection, wa_id: str, *, lock: bool = False
) -> WhatsappConsent | None:
    statement = select(WhatsappConsent).where(
        WhatsappConsent.tenant_id == connection.tenant_id,
        WhatsappConsent.connection_id == connection.id,
        WhatsappConsent.wa_id == wa_id,
    )
    if lock:
        statement = statement.with_for_update()
    return db.scalar(statement)


def touch_inbound(
    db: OrmSession,
    connection: ChannelConnection,
    wa_id: str,
    event_time: datetime,
    *,
    referral: bool,
) -> WhatsappConsent:
    """Get or create the row, then move the windows forward (never backward)."""
    row = find_consent(db, connection, wa_id, lock=True)
    if row is None:
        row = WhatsappConsent(
            tenant_id=connection.tenant_id,
            connection_id=connection.id,
            wa_id=wa_id,
            marketing_consent="unknown",
            last_inbound_at=event_time,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
        except IntegrityError:
            existing = find_consent(db, connection, wa_id, lock=True)
            assert existing is not None
            row = existing
    last = _aware(row.last_inbound_at)
    if last is None or event_time > last:
        row.last_inbound_at = event_time
    if referral:
        expires = event_time + FREE_ENTRY_WINDOW
        current = _aware(row.free_entry_expires_at)
        if current is None or expires > current:
            row.free_entry_expires_at = expires
    row.updated_at = datetime.now(UTC)
    return row


def _split_qr_tag(
    row: WhatsappConsent, keyword: str | None, opt_in: set[str], opt_out: set[str]
) -> tuple[str | None, str | None]:
    """'<opt-in keyword> <tag>' from a QR code issued by this number (Many `_split_qr_tag`).

    Only the last word can be a tag, only when the rest is an opt-in keyword (never an
    opt-out) and the tag belongs to an active QR code of the same connection.
    """
    if keyword is None or keyword in opt_in or keyword in opt_out or " " not in keyword:
        return keyword, None
    head, _, tag = keyword.rpartition(" ")
    if head in opt_out or head not in opt_in:
        return keyword, None
    db = object_session(row)
    resolver = qr_tag_resolver
    if db is None or resolver is None:
        return keyword, None
    if resolver(db, row.tenant_id, row.connection_id, tag):
        return head, tag
    return keyword, None


def _ledger(row: WhatsappConsent, event_type: str, evidence: dict[str, Any]) -> None:
    db = object_session(row)
    if db is not None:
        db.flush()
        record_consent_event(
            db, row, event_type=event_type, source="inbound_keyword", evidence=evidence
        )


def apply_keyword_consent(
    row: WhatsappConsent,
    *,
    text: str,
    account_settings: dict[str, Any],
    event_time: datetime,
    message_id: str | None = None,
) -> str | None:
    """'opt_out', 'opt_in' or None. STOP wins over older/equal opt-ins (Many's rule).

    An opt-in keyword counts only when the account configured opt-in keywords, or the
    contact had opted out (so the default 'start' cannot silently opt everyone in).
    A state change writes one ledger entry (keyword, message id, QR tag when present).
    """
    keyword = normalize_keyword(text)
    opt_out = keyword_set(account_settings.get("opt_out_keywords"), DEFAULT_OPT_OUT_KEYWORDS)
    configured_opt_in = isinstance(account_settings.get("opt_in_keywords"), list)
    opt_in = keyword_set(account_settings.get("opt_in_keywords"), DEFAULT_OPT_IN_KEYWORDS)
    keyword, qr_tag = _split_qr_tag(row, keyword, opt_in, opt_out)
    if keyword is not None and keyword in opt_out:
        opted_out_at = _aware(row.opted_out_at)
        if row.marketing_consent != "opted_out":
            row.marketing_consent = "opted_out"
            row.consent_source = "inbound_keyword"
            row.opted_out_at = event_time
            _ledger(row, "opt_out", {"message_id": message_id, "keyword": keyword})
        elif opted_out_at is None or event_time > opted_out_at:
            row.opted_out_at = event_time
        return "opt_out"
    if (
        keyword is not None
        and keyword in opt_in
        and (configured_opt_in or row.marketing_consent == "opted_out")
    ):
        opted_out_at = _aware(row.opted_out_at)
        if opted_out_at is not None and event_time <= opted_out_at:
            return None
        if row.marketing_consent != "opted_in":
            row.marketing_consent = "opted_in"
            row.consent_source = "inbound_keyword"
            row.consent_at = event_time
            row.opted_out_at = None
            evidence: dict[str, Any] = {"message_id": message_id, "keyword": keyword}
            if qr_tag:
                evidence["qr_tag"] = qr_tag
            _ledger(row, "opt_in", evidence)
        return "opt_in"
    return None
