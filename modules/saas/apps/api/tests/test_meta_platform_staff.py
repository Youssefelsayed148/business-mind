"""D4b: /platform staff pages on native data (`/api/v1/platform/meta/...`).

Ported meaning of Many `routes_dashboard.py` (overview, leads, CSV export, logs) and
`routes_messages.py` (failed messages and retry), now staff-only like the other platform routes:
client members get 403, anonymous 401, and the whole group answers 404 to staff while
META_NATIVE_ENABLED is off. Synthetic data only; no Meta call.
"""

import csv
import io
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import AuditEvent, ChannelConnection, Contact, Job, Message
from app.meta.webhooks.models import MetaWebhookDelivery
from tests.helpers import audit_actions
from tests.test_meta_leads_overview import (
    channel_lead,
    delegated_channel,
    delivery,
    flag_on,
    native_channel,
    tenant_with_bot,
)

P = "/api/v1/platform/meta"
GETS = (
    f"{P}/overview",
    f"{P}/leads",
    f"{P}/leads/export.csv?tenant_id={uuid4()}",
    f"{P}/messages",
    f"{P}/logs",
)
RETRY = f"{P}/messages/{uuid4()}/retry"


def test_staff_routes_deny_client_members_and_anonymous_and_hide_while_off(
    app: FastAPI, db: Session
) -> None:
    users, _bot = tenant_with_bot(app, db, "staff-auth")
    try:
        body = {"tenant_id": str(users.tenant_id)}
        # Flag off: client members still get 403, staff gets 404.
        for role in ("admin", "editor", "viewer"):
            for path in GETS:
                assert users.call(role, "GET", path).status_code == 403, (role, path)
            assert users.call(role, "POST", RETRY, json=body).status_code == 403
        for path in GETS:
            response = users.call("staff", "GET", path)
            assert response.status_code == 404, path
            assert response.json() == {"detail": "Not Found"}
        assert users.call("staff", "POST", RETRY, json=body).status_code == 404

        flag_on(app)
        for role in ("admin", "viewer"):
            for path in GETS:
                assert users.call(role, "GET", path).status_code == 403, (role, path)
            assert users.call(role, "POST", RETRY, json=body).status_code == 403
        with TestClient(app) as anonymous:
            for path in GETS:
                assert anonymous.get(path).status_code == 401, path
        assert users.call("staff", "GET", f"{P}/overview").status_code == 200
    finally:
        users.cleanup()


def test_channels_overview_spans_organizations(app: FastAPI, db: Session) -> None:
    a, a_bot = tenant_with_bot(app, db, "staff-ov-a")
    b, b_bot = tenant_with_bot(app, db, "staff-ov-b")
    try:
        flag_on(app)
        a_wa = native_channel(db, a.tenant_id, a_bot, channel="whatsapp")
        channel_lead(db, a_wa.connection, "16660000001", inbound=3, sent=2, failed=1)
        channel_lead(db, delegated_channel(db, a.tenant_id, a_bot), "16660000002", inbound=9)
        b_ig = native_channel(db, b.tenant_id, b_bot, channel="instagram")
        channel_lead(db, b_ig.connection, "17841400000000777", inbound=1, sent=1)
        db.commit()

        response = a.call("staff", "GET", f"{P}/overview?days=7")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["window_days"] == 7
        orgs = {row["organization"]["id"]: row for row in body["organizations"]}
        assert orgs[str(a.tenant_id)] | {"organization": None} == {
            "organization": None,
            "accounts": 1,
            "messages_in": 3,
            "messages_out": 3,
            "failed_sends": 1,
            "new_leads": 1,
        }
        assert orgs[str(b.tenant_id)]["messages_in"] == 1
        assert orgs[str(b.tenant_id)]["organization"]["name"].startswith("Org staff-ov-b-")
        totals = body["totals"]
        assert totals["messages_in"] >= 4 and totals["organizations"] >= 2
        assert {row["channel"] for row in body["channels"]} == {
            "whatsapp",
            "messenger",
            "instagram",
        }
        assert "customer text" not in response.text
        assert a.call("staff", "GET", f"{P}/overview?days=0").status_code == 422
    finally:
        a.cleanup()
        b.cleanup()


