"""Shared helpers for the customer-link tests (Phase 5A, after D8).

D8 removed the staff sync route that read leads from Many. The link rules in
``app.linking.service.sync`` are kept for the historic rows, so the tests seed links by
calling them directly with a synthetic snapshot. No network, synthetic data only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import ChannelConnection, Contact, ContactIdentity, CustomerLink
from app.db.session import get_engine, session_factory
from app.linking.service import LeadRow, Snapshot, sync
from tests.conftest import build_test_settings
from tests.helpers import make_bot, seeded_tenant

# The Many lead field that named the lead's channel, per platform (old fetch rules).
_LEAD_CHANNEL_FIELD = {
    "instagram": "instagram_account_id",
    "whatsapp": "whatsapp_account_id",
    "facebook": "facebook_page_id",
}
_PLATFORM_OF_CHANNEL = {"whatsapp": "whatsapp", "messenger": "facebook", "instagram": "instagram"}


def unification_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"identity_v2_enabled": True}
    values.update(overrides)
    return build_test_settings(**values)


@pytest.fixture
def uni_app(v2_app: FastAPI) -> FastAPI:
    v2_app.dependency_overrides[get_settings] = lambda: unification_settings(
        data_unification_enabled=True
    )
    return v2_app


def _lead(platform: str, channel: str, external: str, lead_id: str | None = None) -> dict[str, Any]:
    return {
        "id": lead_id or str(uuid4()),
        "platform": platform,
        "ig_user_id": external,
        _LEAD_CHANNEL_FIELD[platform]: channel,
    }


def _connection(
    db: Session, users: Any, channel: str, ref: str, bot_id: UUID | None = None
) -> ChannelConnection:
    """A historic delegated connection that carried a Many channel reference."""
    bot_id = bot_id or UUID(make_bot(users)["id"])
    connection = ChannelConnection(
        tenant_id=users.tenant_id,
        bot_id=bot_id,
        channel=channel,
        display_name=f"{channel} {ref[:4]}",
        many_base_url="https://many.example.test",
        many_channel_ref=ref,
        status="active",
        secret_ciphertext="not-a-real-secret",
        secret_key_version=1,
        health_status="unknown",
    )
    db.add(connection)
    db.flush()
    return connection


def _identity(
    db: Session, users: Any, connection: ChannelConnection, channel: str, external: str
) -> Contact:
    contact = Contact(tenant_id=users.tenant_id, display_name="Synthetic", source_channel=channel)
    db.add(contact)
    db.flush()
    db.add(
        ContactIdentity(
            tenant_id=users.tenant_id,
            contact_id=contact.id,
            channel=channel,
            external_id=external,
            connection_id=connection.id,
        )
    )
    db.flush()
    return contact


def _links(db: Session, tenant_id: UUID) -> list[CustomerLink]:
    return list(db.scalars(select(CustomerLink).where(CustomerLink.tenant_id == tenant_id)))


def _world(uni_app: FastAPI, db: Session, label: str) -> tuple[Any, str, str, str]:
    users = seeded_tenant(uni_app, db, prefix=label)
    w1, w2, f1 = str(uuid4()), str(uuid4()), str(uuid4())
    return users, w1, w2, f1


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _lead_rows(rows: list[dict[str, Any]]) -> list[LeadRow]:
    out: list[LeadRow] = []
    for row in rows:
        platform = row.get("platform")
        channel_id = row.get(_LEAD_CHANNEL_FIELD.get(str(platform), ""))
        if platform in _LEAD_CHANNEL_FIELD and row.get("ig_user_id") and channel_id:
            name = row.get("username")
            out.append(
                LeadRow(
                    str(row["id"]),
                    str(platform),
                    str(channel_id),
                    str(row["ig_user_id"]),
                    display_name=name.strip()[:200] if isinstance(name, str) else None,
                    seen_at=_when(row.get("captured_at")),
                )
            )
    return out


class _Result:
    """Response-like, so the tests read as they did against the removed staff route."""

    def __init__(self, body: dict[str, Any]) -> None:
        self.status_code = 200
        self._body = body

    def json(self) -> dict[str, Any]:
        return self._body


def _sync(
    users: Any,
    wa: list[str],
    fb: list[str],
    leads: list[dict[str, Any]],
    *,
    dry: bool = False,
) -> _Result:
    """Run the kept link rules once for the organization with a synthetic snapshot."""
    with session_factory(get_engine())() as session:
        owned: dict[str, set[str]] = {
            "instagram": set(),
            "facebook": set(fb),
            "whatsapp": set(wa),
        }
        for connection in session.scalars(
            select(ChannelConnection).where(
                ChannelConnection.tenant_id == users.tenant_id,
                ChannelConnection.many_channel_ref.is_not(None),
            )
        ):
            platform = _PLATFORM_OF_CHANNEL.get(connection.channel)
            if platform and connection.many_channel_ref:
                owned[platform].add(connection.many_channel_ref)
        result = sync(
            session,
            users.tenant_id,
            Snapshot(leads=_lead_rows(leads), owned=owned),
            dry_run=dry,
        )
        session.commit()
    return _Result({"dry_run": dry, **result.as_dict()})
