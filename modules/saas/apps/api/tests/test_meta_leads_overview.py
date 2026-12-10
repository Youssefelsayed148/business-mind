"""D4b: channel leads as Business Mind contacts, the client activity card and native erasure.

Ported meaning of Many `routes_dashboard.py` (`/stats/overview`, `/leads`, `/leads/export.csv`)
onto Business Mind data, tenant-scoped and location-filtered, plus the Many contact-erasure cases
(`test_contact_erasure.py`) that apply to native Meta identities: raw webhook payloads scrubbed,
other customers and other organizations untouched, WhatsApp consent erased, the same identity on
a second channel preserved, pending work skipped. Synthetic data only; no Meta call.
"""

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    AuditEvent,
    ChannelConnection,
    Contact,
    ContactIdentity,
    Conversation,
    Message,
    MetaChannelAccount,
)
from app.db.models.channels import ChannelErasureFence
from app.meta.webhooks.models import MetaWebhookDelivery
from app.meta.whatsapp.models import WhatsappConsent
from tests.helpers import TenantUsers, make_bot, seeded_tenant
from tests.test_location_filters import build_world
from tests.test_meta_whatsapp_messaging import meta_settings

PLATFORM_OF = {"whatsapp": "whatsapp", "messenger": "facebook", "instagram": "instagram"}


@dataclass
class Native:
    connection: ChannelConnection
    account: MetaChannelAccount


def native_channel(
    db: Session,
    tenant_id: UUID,
    bot_id: UUID,
    *,
    channel: str = "whatsapp",
    external_id: str | None = None,
    name: str = "Acme line",
    status: str = "active",
    location_id: UUID | None = None,
) -> Native:
    connection = ChannelConnection(
        tenant_id=tenant_id,
        bot_id=bot_id,
        channel=channel,
        display_name=name,
        mode="native",
        status=status,
        ai_enabled=True,
        health_status="healthy",
        location_id=location_id,
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=tenant_id,
        connection_id=connection.id,
        platform=PLATFORM_OF[channel],
        external_id=external_id or uuid4().hex[:15],
        display_name=name,
        status="connected",
        settings={},
    )
    db.add(account)
    db.flush()
    return Native(connection, account)


def delegated_channel(db: Session, tenant_id: UUID, bot_id: UUID) -> ChannelConnection:
    connection = ChannelConnection(
        tenant_id=tenant_id,
        bot_id=bot_id,
        channel="whatsapp",
        display_name="Many line",
        many_base_url="https://many.example.test",
        many_channel_ref=f"ref-{uuid4().hex[:8]}",
        status="active",
        ai_enabled=True,
        secret_ciphertext="x",
        secret_key_version=1,
        health_status="unknown",
    )
    db.add(connection)
    db.flush()
    return connection


@dataclass
class Lead:
    contact: Contact
    conversation: Conversation
    outbound: list[Message]


def channel_lead(
    db: Session,
    connection: ChannelConnection,
    external_id: str,
    *,
    name: str = "Lead",
    inbound: int = 1,
    sent: int = 1,
    failed: int = 0,
    age: timedelta = timedelta(0),
    status: str = "open",
) -> Lead:
    """A contact a channel conversation created, with its identity, messages and state."""
    at = datetime.now(UTC) - age
    contact = Contact(
        id=uuid4(),
        tenant_id=connection.tenant_id,
        display_name=name,
        phone=f"+{external_id}" if connection.channel == "whatsapp" else None,
        source_channel=connection.channel,
        created_at=at,
        updated_at=at,
    )
    db.add(contact)
    db.flush()
    db.add(
        ContactIdentity(
            tenant_id=connection.tenant_id,
            contact_id=contact.id,
            channel=connection.channel,
            external_id=external_id,
            connection_id=connection.id,
            created_at=at,
        )
    )
    conversation = Conversation(
        tenant_id=connection.tenant_id,
        bot_id=connection.bot_id,
        contact_id=contact.id,
        source="channel",
        channel=connection.channel,
        connection_id=connection.id,
        external_conversation_id=f"conv-{external_id}",
        external_contact_id=external_id,
        mode="ai",
        status=status,
        last_message_at=at,
    )
    db.add(conversation)
    db.flush()
    outbound: list[Message] = []
    for index in range(inbound):
        db.add(
            Message(
                tenant_id=connection.tenant_id,
                bot_id=connection.bot_id,
                conversation_id=conversation.id,
                sender_type="visitor",
                text=f"customer text {index}",
                created_at=at,
            )
        )
    for index in range(sent + failed):
        message = Message(
            tenant_id=connection.tenant_id,
            bot_id=connection.bot_id,
            conversation_id=conversation.id,
            sender_type="ai",
            text=f"private bot reply {index}",
            delivery_status="failed" if index >= sent else "delivered",
            error_code="meta_131047" if index >= sent else None,
            created_at=at + timedelta(microseconds=index + 1),
        )
        db.add(message)
        outbound.append(message)
    db.flush()
    return Lead(contact, conversation, outbound)