def test_leads_list_filters_and_csv_export(app: FastAPI, db: Session) -> None:
    a, a_bot = tenant_with_bot(app, db, "staff-leads-a")
    b, b_bot = tenant_with_bot(app, db, "staff-leads-b")
    try:
        flag_on(app)
        wa = native_channel(db, a.tenant_id, a_bot, channel="whatsapp", name="Main number")
        fb = native_channel(db, a.tenant_id, a_bot, channel="messenger", name="Acme Page")
        channel_lead(db, wa.connection, "17770000001", name="=cmd|calc")
        channel_lead(db, fb.connection, "7770000002", name="Page Person")
        channel_lead(db, delegated_channel(db, a.tenant_id, a_bot), "17770000003", name="Many")
        db.add(Contact(tenant_id=a.tenant_id, display_name="Typed", email="t@example.com"))
        b_wa = native_channel(db, b.tenant_id, b_bot, channel="whatsapp")
        channel_lead(db, b_wa.connection, "17770000009", name="Other Org")
        db.commit()

        def names(query: str) -> set[str]:
            response = a.call("staff", "GET", f"{P}/leads?{query}")
            assert response.status_code == 200, response.text
            return {row["display_name"] for row in response.json()["leads"]}

        assert names(f"tenant_id={a.tenant_id}") == {"=cmd|calc", "Page Person"}
        assert names(f"tenant_id={a.tenant_id}&channel=messenger") == {"Page Person"}
        assert names(f"tenant_id={a.tenant_id}&q=7770000002") == {"Page Person"}
        assert names(f"tenant_id={a.tenant_id}&q=%25") == set()
        assert names(f"tenant_id={b.tenant_id}") == {"Other Org"}
        listed = a.call("staff", "GET", f"{P}/leads?tenant_id={a.tenant_id}&channel=whatsapp")
        lead = listed.json()["leads"][0]
        assert listed.json()["total"] == 1
        assert lead["organization"]["id"] == str(a.tenant_id)
        assert lead["identities"][0] | {"first_seen": None} == {
            "channel": "whatsapp",
            "external_id": "17770000001",
            "account_name": "Main number",
            "first_seen": None,
        }
        assert a.call("staff", "GET", f"{P}/leads?channel=sms").status_code == 422

        export = f"{P}/leads/export.csv"
        assert a.call("staff", "GET", export).status_code == 422
        assert a.call("staff", "GET", f"{export}?tenant_id={uuid4()}").status_code == 404
        response = a.call("staff", "GET", f"{export}?tenant_id={a.tenant_id}")
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/csv")
        rows = list(csv.reader(io.StringIO(response.text)))
        assert rows[0] == [
            "contact_id",
            "display_name",
            "email",
            "phone",
            "channel",
            "user_id",
            "account",
            "first_seen",
            "last_seen",
        ]
        by_user = {row[5]: row for row in rows[1:]}
        assert set(by_user) == {"17770000001", "7770000002"}
        assert by_user["17770000001"][1] == "'=cmd|calc"
        assert by_user["7770000002"][6] == "Acme Page"
        only_fb = a.call("staff", "GET", f"{export}?tenant_id={a.tenant_id}&channel=messenger")
        assert len(list(csv.reader(io.StringIO(only_fb.text)))) == 2
        exported = audit_actions(db, "meta.leads.exported", a.tenant_id)
        assert len(exported) == 2
    finally:
        a.cleanup()
        b.cleanup()


def failed_message(app: FastAPI, db: Session, prefix: str) -> tuple[Any, Any, Message]:
    users, bot = tenant_with_bot(app, db, prefix)
    wa = native_channel(db, users.tenant_id, bot, channel="whatsapp")
    lead = channel_lead(db, wa.connection, "18880000001", sent=1, failed=1)
    db.commit()
    return users, wa, lead.outbound[-1]


def test_messages_list_outbound_without_text(app: FastAPI, db: Session) -> None:
    flag_on(app)
    users, wa, failed = failed_message(app, db, "staff-msg")
    try:
        response = users.call("staff", "GET", f"{P}/messages?tenant_id={users.tenant_id}")
        assert response.status_code == 200, response.text
        rows = response.json()["messages"]
        assert {row["delivery_status"] for row in rows} == {"delivered", "failed"}
        assert all(row["sender_type"] == "ai" for row in rows)
        assert "private bot reply" not in response.text and "customer text" not in response.text
        only_failed = users.call(
            "staff", "GET", f"{P}/messages?tenant_id={users.tenant_id}&status=failed"
        ).json()["messages"]
        assert [row["id"] for row in only_failed] == [str(failed.id)]
        assert only_failed[0]["retryable"] is True
        assert only_failed[0]["error_code"] == "meta_131047"
        assert only_failed[0]["account_name"] == wa.account.display_name
        bad = users.call("staff", "GET", f"{P}/messages?status=lost")
        assert bad.status_code == 422
    finally:
        users.cleanup()


