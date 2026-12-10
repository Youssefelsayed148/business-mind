"""Manual consent, CSV import and the consent rules (Many `whatsapp_consent_service.py`).

The per-recipient row is D2a's `WhatsappConsent` (one per connection and WA id); every
change writes a ledger entry through `record_consent_event`. Keyword consent stays in
`app.meta.whatsapp.consent.apply_keyword_consent`.
"""

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.db.models import ChannelConnection
from app.meta.graph import normalize_wa_id
from app.meta.whatsapp.consent import in_free_entry_window, record_consent_event
from app.meta.whatsapp.models import WhatsappConsent

MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 10_000
MAX_DISPLAY_NAME = 200


class ConsentValidationError(ValueError):
    """A consent transition lacks its required proof, or the input is invalid (422)."""


@dataclass(frozen=True)
class ImportResult:
    imported: int
    created: int
    deduplicated: int
    invalid: int


def explicit_wa_id(raw: object) -> str | None:
    """The digits of an explicit international '+E.164' number, else None (never guessed)."""
    text = str(raw or "").strip()
    wa_id = normalize_wa_id(text)
    if wa_id is None or not text.startswith("+") or text[1:] != wa_id:
        return None
    return wa_id


def grant(
    db: OrmSession,
    *,
    row: WhatsappConsent,
    source: str = "manual",
    actor_user_id: UUID | None = None,
    evidence: dict[str, Any] | None = None,
) -> WhatsappConsent:
    proof = (evidence or {}).get("proof") or (evidence or {}).get("note")
    if source == "manual" and actor_user_id is None:
        raise ConsentValidationError("manual_consent_actor_required")
    resubscribe = row.marketing_consent == "opted_out"
    if resubscribe and not evidence:
        raise ConsentValidationError("resubscribe_evidence_required")
    if source == "manual" and (not isinstance(proof, str) or not proof.strip()):
        raise ConsentValidationError("manual_consent_proof_required")
    now = datetime.now(UTC)
    row.marketing_consent = "opted_in"
    row.consent_source = source
    row.consent_at = now
    row.opted_out_at = None
    row.updated_at = now
    db.flush()
    record_consent_event(
        db,
        row,
        event_type="resubscribe" if resubscribe else "opt_in",
        source=source,
        evidence=evidence or {},
        actor_user_id=actor_user_id,
    )
    db.flush()
    return row


def revoke(
    db: OrmSession,
    *,
    row: WhatsappConsent,
    source: str = "manual",
    actor_user_id: UUID | None = None,
    evidence: dict[str, Any] | None = None,
) -> WhatsappConsent:
    now = datetime.now(UTC)
    row.marketing_consent = "opted_out"
    row.consent_source = source
    row.opted_out_at = now
    row.updated_at = now
    db.flush()
    record_consent_event(
        db,
        row,
        event_type="revoke",
        source=source,
        evidence=evidence or {},
        actor_user_id=actor_user_id,
    )
    db.flush()
    return row


def is_marketing_allowed(
    row: WhatsappConsent, account_settings: dict[str, Any], *, now: datetime | None = None
) -> bool:
    """Opted in, or (when the account counts click-to-WhatsApp as consent) inside the
    72-hour free entry window. Opted out is never allowed."""
    if row.marketing_consent == "opted_out":
        return False
    return row.marketing_consent == "opted_in" or (
        account_settings.get("ctwa_counts_as_consent") is True
        and in_free_entry_window(row, now=now)
    )


def get_or_create(
    db: OrmSession, connection: ChannelConnection, wa_id: str, display_name: str | None = None
) -> tuple[WhatsappConsent, bool]:
    row = db.scalar(
        select(WhatsappConsent).where(
            WhatsappConsent.tenant_id == connection.tenant_id,
            WhatsappConsent.connection_id == connection.id,
            WhatsappConsent.wa_id == wa_id,
        )
    )
    if row is not None:
        return row, False
    row = WhatsappConsent(
        tenant_id=connection.tenant_id,
        connection_id=connection.id,
        wa_id=wa_id,
        display_name=display_name,
        marketing_consent="unknown",
    )
    db.add(row)
    db.flush()
    return row, True


def _display_name(row: dict[str, str | None]) -> str | None:
    value = (row.get("display_name") or row.get("name") or "").strip()
    return value[:MAX_DISPLAY_NAME] or None


def import_contacts(
    db: OrmSession,
    *,
    connection: ChannelConnection,
    csv_data: str | bytes,
    filename: str,
    actor_user_id: UUID | None,
    attestation_text: str | None = None,
) -> ImportResult:
    """Attested CSV import: unknown contacts become opted in, an opt-out is never undone.

    Limits: 2 MiB, 10,000 data rows, UTF-8. Numbers must be explicit '+E.164'.
    Each imported row writes one ledger entry with the file hash and the attestation.
    """
    raw = csv_data if isinstance(csv_data, bytes) else csv_data.encode("utf-8")
    if len(raw) > MAX_IMPORT_BYTES:
        raise ConsentValidationError("import_file_too_large")
    if not isinstance(attestation_text, str) or not attestation_text.strip():
        raise ConsentValidationError("import_attestation_required")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConsentValidationError("import_csv_must_be_utf8") from exc
    try:
        rows = list(csv.DictReader(io.StringIO(text)))
    except csv.Error as exc:
        raise ConsentValidationError("import_csv_invalid") from exc
    if len(rows) > MAX_IMPORT_ROWS:
        raise ConsentValidationError("import_row_limit_exceeded")
    file_hash = hashlib.sha256(raw).hexdigest()
    safe_name = filename.replace("\\", "/").rsplit("/", 1)[-1][:255] or "contacts.csv"
    created = deduplicated = invalid = imported = 0
    seen: set[str] = set()
    for row_number, row in enumerate(rows, start=2):
        raw_id = row.get("wa_id") or row.get("phone") or row.get("phone_number") or ""
        wa_id = explicit_wa_id(raw_id)
        if wa_id is None:
            invalid += 1
            continue
        consent, was_created = get_or_create(db, connection, wa_id, _display_name(row))
        if was_created:
            created += 1
        else:
            deduplicated += 1
        if wa_id in seen:
            continue
        seen.add(wa_id)
        skipped_opted_out = consent.marketing_consent == "opted_out"
        if consent.marketing_consent == "unknown":
            now = datetime.now(UTC)
            consent.marketing_consent = "opted_in"
            consent.consent_source = "imported_attested"
            consent.consent_at = now
            consent.updated_at = now
        record_consent_event(
            db,
            consent,
            event_type="import",
            source="imported_attested",
            actor_user_id=actor_user_id,
            evidence={
                "filename": safe_name,
                "file_hash": file_hash,
                "uploader": str(actor_user_id) if actor_user_id else None,
                "attestation_text": attestation_text.strip()[:1000],
                "row_number": row_number,
                "skipped_opted_out": skipped_opted_out,
            },
        )
        imported += 1
    db.flush()
    return ImportResult(imported, created, deduplicated, invalid)