def flag_on(app: FastAPI, **overrides: Any) -> None:
    settings = meta_settings(**overrides)
    app.dependency_overrides[get_settings] = lambda: settings


def tenant_with_bot(app: FastAPI, db: Session, prefix: str) -> tuple[TenantUsers, UUID]:
    users = seeded_tenant(app, db, prefix=f"{prefix}-{uuid4().hex[:6]}")
    bot = make_bot(users)
    return users, UUID(bot["id"])


def overview(users: TenantUsers, role: str = "viewer", query: str = "") -> Any:
    return users.call(role, "GET", f"/api/v1/tenants/{users.tenant_id}/meta/overview{query}")


# --- Overview activity card ------------------------------------------------------------------


def test_overview_answers_404_while_the_flag_is_off(app: FastAPI, db: Session) -> None:
    users, _bot = tenant_with_bot(app, db, "ov-off")
    try:
        for role in ("admin", "viewer"):
            response = overview(users, role)
            assert response.status_code == 404
            assert response.json() == {"detail": "Not Found"}
    finally:
        users.cleanup()


def test_overview_counts_native_activity_of_the_tenant_only(app: FastAPI, db: Session) -> None:
    a, a_bot = tenant_with_bot(app, db, "ov-a")
    b, b_bot = tenant_with_bot(app, db, "ov-b")
    try:
        flag_on(app)
        wa = native_channel(db, a.tenant_id, a_bot, channel="whatsapp")
        fb = native_channel(db, a.tenant_id, a_bot, channel="messenger")
        native_channel(db, a.tenant_id, a_bot, channel="whatsapp", status="paused")
        db.execute(
            update(MetaChannelAccount)
            .where(MetaChannelAccount.connection_id == fb.connection.id)
            .values(status="needs_reauth")
        )
        channel_lead(db, wa.connection, "15550000001", inbound=2, sent=1, failed=1)
        channel_lead(db, fb.connection, "2468000001", inbound=1, sent=1, status="resolved")
        # Outside the 7-day window: neither messages nor the lead count.
        channel_lead(db, wa.connection, "15550000002", inbound=4, sent=4, age=timedelta(days=10))
        # A Many-delegated conversation is not native data.
        channel_lead(db, delegated_channel(db, a.tenant_id, a_bot), "15550000003", inbound=5)
        # Tenant B's activity never shows in A's card.
        b_wa = native_channel(db, b.tenant_id, b_bot, channel="whatsapp")
        channel_lead(db, b_wa.connection, "15550000001", inbound=7, sent=7, failed=3)
        db.commit()

        response = overview(a)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["window_days"] == 7
        assert body["totals"] == {
            "messages_in": 3,
            "messages_out": 3,
            "failed_sends": 1,
            "active_conversations": 1,
            "new_leads": 2,
        }
        channels = {row["channel"]: row for row in body["channels"]}
        assert channels["whatsapp"] == {
            "channel": "whatsapp",
            "messages_in": 2,
            "messages_out": 2,
            "failed_sends": 1,
        }
        assert channels["messenger"]["messages_in"] == 1
        assert channels["instagram"]["messages_in"] == 0
        assert body["accounts"] == {
            "connected": 2,
            "needs_reauth": 1,
            "by_platform": {"whatsapp": 2, "facebook": 1, "instagram": 0},
        }
        # No message text or customer id in the answer.
        assert "customer text" not in response.text and "15550000001" not in response.text

        wide = overview(a, query="?days=30").json()
        assert wide["totals"]["messages_in"] == 7 and wide["totals"]["new_leads"] == 3
        assert overview(a, query="?days=0").status_code == 422
        assert overview(a, query="?days=91").status_code == 422
        assert overview(b).json()["totals"]["failed_sends"] == 3
        # Another organization's member gets 404 for A.
        foreign = b.call("admin", "GET", f"/api/v1/tenants/{a.tenant_id}/meta/overview")
        assert foreign.status_code == 404
    finally:
        a.cleanup()
        b.cleanup()


