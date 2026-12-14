"""Channel connection lifecycle, isolation and identity contracts.

D8: Many is switched off, so the signed transport, secret rotation and the staff
create route are gone. Connections are inserted directly, the way the native flow stores them."""

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.channels.secrets import encrypt_secret
from app.core.config import get_settings
from app.db.models import (
    AuditEvent,
    ChannelConnection,
    Contact,
    ContactIdentity,
    Conversation,
    Message,
)
from tests.conftest import build_test_settings, csrf_headers
from tests.helpers import make_bot, seeded_tenant


def _configure_channel_key(app: Any, key: str | None = None) -> str:
    generated = key or Fernet.generate_key().decode("ascii")
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        channel_secret_encryption_keys=SecretStr(generated),
        environment="test",
    )
    return generated


def _platform_call(client: Any, method: str, path: str, **kwargs: Any) -> Any:
    headers = kwargs.pop("headers", {})
    if method in {"POST", "PATCH", "DELETE"}:
        headers = {**csrf_headers(client), **headers}
    return client.request(method, f"/api/v1/platform{path}", headers=headers, **kwargs)


def _insert_connection(
    db: Session,
    tenant_id: UUID,
    bot_id: str,
    *,
    name: str = "Support WhatsApp",
    channel: str = "whatsapp",
    status: str = "active",
) -> UUID:
    """A native connection row, as the Meta connect flow stores it."""
    connection = ChannelConnection(
        tenant_id=tenant_id,
        bot_id=UUID(bot_id),
        channel=channel,
        display_name=name,
        mode="native",
        status=status,
        health_status="unknown",
    )
    db.add(connection)
    db.commit()
    return connection.id


