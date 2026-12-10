"""Store, deduplicate and enqueue one verified delivery (ported from Many
`services/webhook_event_service.py` and `services/processed_event_service.py`).

Every change gets a row keyed by the hash of its Many-format key; `ON CONFLICT DO NOTHING` on
that key makes a repeated delivery (Meta retries) or a repeated change a no-op. A change whose
account resolves (live, native, active connection) is stored `received` for that tenant and
enqueued; any other change is stored `unrouted` and never enqueued. The row insert and the job
insert commit together, so a stored change is never left without its job by an enqueue error.
"""

import hashlib
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import MetaChannelAccount
from app.meta.events import resolve_account
from app.meta.webhooks.common import ParsedChange
from app.meta.webhooks.models import MetaWebhookDelivery
from app.meta.webhooks.processing import enqueue_rows
from app.meta.webhooks.split import delivery_object, split_delivery

logger = logging.getLogger(__name__)

_HASH_PREFIX = "sha256:v1:"


def storage_event_key(raw_key: str) -> str:
    """Opaque versioned dedupe key (Many `storage_event_key`): no identifiers or text stored."""
    return _HASH_PREFIX + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def body_digest(raw_body: bytes) -> str:
    return hashlib.sha256(raw_body).hexdigest()


def _strip_nul(value: Any) -> Any:
    """PostgreSQL JSONB cannot hold U+0000 in strings."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_strip_nul(item) for item in value]
    if isinstance(value, dict):
        return {str(key).replace("\x00", ""): _strip_nul(item) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class StoreResult:
    stored: int
    duplicates: int
    unrouted: int
    jobs: int

    @property
    def status(self) -> str:
        return "received" if self.stored else "duplicate"


def store_delivery(
    db: OrmSession, settings: Settings, payload: object, raw_body: bytes
) -> StoreResult:
    """Store every change of a verified delivery and enqueue the routed ones; commits."""
    digest = body_digest(raw_body)
    obj = delivery_object(payload)
    platform, changes = split_delivery(payload)

    accounts: dict[tuple[str, str], MetaChannelAccount | None] = {}
    stored_rows: list[MetaWebhookDelivery] = []
    duplicates = unrouted = 0

    def insert_row(values: dict[str, Any]) -> MetaWebhookDelivery | None:
        row_id: UUID | None = db.execute(
            insert(MetaWebhookDelivery)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["event_key"])
            .returning(MetaWebhookDelivery.id)
        ).scalar_one_or_none()
        return None if row_id is None else db.get(MetaWebhookDelivery, row_id)

    if not changes:
        # Many stored every delivery and marked unsupported ones "skipped".
        row = insert_row(
            {
                "id": uuid4(),
                "delivery_digest": digest,
                "event_key": storage_event_key(f"delivery:{digest}"),
                "object": obj,
                "platform": platform,
                "kind": "delivery",
                "status": "ignored",
            }
        )
        if row is None:
            duplicates += 1
        else:
            stored_rows.append(row)
    for change in changes:
        cache_key = (change.platform, change.external_account_id)
        if cache_key not in accounts:
            accounts[cache_key] = (
                resolve_account(db, change.platform, change.external_account_id)
                if change.external_account_id
                else None
            )
        account = accounts[cache_key]
        row = insert_row(_values(change, digest, obj, account))
        if row is None:
            duplicates += 1
            continue
        stored_rows.append(row)
        if row.status == "unrouted":
            unrouted += 1

    jobs = enqueue_rows(db, settings, (row for row in stored_rows if row.status == "received"))
    db.commit()
    result = StoreResult(len(stored_rows), duplicates, unrouted, jobs)
    logger.info(
        "Meta webhook delivery %s (object=%s): stored=%d duplicate=%d unrouted=%d jobs=%d",
        digest[:12],
        obj,
        result.stored,
        result.duplicates,
        result.unrouted,
        result.jobs,
    )
    return result


def _values(
    change: ParsedChange, digest: str, obj: str | None, account: MetaChannelAccount | None
) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "delivery_digest": digest,
        "event_key": storage_event_key(change.event_key),
        "object": obj,
        "platform": change.platform,
        "kind": change.kind[:64],
        "external_account_id": change.external_account_id[:128] or None,
        "tenant_id": account.tenant_id if account else None,
        "account_id": account.id if account else None,
        "occurred_at": change.occurred_at,
        "payload": _strip_nul(change.payload),
        "status": "received" if account else "unrouted",
    }