def test_overview_follows_the_callers_locations(app: FastAPI, db: Session) -> None:
    flag_on(app, identity_v2_enabled=True)
    w = build_world(app, db)
    db.execute(
        update(ChannelConnection)
        .where(ChannelConnection.tenant_id == w.tenant_id)
        .values(mode="native", many_base_url=None, secret_ciphertext=None, many_channel_ref=None)
    )
    for conn_id, external in ((w.conn_north, "north-1"), (w.conn_south, "south-1")):
        db.add(
            MetaChannelAccount(
                tenant_id=w.tenant_id,
                connection_id=conn_id,
                platform="whatsapp",
                external_id=external,
                display_name=external,
                status="connected",
                settings={},
            )
        )
    db.commit()
    url = w.url("/meta/overview")
    full = w.full_agent.client.get(url)
    assert full.status_code == 200, full.text
    # north, south, organization line and the mixed contact's south conversation.
    assert full.json()["totals"]["messages_in"] == 4
    assert full.json()["accounts"]["connected"] == 2
    limited = w.lim_agent.client.get(url).json()
    assert limited["totals"]["messages_in"] == 1
    assert limited["accounts"]["connected"] == 1
    both = w.lim_both.client.get(url).json()
    assert both["totals"]["messages_in"] == 3


# --- Contacts: channel leads, source filter and export ----------------------------------------


def contact_names(response: Any) -> set[str]:
    assert response.status_code == 200, response.text
    return {row["display_name"] for row in response.json()["contacts"]}


def test_channel_leads_are_contacts_with_a_source_filter(app: FastAPI, db: Session) -> None:
    users, bot = tenant_with_bot(app, db, "leads")
    other, other_bot = tenant_with_bot(app, db, "leads-b")
    try:
        flag_on(app)
        wa = native_channel(db, users.tenant_id, bot, channel="whatsapp")
        fb = native_channel(db, users.tenant_id, bot, channel="messenger")
        channel_lead(db, wa.connection, "15551110001", name="Wa Lead")
        channel_lead(db, fb.connection, "3332221110", name="Fb Lead")
        db.add(
            Contact(
                tenant_id=users.tenant_id,
                display_name="Web Visitor",
                email="web@example.com",
                source_channel="website",
            )
        )
        b_wa = native_channel(db, other.tenant_id, other_bot, channel="whatsapp")
        channel_lead(db, b_wa.connection, "15551110009", name="Other Org Lead")
        db.commit()
        created = users.call(
            "editor",
            "POST",
            f"/api/v1/tenants/{users.tenant_id}/contacts",
            json={"display_name": "Typed In", "email": "typed@example.com"},
        )
        assert created.status_code == 201, created.text
        base = f"/api/v1/tenants/{users.tenant_id}/contacts"

        assert contact_names(users.call("viewer", "GET", base)) == {
            "Wa Lead",
            "Fb Lead",
            "Web Visitor",
            "Typed In",
        }
        leads = users.call("viewer", "GET", f"{base}?source=channel_lead")
        assert contact_names(leads) == {"Wa Lead", "Fb Lead"}
        channels = {row["display_name"]: row["channels"] for row in leads.json()["contacts"]}
        assert channels == {"Wa Lead": ["whatsapp"], "Fb Lead": ["messenger"]}
        assert contact_names(users.call("viewer", "GET", f"{base}?source=website")) == {
            "Web Visitor"
        }
        assert contact_names(users.call("viewer", "GET", f"{base}?source=manual")) == {"Typed In"}
        both = users.call("viewer", "GET", f"{base}?source=channel_lead&channel=messenger")
        assert contact_names(both) == {"Fb Lead"}
        bad = users.call("viewer", "GET", f"{base}?source=campaign")
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "VALIDATION_ERROR"
        # Another organization's leads never appear; its members get 404 on this tenant.
        assert "Other Org Lead" not in users.call("admin", "GET", base).text
        assert other.call("admin", "GET", base).status_code == 404
    finally:
        users.cleanup()
        other.cleanup()