def test_retry_requeues_a_failed_native_send_for_its_own_tenant(app: FastAPI, db: Session) -> None:
    flag_on(app)
    users, wa, failed = failed_message(app, db, "staff-retry")
    other, _other_bot = tenant_with_bot(app, db, "staff-retry-b")
    try:
        url = f"{P}/messages/{failed.id}/retry"
        # Another organization's id: 404, nothing changes.
        wrong = users.call("staff", "POST", url, json={"tenant_id": str(other.tenant_id)})
        assert wrong.status_code == 404
        assert users.call("staff", "POST", url, json={}).status_code == 422
        no_csrf = users.as_user("staff").post(url, json={"tenant_id": str(users.tenant_id)})
        assert no_csrf.status_code == 403
        db.execute(
            update(ChannelConnection)
            .where(ChannelConnection.id == wa.connection.id)
            .values(status="paused")
        )
        db.commit()
        paused = users.call("staff", "POST", url, json={"tenant_id": str(users.tenant_id)})
        assert paused.status_code == 409
        assert paused.json()["error"]["code"] == "CONNECTION_PAUSED"
        db.execute(
            update(ChannelConnection)
            .where(ChannelConnection.id == wa.connection.id)
            .values(status="active")
        )
        db.commit()

        response = users.call("staff", "POST", url, json={"tenant_id": str(users.tenant_id)})
        assert response.status_code == 200, response.text
        assert response.json()["message"]["delivery_status"] == "pending"
        db.expire_all()
        row = db.get(Message, failed.id)
        assert (row.delivery_status, row.error_code) == ("pending", None)
        jobs = list(
            db.scalars(
                select(Job).where(
                    Job.tenant_id == users.tenant_id,
                    Job.type == "channel_send",
                    Job.payload["message_id"].astext == str(failed.id),
                )
            )
        )
        assert len(jobs) == 1 and jobs[0].status == "pending"
        system = db.scalars(
            select(Message).where(
                Message.conversation_id == failed.conversation_id,
                Message.sender_type == "system",
            )
        ).all()
        assert len(system) == 1
        [audit] = audit_actions(db, "meta.message.retried", users.tenant_id)
        assert audit["metadata_json"]["previous_error"] == "meta_131047"
        assert audit["metadata_json"]["by"] == "platform_staff"

        again = users.call("staff", "POST", url, json={"tenant_id": str(users.tenant_id)})
        assert again.status_code == 409
        assert again.json()["error"]["code"] == "NOT_RETRYABLE"
    finally:
        users.cleanup()
        other.cleanup()


def test_logs_show_meta_audits_and_webhook_failures(app: FastAPI, db: Session) -> None:
    flag_on(app)
    users, bot = tenant_with_bot(app, db, "staff-logs")
    other, _other_bot = tenant_with_bot(app, db, "staff-logs-b")
    try:
        wa = native_channel(db, users.tenant_id, bot, channel="whatsapp")
        for action in ("meta.grant.recorded", "meta_whatsapp.send_failed", "metadata.updated"):
            db.add(
                AuditEvent(
                    id=uuid4(), tenant_id=users.tenant_id, action=action, metadata_json={"n": 1}
                )
            )
        db.add(
            AuditEvent(
                id=uuid4(),
                tenant_id=users.tenant_id,
                action="meta.compliance.deauthorized",
                metadata_json={},
            )
        )
        db.add(AuditEvent(id=uuid4(), tenant_id=other.tenant_id, action="meta.grant.recorded"))
        broken = delivery(db, wa.account, {"from": "19990000001", "text": {"body": "hi"}})
        broken.status = "failed"
        broken.error = "routing_error"
        broken.attempts = 3
        delivery(db, wa.account, {"from": "19990000002"})
        db.commit()
        base = f"{P}/logs?tenant_id={users.tenant_id}"

        response = users.call("staff", "GET", base)
        assert response.status_code == 200, response.text
        logs = response.json()["logs"]
        events = {(row["source"], row["event_type"], row["level"]) for row in logs}
        assert events == {
            ("audit", "meta.grant.recorded", "info"),
            ("audit", "meta_whatsapp.send_failed", "error"),
            ("audit", "meta.compliance.deauthorized", "warning"),
            ("webhook", "webhook.message.failed", "error"),
        }
        webhook = next(row for row in logs if row["source"] == "webhook")
        assert webhook["metadata"]["error"] == "routing_error"
        assert webhook["metadata"]["attempts"] == 3
        assert webhook["organization"]["id"] == str(users.tenant_id)
        assert "19990000001" not in response.text and "hi" not in str(webhook["metadata"])

        errors = users.call("staff", "GET", f"{base}&level=error").json()["logs"]
        assert {row["event_type"] for row in errors} == {
            "meta_whatsapp.send_failed",
            "webhook.message.failed",
        }
        audits_only = users.call("staff", "GET", f"{base}&source=audit").json()["logs"]
        assert {row["source"] for row in audits_only} == {"audit"} and len(audits_only) == 3
        hooks = users.call("staff", "GET", f"{base}&source=webhook&level=info").json()["logs"]
        assert hooks == []
        assert users.call("staff", "GET", f"{base}&level=debug").status_code == 422
        stored = db.get(MetaWebhookDelivery, broken.id)
        assert stored.payload is not None
    finally:
        users.cleanup()
        other.cleanup()