def test_connection_lifecycle_audit_export_and_tenant_sanitization(
    app: Any, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    _configure_channel_key(app)
    users_a = seeded_tenant(app, db, prefix="channel-a", plan_label="business")
    users_b = seeded_tenant(app, db, prefix="channel-b", plan_label="business")
    bot_a = make_bot(users_a)
    bot_b = make_bot(users_b)
    staff = users_a.as_user("staff")
    connection_id = _insert_connection(db, users_a.tenant_id, bot_a["id"])
    connection = db.get(ChannelConnection, connection_id)
    assert connection is not None

    detail = _platform_call(staff, "GET", f"/channel-connections/{connection_id}")
    listing = _platform_call(staff, "GET", "/channel-connections")
    assert detail.status_code == listing.status_code == 200
    for response in (detail, listing):
        output = json.dumps(response.json())
        assert "secret_ciphertext" not in output
        assert "prev_secret_ciphertext" not in output

    client_channels = users_a.call("viewer", "GET", f"/api/v1/tenants/{users_a.tenant_id}/channels")
    assert client_channels.status_code == 200
    client_output = client_channels.json()["items"]
    assert len(client_output) == 1
    assert set(client_output[0]) == {
        "channel",
        "display_name",
        "status",
        "health_status",
        "last_event_at",
    }
    assert client_output[0]["display_name"] == "Support WhatsApp"

    # A staff action for tenant B cannot leak into tenant A's read model.
    _insert_connection(db, users_b.tenant_id, bot_b["id"], name="B Messenger", channel="messenger")
    client_channels_a_again = users_a.call(
        "admin", "GET", f"/api/v1/tenants/{users_a.tenant_id}/channels"
    )
    assert [item["display_name"] for item in client_channels_a_again.json()["items"]] == [
        "Support WhatsApp"
    ]
    hidden = users_a.call("viewer", "GET", f"/api/v1/tenants/{users_b.tenant_id}/channels")
    assert hidden.status_code == 404

    export = users_a.call("admin", "GET", f"/api/v1/tenants/{users_a.tenant_id}/data/export")
    assert export.status_code == 200
    export_text = export.text
    assert "secret_ciphertext" not in export_text
    assert "prev_secret_ciphertext" not in export_text
    assert len(export.json()["channel_connections"]) == 1

    updated = _platform_call(
        staff,
        "PATCH",
        f"/channel-connections/{connection_id}",
        json={"display_name": "Support number", "ai_enabled": False},
    )
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "Support number"
    assert updated.json()["ai_enabled"] is False
    paused = _platform_call(staff, "POST", f"/channel-connections/{connection_id}/pause")
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    resumed = _platform_call(staff, "POST", f"/channel-connections/{connection_id}/resume")
    assert resumed.status_code == 200 and resumed.json()["status"] == "active"

    audit_rows = list(
        db.scalars(select(AuditEvent).where(AuditEvent.target_type == "channel_connection"))
    )
    assert {row.action for row in audit_rows} >= {"channel_connection.updated"}
    assert "secret_ciphertext" not in caplog.text

    revoked = _platform_call(staff, "POST", f"/channel-connections/{connection_id}/revoke")
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    resume_revoked = _platform_call(staff, "POST", f"/channel-connections/{connection_id}/resume")
    assert resume_revoked.status_code == 409


def test_contact_identity_indexes_preserve_website_and_scope_channels(
    app: Any, db: Session
) -> None:
    _configure_channel_key(app)
    users = seeded_tenant(app, db, prefix="identity-scope", plan_label="business")
    bot = make_bot(users)
    key = Fernet.generate_key().decode("ascii")
    connection_ids = [uuid4(), uuid4()]
    connections = [
        ChannelConnection(
            id=connection_id,
            tenant_id=users.tenant_id,
            bot_id=UUID(bot["id"]),
            channel="whatsapp",
            display_name=f"WA {index}",
            many_base_url="https://many.example.test",
            secret_ciphertext=encrypt_secret(f"test-secret-{index}", key),
            health_status="unknown",
        )
        for index, connection_id in enumerate(connection_ids)
    ]
    contacts = [
        Contact(
            id=uuid4(),
            tenant_id=users.tenant_id,
            display_name=f"Contact {index}",
            email=f"contact-{index}-{users.tenant_id.hex[:8]}@example.test",
        )
        for index in range(4)
    ]
    db.add_all([*connections, *contacts])
    db.flush()

    first_website = ContactIdentity(
        id=uuid4(),
        tenant_id=users.tenant_id,
        contact_id=contacts[0].id,
        channel="website",
        external_id="website-visitor-one",
    )
    second_website = ContactIdentity(
        id=uuid4(),
        tenant_id=users.tenant_id,
        contact_id=contacts[1].id,
        channel="website",
        external_id="website-visitor-two",
    )
    db.add_all([first_website, second_website])
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(
                ContactIdentity(
                    id=uuid4(),
                    tenant_id=users.tenant_id,
                    contact_id=contacts[2].id,
                    channel="website",
                    external_id="website-visitor-one",
                )
            )
            db.flush()

    same_external_ids = [
        ContactIdentity(
            id=uuid4(),
            tenant_id=users.tenant_id,
            contact_id=contacts[index + 2].id,
            channel="whatsapp",
            external_id="same-external-contact",
            connection_id=connection_ids[index],
        )
        for index in range(2)
    ]
    db.add_all(same_external_ids)
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(
                ContactIdentity(
                    id=uuid4(),
                    tenant_id=users.tenant_id,
                    contact_id=contacts[2].id,
                    channel="whatsapp",
                    external_id="same-external-contact",
                    connection_id=connection_ids[0],
                )
            )
            db.flush()
    assert (
        db.scalar(
            select(ContactIdentity).where(
                ContactIdentity.channel == "website",
                ContactIdentity.external_id == "website-visitor-two",
            )
        )
        is not None
    )
    assert (
        db.scalar(
            select(ContactIdentity.id).where(
                ContactIdentity.external_id == "same-external-contact",
                ContactIdentity.connection_id == connection_ids[1],
            )
        )
        is not None
    )


def test_inbound_channel_message_dedupe_is_unique_per_conversation(app: Any, db: Session) -> None:
    users = seeded_tenant(app, db, prefix="channel-message-dedupe", plan_label="business")
    bot = make_bot(users)
    conversation = Conversation(
        tenant_id=users.tenant_id,
        bot_id=UUID(bot["id"]),
        channel="whatsapp",
        mode="ai",
        status="open",
        source="website",
    )
    db.add(conversation)
    db.flush()

    db.add(
        Message(
            tenant_id=users.tenant_id,
            bot_id=UUID(bot["id"]),
            conversation_id=conversation.id,
            sender_type="visitor",
            text="hello",
            channel_message_id="external-message-1",
        )
    )
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(
                Message(
                    tenant_id=users.tenant_id,
                    bot_id=UUID(bot["id"]),
                    conversation_id=conversation.id,
                    sender_type="visitor",
                    text="duplicate inbound",
                    channel_message_id="external-message-1",
                )
            )
            db.flush()

    # The partial index applies only to inbound visitor messages.
    db.add(
        Message(
            tenant_id=users.tenant_id,
            bot_id=UUID(bot["id"]),
            conversation_id=conversation.id,
            sender_type="ai",
            text="reply",
            channel_message_id="external-message-1",
        )
    )
    db.flush()