def test_export_carries_channel_identities_and_follows_the_filters(
    app: FastAPI, db: Session
) -> None:
    users, bot = tenant_with_bot(app, db, "export")
    other, _other_bot = tenant_with_bot(app, db, "export-b")
    try:
        flag_on(app)
        wa = native_channel(db, users.tenant_id, bot, channel="whatsapp")
        ig = native_channel(db, users.tenant_id, bot, channel="instagram")
        lead = channel_lead(db, wa.connection, "15552220001", name="=HYPERLINK(1)")
        # The same person later wrote on Instagram (merged identities on one contact).
        db.add(
            ContactIdentity(
                tenant_id=users.tenant_id,
                contact_id=lead.contact.id,
                channel="instagram",
                external_id="17841400000000001",
                connection_id=ig.connection.id,
            )
        )
        db.add(
            Contact(
                tenant_id=users.tenant_id,
                display_name="Manual",
                email="manual@example.com",
            )
        )
        db.commit()
        url = f"/api/v1/tenants/{users.tenant_id}/contacts/export.csv"

        response = users.call("admin", "GET", url)
        assert response.status_code == 200, response.text
        rows = list(csv.reader(io.StringIO(response.text)))
        header = rows[0]
        assert header[-2:] == ["source_channel", "channel_identities"]
        by_name = {row[1]: dict(zip(header, row, strict=True)) for row in rows[1:]}
        exported = by_name["'=HYPERLINK(1)"]
        assert exported["source_channel"] == "whatsapp"
        assert exported["channel_identities"] == (
            "instagram:17841400000000001;whatsapp:15552220001"
        )
        assert exported["channels"] == "instagram;whatsapp"
        assert by_name["Manual"]["channel_identities"] == ""

        filtered = list(
            csv.reader(io.StringIO(users.call("admin", "GET", f"{url}?source=channel_lead").text))
        )
        assert len(filtered) == 2 and filtered[1][1] == "'=HYPERLINK(1)"
        manual = list(
            csv.reader(io.StringIO(users.call("admin", "GET", f"{url}?source=manual").text))
        )
        assert [row[1] for row in manual[1:]] == ["Manual"]
        assert users.call("admin", "GET", f"{url}?source=nope").status_code == 422
        assert users.call("viewer", "GET", url).status_code == 403
        assert other.call("admin", "GET", url).status_code == 404
    finally:
        users.cleanup()
        other.cleanup()


# --- Erasure of a native contact --------------------------------------------------------------


def delivery(
    db: Session,
    account: MetaChannelAccount,
    payload: dict[str, Any],
    *,
    status: str = "processed",
) -> MetaWebhookDelivery:
    row = MetaWebhookDelivery(
        delivery_digest=uuid4().hex,
        event_key=f"sha256:v1:{uuid4().hex}",
        object="whatsapp_business_account",
        platform=account.platform,
        kind="message",
        external_account_id=account.external_id,
        tenant_id=account.tenant_id,
        account_id=account.id,
        payload=payload,
        status=status,
    )
    db.add(row)
    db.flush()
    return row


def consent(db: Session, connection: ChannelConnection, wa_id: str) -> None:
    db.add(
        WhatsappConsent(
            tenant_id=connection.tenant_id,
            connection_id=connection.id,
            wa_id=wa_id,
            last_inbound_at=datetime.now(UTC),
        )
    )
    db.flush()


def count(db: Session, model: Any, *where: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


WA_ID = "15553330001"


def test_erasing_a_native_contact_runs_the_channel_erasure(app: FastAPI, db: Session) -> None:
    users, bot = tenant_with_bot(app, db, "erase")
    other, other_bot = tenant_with_bot(app, db, "erase-b")
    try:
        flag_on(app)
        wa = native_channel(db, users.tenant_id, bot, channel="whatsapp")
        second = native_channel(db, users.tenant_id, bot, channel="whatsapp", name="Second line")
        lead = channel_lead(db, wa.connection, WA_ID, name="Erase Me", sent=1, failed=1)
        consent(db, wa.connection, WA_ID)
        # The same number on another line of the organization is another contact: preserved.
        kept = channel_lead(db, second.connection, WA_ID, name="Second Line Contact")
        consent(db, second.connection, WA_ID)
        mine = delivery(db, wa.account, {"from": WA_ID, "text": {"body": "secret"}})
        pending = delivery(
            db, wa.account, {"messages": [{"from": WA_ID, "id": "wamid.1"}]}, status="received"
        )
        neighbour = delivery(db, wa.account, {"from": "15559990000", "text": {"body": "other"}})
        # A longer number containing the id is not the same customer.
        lookalike = delivery(db, wa.account, {"from": f"{WA_ID}9"})
        second_line = delivery(db, second.account, {"from": WA_ID})
        b_wa = native_channel(db, other.tenant_id, other_bot, channel="whatsapp")
        foreign = delivery(db, b_wa.account, {"from": WA_ID})
        consent(db, b_wa.connection, WA_ID)
        db.commit()
        contact_id, conversation_id = lead.contact.id, lead.conversation.id

        response = users.call(
            "admin",
            "DELETE",
            f"/api/v1/tenants/{users.tenant_id}/contacts/{contact_id}?erase_messages=true",
        )
        assert response.status_code == 204, response.text
        db.expire_all()
        assert db.get(Contact, contact_id) is None
        assert db.get(Conversation, conversation_id) is None
        assert count(db, Message, Message.conversation_id == conversation_id) == 0
        assert (
            count(
                db,
                WhatsappConsent,
                WhatsappConsent.connection_id == wa.connection.id,
                WhatsappConsent.wa_id == WA_ID,
            )
            == 0
        )
        assert count(db, ChannelErasureFence, ChannelErasureFence.tenant_id == users.tenant_id) == 1
        assert db.get(MetaWebhookDelivery, mine.id).payload is None
        pending_row = db.get(MetaWebhookDelivery, pending.id)
        assert pending_row.payload is None
        assert (pending_row.status, pending_row.error) == ("ignored", "contact_erased")
        for untouched in (neighbour, lookalike, second_line, foreign):
            assert db.get(MetaWebhookDelivery, untouched.id).payload is not None
        assert db.get(Contact, kept.contact.id) is not None
        assert (
            count(db, WhatsappConsent, WhatsappConsent.connection_id == second.connection.id) == 1
        )
        assert count(db, WhatsappConsent, WhatsappConsent.tenant_id == other.tenant_id) == 1
        audits = {
            event.action: event.metadata_json
            for event in db.scalars(
                select(AuditEvent).where(AuditEvent.tenant_id == users.tenant_id)
            )
        }
        assert audits["contact.erase"]["native_channel_erasure"] is True
        assert audits["contact.erasure"]["webhook_payloads_scrubbed"] == 2
        assert audits["contact.erasure"]["messages_erased"] == 3
    finally:
        users.cleanup()
        other.cleanup()


def test_flag_off_keeps_the_plain_contact_delete(app: FastAPI, db: Session) -> None:
    users, bot = tenant_with_bot(app, db, "erase-off")
    try:
        wa = native_channel(db, users.tenant_id, bot, channel="whatsapp")
        lead = channel_lead(db, wa.connection, WA_ID, name="Plain")
        consent(db, wa.connection, WA_ID)
        row = delivery(db, wa.account, {"from": WA_ID})
        db.commit()
        contact_id, conversation_id = lead.contact.id, lead.conversation.id
        response = users.call(
            "admin",
            "DELETE",
            f"/api/v1/tenants/{users.tenant_id}/contacts/{contact_id}?erase_messages=true",
        )
        assert response.status_code == 204, response.text
        db.expire_all()
        assert db.get(Contact, contact_id) is None
        conversation = db.get(Conversation, conversation_id)
        assert conversation is not None and conversation.contact_id is None
        assert count(db, WhatsappConsent, WhatsappConsent.tenant_id == users.tenant_id) == 1
        assert db.get(MetaWebhookDelivery, row.id).payload is not None
        assert count(db, ChannelErasureFence, ChannelErasureFence.tenant_id == users.tenant_id) == 0
    finally:
        users.cleanup()


def test_delete_without_messages_stays_a_plain_delete_with_the_flag_on(
    app: FastAPI, db: Session
) -> None:
    users, bot = tenant_with_bot(app, db, "erase-keep")
    try:
        flag_on(app)
        wa = native_channel(db, users.tenant_id, bot, channel="whatsapp")
        lead = channel_lead(db, wa.connection, WA_ID, name="Keep Messages")
        db.commit()
        response = users.call(
            "admin", "DELETE", f"/api/v1/tenants/{users.tenant_id}/contacts/{lead.contact.id}"
        )
        assert response.status_code == 204, response.text
        db.expire_all()
        conversation = db.get(Conversation, lead.conversation.id)
        assert conversation is not None and conversation.contact_id is None
        assert count(db, Message, Message.conversation_id == lead.conversation.id) == 2
    finally:
        users.cleanup()
