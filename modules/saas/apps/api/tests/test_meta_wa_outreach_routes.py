"""D2b WhatsApp outreach routes (native, tenant-scoped): contacts and consent, templates
(draft, submit, sync, delete, preview, test send with the daily cap), QR codes, the signed
opt-in link and the public opt-in endpoint.

Adapted from Many `routes_whatsapp_outreach.py` behaviour plus the Business Mind rules: flag
off answers 404 before authentication, only Admin may call, another tenant's ids answer 404.
Every Meta answer comes from a MockGraphTransport; no network.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.meta.whatsapp.client as wa_client
from app.db.models import MetaChannelAccount
from app.meta.graph import GraphTimeoutError
from app.meta.graph.testing import MockGraphTransport
from app.meta.whatsapp.models import WhatsappConsent, WhatsappConsentEvent
from app.meta.whatsapp_outreach import opt_in, public
from app.meta.whatsapp_outreach import router as outreach_router
from app.meta.whatsapp_outreach.models import WhatsappQrCode, WhatsappTemplate
from tests.helpers import TenantUsers, audit_actions
from tests.test_meta_whatsapp_messaging import TOKEN, meta_settings, native_whatsapp

BASE = "/api/v1/tenants/{tid}/meta/whatsapp"
ATTEST = "I confirm these people gave permission to receive WhatsApp messages."


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockGraphTransport]:
    mock = MockGraphTransport()
    monkeypatch.setattr(wa_client, "transport_factory", lambda _config: mock)
    yield mock


class Org:
    def __init__(self, users: TenantUsers, account: MetaChannelAccount) -> None:
        self.users = users
        self.account = account
        self.base = BASE.format(tid=users.tenant_id)
        self.admin_id = UUID(users.users["admin"]["id"])

    def call(self, method: str, path: str, role: str = "admin", **kwargs: Any) -> Any:
        return self.users.call(role, method, self.base + path, **kwargs)

    @property
    def acc(self) -> str:
        return f"/accounts/{self.account.id}"


def org(app: Any, db: Session, prefix: str, phone: str = "100200300", **settings: Any) -> Org:
    users, _connection, account = native_whatsapp(
        app, db, prefix=prefix, phone=phone, settings=meta_settings(**settings)
    )
    return Org(users, account)


def two_orgs(app: Any, db: Session, prefix: str) -> tuple[Org, Org]:
    a = org(app, db, f"{prefix}-a")
    b = org(app, db, f"{prefix}-b", phone="100200399")
    return a, b


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


def import_csv(o: Org, csv_text: str, **extra: Any) -> Any:
    data = {"account_id": str(o.account.id), "attestation": ATTEST, **extra}
    return o.call(
        "POST",
        "/contacts/import",
        data=data,
        files={"file": ("contacts.csv", csv_text.encode(), "text/csv")},
    )


def add_contact(o: Org, wa: str = "16315551234", name: str = "Ada") -> str:
    response = import_csv(o, f"phone,name\n+{wa},{name}\n")
    assert response.status_code == 201, response.text
    listing = o.call("GET", f"/contacts?search={wa}").json()["items"]
    return str(listing[0]["id"])


def add_template(o: Org, name: str = "order_update", **body: Any) -> dict[str, Any]:
    payload = {
        "account_id": str(o.account.id),
        "name": name,
        "language": "en_US",
        "category": "UTILITY",
        "components": [{"type": "BODY", "text": "Hi {{1}}", "example": {"body_text": [["Ada"]]}}],
        **body,
    }
    response = o.call("POST", "/templates", json=payload)
    assert response.status_code == 201, response.text
    return dict(response.json())


ROUTES = [
    ("GET", "/contacts"),
    ("GET", "/contacts/{cid}"),
    ("POST", "/contacts/import"),
    ("POST", "/contacts/{cid}/grant"),
    ("POST", "/contacts/{cid}/revoke"),
    ("GET", "/templates"),
    ("POST", "/templates"),
    ("GET", "/templates/{tid}"),
    ("PATCH", "/templates/{tid}"),
    ("DELETE", "/templates/{tid}"),
    ("POST", "/templates/{tid}/submit"),
    ("POST", "/templates/{tid}/preview"),
    ("POST", "/templates/{tid}/test-send"),
    ("POST", "/accounts/{aid}/templates/sync"),
    ("POST", "/accounts/{aid}/opt-in-link"),
    ("GET", "/accounts/{aid}/qr-codes"),
    ("POST", "/accounts/{aid}/qr-codes"),
    ("GET", "/accounts/{aid}/qr-codes/{qid}/image"),
    ("DELETE", "/accounts/{aid}/qr-codes/{qid}"),
]


def _fill(path: str, **ids: Any) -> str:
    return path.format(**{key: ids.get(key, uuid4()) for key in ("cid", "tid", "aid", "qid")})


# --- Flag and roles ---------------------------------------------------------------------


def test_flag_off_every_route_is_404_before_authentication(app: Any, db: Session) -> None:
    o = org(app, db, "wo-off", meta_native_enabled=False)
    for method, path in ROUTES:
        url = _fill(path, aid=o.account.id)
        for role in ("admin", "viewer", "staff"):
            response = o.call(method, url, role=role, json={})
            assert response.status_code == 404, (role, method, url, response.text)
            assert response.json() == {"detail": "Not Found"}
    anonymous = TestClient(app)
    assert anonymous.get(o.base + "/contacts").status_code == 404
    token, _ = opt_in.issue(
        meta_settings(), tenant_id=o.users.tenant_id, account_id=o.account.id, salt="s"
    )
    response = anonymous.post(f"/api/meta/whatsapp/opt-in/{token}", json={"phone": "+1555"})
    assert response.status_code == 404 and response.json() == {"detail": "Not Found"}


def test_only_admin_may_call_and_anonymous_gets_401(app: Any, db: Session) -> None:
    o = org(app, db, "wo-roles")
    for role in ("editor", "viewer"):
        assert o.call("GET", "/contacts", role=role).status_code == 403
        assert o.call("GET", "/templates", role=role).status_code == 403
        assert o.call("GET", o.acc + "/qr-codes", role=role).status_code == 403
        response = o.call("POST", "/templates", role=role, json={})
        assert response.status_code == 403, response.text
    anonymous = TestClient(app)
    assert anonymous.get(o.base + "/contacts").status_code == 401
    assert anonymous.post(o.base + "/templates", json={}).status_code == 401


# --- Contacts and consent ---------------------------------------------------------------


def test_import_list_detail_grant_revoke_and_ledger(app: Any, db: Session) -> None:
    o = org(app, db, "wo-contacts")
    response = import_csv(
        o, "phone,name\n+16315551234,Ada\n+16315559999,Bob\n6315550000,Bad\n+16315551234,Ada\n"
    )
    assert response.status_code == 201, response.text
    assert response.json() == {"imported": 2, "created": 2, "deduplicated": 1, "invalid": 1}
    [audit] = audit_actions(db, "meta_whatsapp_outreach.contacts_imported", o.users.tenant_id)
    assert audit["metadata_json"]["imported"] == 2

    listing = o.call("GET", "/contacts").json()
    assert {row["wa_id"] for row in listing["items"]} == {"16315551234", "16315559999"}
    assert all(row["account_id"] == str(o.account.id) for row in listing["items"])
    assert all(row["marketing_consent"] == "opted_in" for row in listing["items"])
    page = o.call("GET", "/contacts?limit=1").json()
    assert len(page["items"]) == 1 and page["next_cursor"] is not None
    rest = o.call("GET", f"/contacts?limit=1&cursor={page['next_cursor']}").json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    assert rest["items"][0]["id"] != page["items"][0]["id"]
    found = o.call("GET", "/contacts?search=bob").json()["items"]
    assert [row["display_name"] for row in found] == ["Bob"]
    assert o.call("GET", "/contacts?search=%25").json()["items"] == []
    contact_id = found[0]["id"]

    revoked = o.call("POST", f"/contacts/{contact_id}/revoke", json={"proof": "Asked by phone"})
    assert revoked.status_code == 200 and revoked.json()["marketing_consent"] == "opted_out"
    assert o.call("GET", "/contacts?consent=opted_out").json()["items"][0]["id"] == contact_id
    blank = o.call("POST", f"/contacts/{contact_id}/grant", json={"proof": "   "})
    assert blank.status_code == 422 and code(blank) == "MANUAL_CONSENT_PROOF_REQUIRED"
    granted = o.call("POST", f"/contacts/{contact_id}/grant", json={"proof": "Signed form 42"})
    assert granted.status_code == 200 and granted.json()["consent_source"] == "manual"

    detail = o.call("GET", f"/contacts/{contact_id}").json()
    assert [e["event_type"] for e in detail["consent_history"]] == [
        "resubscribe",
        "revoke",
        "import",
    ]
    assert detail["consent_history"][0]["actor_user_id"] == str(o.admin_id)
    assert detail["consent_history"][0]["evidence"] == {"proof": "Signed form 42"}

    # A re-import never undoes the opt-out recorded by a later revoke.
    o.call("POST", f"/contacts/{contact_id}/revoke", json={"proof": "Asked again"})
    import_csv(o, "phone\n+16315559999\n")
    assert o.call("GET", f"/contacts/{contact_id}").json()["marketing_consent"] == "opted_out"


def test_import_validation_errors(app: Any, db: Session) -> None:
    o = org(app, db, "wo-import-bad")
    response = o.call(
        "POST",
        "/contacts/import",
        data={"account_id": str(o.account.id), "attestation": ATTEST},
        files={"file": ("x.csv", b"phone\n+\xff\n", "text/csv")},
    )
    assert response.status_code == 422 and code(response) == "IMPORT_CSV_MUST_BE_UTF8"
    missing = o.call(
        "POST",
        "/contacts/import",
        data={"account_id": str(o.account.id)},
        files={"file": ("x.csv", b"phone\n", "text/csv")},
    )
    assert missing.status_code == 422
    assert db.scalar(select(func.count(WhatsappConsent.id))) == 0


def test_contacts_are_tenant_isolated(app: Any, db: Session) -> None:
    a, b = two_orgs(app, db, "wo-ct")
    contact_id = add_contact(a)
    assert b.call("GET", "/contacts").json()["items"] == []
    for method, path, body in (
        ("GET", f"/contacts/{contact_id}", None),
        ("POST", f"/contacts/{contact_id}/grant", {"proof": "x"}),
        ("POST", f"/contacts/{contact_id}/revoke", {"proof": "x"}),
    ):
        response = b.call(method, path, json=body)
        assert response.status_code == 404, (path, response.text)
    assert b.call("GET", f"/contacts?account_id={a.account.id}").status_code == 404
    response = import_csv(b, "phone\n+16315550001\n", account_id=str(a.account.id))
    assert response.status_code == 404
    row = db.get(WhatsappConsent, UUID(contact_id))
    assert row is not None and row.marketing_consent == "opted_in"


# --- Templates --------------------------------------------------------------------------


def test_template_draft_edit_submit_and_conflicts(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    o = org(app, db, "wo-tpl")
    created = add_template(o)
    assert created["status"] == "draft" and created["category"] == "utility"
    assert created["account_id"] == str(o.account.id)
    dup = o.call(
        "POST",
        "/templates",
        json={
            "account_id": str(o.account.id),
            "name": "order_update",
            "language": "en_US",
            "category": "utility",
        },
    )
    assert dup.status_code == 409 and code(dup) == "TEMPLATE_NAME_TAKEN"
    bad = o.call(
        "POST",
        "/templates",
        json={
            "account_id": str(o.account.id),
            "name": "Bad Name",
            "language": "en",
            "category": "utility",
        },
    )
    assert bad.status_code == 422 and code(bad) == "TEMPLATE_NAME_INVALID"

    tid = created["id"]
    patched = o.call(
        "PATCH", f"/templates/{tid}", json={"components": [{"type": "BODY", "text": "Hello"}]}
    )
    assert patched.status_code == 200 and patched.json()["components"][0]["text"] == "Hello"
    assert o.call("GET", f"/templates/{tid}").json()["name"] == "order_update"

    graph.reply({"id": "meta-tpl-1", "status": "PENDING", "category": "UTILITY"})
    submitted = o.call("POST", f"/templates/{tid}/submit")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "pending"
    assert submitted.json()["meta_template_id"] == "meta-tpl-1"
    assert graph.last.path == "/900800/message_templates" and graph.last.token == TOKEN
    assert graph.last.json["category"] == "UTILITY" and graph.last.json["name"] == "order_update"
    assert TOKEN not in submitted.text

    again = o.call("POST", f"/templates/{tid}/submit")
    assert again.status_code == 409 and code(again) == "TEMPLATE_NOT_SUBMITTABLE"
    locked = o.call("PATCH", f"/templates/{tid}", json={"name": "other_name"})
    assert locked.status_code == 409 and code(locked) == "TEMPLATE_NOT_EDITABLE"

    other = add_template(o, "second_one")
    graph.reply({"error": {"message": f"bad {TOKEN}", "code": 100}}, status_code=400)
    failed = o.call("POST", f"/templates/{other['id']}/submit")
    assert failed.status_code == 502 and code(failed) == "META_REQUEST_FAILED"
    assert TOKEN not in failed.text
    assert o.call("GET", f"/templates/{other['id']}").json()["status"] == "draft"
    assert len(audit_actions(db, "meta_whatsapp_outreach.template_submitted")) == 1


def test_template_sync_list_filter_and_delete(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    o = org(app, db, "wo-tsync")
    draft = add_template(o, "local_draft")
    graph.reply(
        {
            "data": [
                {
                    "id": "m-1",
                    "name": "promo",
                    "language": "ar",
                    "category": "MARKETING",
                    "status": "APPROVED",
                    "components": [{"type": "BODY", "text": "Offer"}],
                },
                {
                    "id": "m-2",
                    "name": "promo",
                    "language": "en_US",
                    "category": "MARKETING",
                    "status": "REJECTED",
                    "rejected_reason": "INVALID_FORMAT",
                    "components": [],
                },
            ]
        }
    )
    synced = o.call("POST", o.acc + "/templates/sync")
    assert synced.status_code == 202 and synced.json() == {"created": 2, "updated": 0}
    assert graph.last.method == "GET" and graph.last.path == "/900800/message_templates"
    approved = o.call("GET", "/templates?template_status=approved").json()["items"]
    assert [(t["name"], t["language"]) for t in approved] == [("promo", "ar")]
    rejected = o.call("GET", "/templates?template_status=rejected").json()["items"]
    assert rejected[0]["rejection_reason"] == "INVALID_FORMAT"

    # A local draft is deleted without asking Meta.
    calls = len(graph.calls)
    assert o.call("DELETE", f"/templates/{draft['id']}").json()["status"] == "deleted"
    assert len(graph.calls) == calls
    names = {t["name"] for t in o.call("GET", "/templates").json()["items"]}
    assert names == {"promo"}

    # A Meta template is deleted by name: every language goes.
    graph.reply({"success": True})
    deleted = o.call("DELETE", f"/templates/{approved[0]['id']}")
    assert deleted.status_code == 200
    delete_call = graph.calls[-1]
    assert delete_call.method == "DELETE" and delete_call.params == {"name": "promo"}
    assert o.call("GET", "/templates").json()["items"] == []
    statuses = set(db.scalars(select(WhatsappTemplate.status)))
    assert statuses == {"deleted"}
    # Deleting again is a quiet no-op; a deleted name may be drafted again.
    assert o.call("DELETE", f"/templates/{approved[0]['id']}").status_code == 200
    redraft = add_template(o, "promo", language="ar")
    assert redraft["id"] == approved[0]["id"] and redraft["status"] == "draft"

    graph.reply({"error": {"message": "down", "code": 1}}, status_code=500)
    failed = o.call("POST", o.acc + "/templates/sync")
    assert failed.status_code == 502


def test_template_preview(app: Any, db: Session) -> None:
    o = org(app, db, "wo-prev")
    template = add_template(o)
    ok = o.call("POST", f"/templates/{template['id']}/preview", json={"variables": ["Ada"]})
    assert ok.status_code == 200
    assert ok.json() == {
        "components": [{"type": "body", "parameters": [{"type": "text", "text": "Ada"}]}]
    }
    by_key = o.call("POST", f"/templates/{template['id']}/preview", json={"variables": {"1": 7}})
    assert by_key.json()["components"][0]["parameters"][0]["text"] == "7"
    wrong = o.call("POST", f"/templates/{template['id']}/preview", json={"variables": []})
    assert wrong.status_code == 422 and code(wrong) == "TEMPLATE_VARIABLE_COUNT_MISMATCH"


def test_templates_are_tenant_isolated(app: Any, db: Session, graph: MockGraphTransport) -> None:
    a, b = two_orgs(app, db, "wo-tt")
    template = add_template(a)
    tid = template["id"]
    assert b.call("GET", "/templates").json()["items"] == []
    assert b.call("GET", f"/templates?account_id={a.account.id}").status_code == 404
    for method, path, body in (
        ("GET", f"/templates/{tid}", None),
        ("PATCH", f"/templates/{tid}", {"name": "stolen"}),
        ("DELETE", f"/templates/{tid}", None),
        ("POST", f"/templates/{tid}/submit", None),
        ("POST", f"/templates/{tid}/preview", {"variables": ["x"]}),
        ("POST", f"/templates/{tid}/test-send", {"contact_id": str(uuid4()), "variables": ["x"]}),
        ("POST", f"/accounts/{a.account.id}/templates/sync", None),
    ):
        response = b.call(method, path, json=body)
        assert response.status_code == 404, (method, path, response.text)
    created = b.call(
        "POST",
        "/templates",
        json={
            "account_id": str(a.account.id),
            "name": "x_y",
            "language": "en",
            "category": "utility",
        },
    )
    assert created.status_code == 404
    assert graph.calls == []
    row = db.get(WhatsappTemplate, UUID(tid))
    assert row is not None and row.name == "order_update" and row.status == "draft"


# --- Test send --------------------------------------------------------------------------


def _approved(db: Session, template: dict[str, Any], **values: Any) -> None:
    row = db.get(WhatsappTemplate, UUID(template["id"]))
    assert row is not None
    row.status = values.get("status", "approved")
    db.commit()


def test_test_send_needs_manual_proof_and_sends_once(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    o = org(app, db, "wo-send")
    template = add_template(o)
    _approved(db, template)
    contact_id = add_contact(o)
    url = f"/templates/{template['id']}/test-send"
    body = {"contact_id": contact_id, "variables": ["Ada"]}

    # Imported consent is not a manual proof.
    response = o.call("POST", url, json=body)
    assert response.status_code == 409 and code(response) == "MANUAL_CONSENT_PROOF_REQUIRED"
    o.call("POST", f"/contacts/{contact_id}/grant", json={"proof": "I own this test number"})

    graph.reply({"messages": [{"id": "wamid.TEST1"}]})
    sent = o.call("POST", url, json=body)
    assert sent.status_code == 200, sent.text
    assert sent.json() == {
        "accepted": True,
        "reason_code": None,
        "provider_message_id": "wamid.TEST1",
    }
    assert graph.last.path == "/100200300/messages"
    assert graph.last.json["template"]["name"] == "order_update"
    assert graph.last.json["template"]["components"] == [
        {"type": "body", "parameters": [{"type": "text", "text": "Ada"}]}
    ]
    assert graph.last.json["to"] == "16315551234"
    [audit] = audit_actions(db, "meta_whatsapp_outreach.template_test_sent")
    assert "16315551234" not in str(audit["metadata_json"])

    # A timeout is reported as unknown delivery and never retried.
    graph.fail(GraphTimeoutError("slow"))
    unknown = o.call("POST", url, json=body)
    assert unknown.json() == {
        "accepted": False,
        "reason_code": "delivery_unknown",
        "provider_message_id": None,
    }
    assert graph.pending == 0

    missing_value = o.call("POST", url, json={"contact_id": contact_id, "variables": []})
    assert missing_value.status_code == 422
    calls = len(graph.calls)
    _approved(db, template, status="paused")
    paused = o.call("POST", url, json=body)
    assert paused.status_code == 409 and code(paused) == "TEMPLATE_PAUSED"
    o.account.settings = {"outreach_paused": True}
    _approved(db, template)
    stopped = o.call("POST", url, json=body)
    assert stopped.status_code == 409 and code(stopped) == "OUTREACH_PAUSED"
    o.call("POST", f"/contacts/{contact_id}/revoke", json={"proof": "No more"})
    refused = o.call("POST", url, json=body)
    assert refused.status_code == 409 and code(refused) == "MANUAL_CONSENT_PROOF_REQUIRED"
    assert len(graph.calls) == calls


def test_test_send_daily_cap_counts_every_attempt(
    app: Any, db: Session, graph: MockGraphTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outreach_router, "TEST_SEND_DAILY_LIMIT", 2)
    a, b = two_orgs(app, db, "wo-cap")
    template = add_template(a)
    body = {"contact_id": str(uuid4()), "variables": ["Ada"]}
    url = f"/templates/{template['id']}/test-send"
    assert a.call("POST", url, json=body).status_code == 404  # unknown contact, still counted
    assert a.call("POST", url, json=body).status_code == 404
    capped = a.call("POST", url, json=body)
    assert capped.status_code == 429 and code(capped) == "TEST_SEND_DAILY_LIMIT"
    # The cap belongs to one organization.
    other = add_template(b)
    response = b.call("POST", f"/templates/{other['id']}/test-send", json=body)
    assert response.status_code == 404
    assert graph.calls == []


# --- QR codes ---------------------------------------------------------------------------


def _with_keywords(db: Session, o: Org, **extra: Any) -> None:
    o.account.settings = {
        "opt_in_keywords": ["START"],
        "display_phone_number": "+1 555-010-0100",
        **extra,
    }
    db.commit()


def test_qr_create_list_image_delete(app: Any, db: Session, graph: MockGraphTransport) -> None:
    o = org(app, db, "wo-qr")
    refused = o.call("POST", o.acc + "/qr-codes", json={"label": "Table 5", "tag": "T5"})
    assert refused.status_code == 409 and code(refused) == "OPT_IN_KEYWORDS_NOT_CONFIGURED"
    _with_keywords(db, o)
    graph.reply(
        {
            "code": "ABC123",
            "prefilled_message": "START T5",
            "deep_link_url": "https://wa.me/message/ABC123",
        }
    )
    created = o.call("POST", o.acc + "/qr-codes", json={"label": "Table 5", "tag": "T5"})
    assert created.status_code == 201, created.text
    qr = created.json()
    assert qr["prefilled_message"] == "START T5" and qr["code"] == "ABC123"
    assert graph.last.path == "/100200300/message_qrdls"
    assert graph.last.json == {"prefilled_message": "START T5", "generate_qr_image": "SVG"}
    dup = o.call("POST", o.acc + "/qr-codes", json={"label": "Dup", "tag": "t5"})
    assert dup.status_code == 409 and code(dup) == "QR_TAG_IN_USE"
    invalid = o.call("POST", o.acc + "/qr-codes", json={"label": "Bad", "tag": "bad tag"})
    assert invalid.status_code == 422 and code(invalid) == "QR_TAG_INVALID"
    assert [row["id"] for row in o.call("GET", o.acc + "/qr-codes").json()["items"]] == [qr["id"]]

    graph.reply({"data": [{"code": "ABC123", "qr_image_url": "https://scontent.example/qr.png"}]})
    image = o.call("GET", o.acc + f"/qr-codes/{qr['id']}/image?format=PNG")
    assert image.json() == {"format": "PNG", "qr_image_url": "https://scontent.example/qr.png"}
    assert str(graph.last.params["fields"]).endswith("qr_image_url.format(PNG)")
    graph.reply({"data": [{"code": "ABC123", "qr_image_url": "javascript:alert(1)"}]})
    assert o.call("GET", o.acc + f"/qr-codes/{qr['id']}/image").status_code == 502

    graph.reply({"error": {"message": "nope", "code": 2}}, status_code=500)
    assert o.call("DELETE", o.acc + f"/qr-codes/{qr['id']}").status_code == 502
    graph.reply({"success": True})
    deleted = o.call("DELETE", o.acc + f"/qr-codes/{qr['id']}")
    assert deleted.status_code == 200 and deleted.json()["status"] == "deleted"
    assert graph.last.method == "DELETE" and graph.last.path.endswith("/message_qrdls/ABC123")
    assert o.call("GET", o.acc + "/qr-codes").json()["items"] == []
    row = db.get(WhatsappQrCode, UUID(qr["id"]))
    assert row is not None and row.deleted_at is not None  # kept for the audit trail
    assert o.call("DELETE", o.acc + f"/qr-codes/{qr['id']}").status_code == 404
    assert len(audit_actions(db, "meta_whatsapp_outreach.qr_code_deleted")) == 1


def test_qr_codes_are_tenant_isolated(app: Any, db: Session, graph: MockGraphTransport) -> None:
    a, b = two_orgs(app, db, "wo-qrt")
    _with_keywords(db, a)
    _with_keywords(db, b)
    graph.reply({"code": "QA1", "deep_link_url": "https://wa.me/message/QA1"})
    qr_id = a.call("POST", a.acc + "/qr-codes", json={"label": "A"}).json()["id"]
    calls = len(graph.calls)
    for method, path, body in (
        ("GET", a.acc + "/qr-codes", None),
        ("POST", a.acc + "/qr-codes", {"label": "B"}),
        ("GET", a.acc + f"/qr-codes/{qr_id}/image", None),
        ("DELETE", a.acc + f"/qr-codes/{qr_id}", None),
        ("GET", b.acc + f"/qr-codes/{qr_id}/image", None),
        ("DELETE", b.acc + f"/qr-codes/{qr_id}", None),
        ("POST", a.acc + "/opt-in-link", None),
    ):
        response = b.call(method, path, json=body)
        assert response.status_code == 404, (method, path, response.text)
    assert len(graph.calls) == calls
    assert b.call("GET", b.acc + "/qr-codes").json()["items"] == []


# --- Opt-in link and public opt-in ------------------------------------------------------


def _token(url: str) -> str:
    return url.rsplit("/opt-in/", 1)[1]


def test_opt_in_link_issue_rotate_and_public_opt_in(app: Any, db: Session) -> None:
    o = org(app, db, "wo-link")
    refused = o.call("POST", o.acc + "/opt-in-link")
    assert refused.status_code == 409 and code(refused) == "OPT_IN_KEYWORD_REQUIRED"
    _with_keywords(db, o)
    first = o.call("POST", o.acc + "/opt-in-link")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["url"].startswith("http://localhost:3000/opt-in/wa1.")
    assert body["rotated"] is False and body["older_links_revoked"] is False
    token = _token(body["url"])
    # Issuing again (no rotation) keeps older links valid.
    second = _token(o.call("POST", o.acc + "/opt-in-link").json()["url"])

    anonymous = TestClient(app)
    public_url = "/api/meta/whatsapp/opt-in/{}"
    accepted = anonymous.post(public_url.format(token), json={"phone": "+16315551234"})
    assert accepted.status_code == 202, accepted.text
    assert accepted.json() == {
        "accepted": True,
        "message": "Open WhatsApp and send the prepared message to confirm opt-in.",
        "click_to_chat_url": "https://wa.me/15550100100?text=START",
    }
    # Same answer for a number that is already known.
    again = anonymous.post(public_url.format(second), json={"phone": "+16315551234"})
    assert again.json() == accepted.json()
    row = db.scalar(select(WhatsappConsent).where(WhatsappConsent.wa_id == "16315551234"))
    assert row is not None and row.marketing_consent == "unknown"  # not active until WhatsApp
    events = list(
        db.scalars(select(WhatsappConsentEvent).where(WhatsappConsentEvent.consent_id == row.id))
    )
    assert [e.event_type for e in events] == ["opt_in_unverified", "opt_in_unverified"]
    evidence = events[0].evidence
    assert events[0].source == "web_form" and len(evidence["ip_sha256"]) == 64
    assert set(evidence) == {
        "ip_sha256",
        "user_agent",
        "request_path",
        "submitted_at",
        "account_id",
        "token_expires_at",
    }
    assert token not in str(evidence)

    bad_phone = anonymous.post(public_url.format(token), json={"phone": "6315551234"})
    assert bad_phone.status_code == 422 and code(bad_phone) == "PHONE_INVALID"

    rotated = o.call("POST", o.acc + "/opt-in-link", json={"rotate": True}).json()
    assert rotated["rotated"] is True and rotated["older_links_revoked"] is True
    for old in (token, second):
        gone = anonymous.post(public_url.format(old), json={"phone": "+16315551234"})
        assert gone.status_code == 404 and code(gone) == "NOT_FOUND"
    fresh = anonymous.post(
        public_url.format(_token(rotated["url"])), json={"phone": "+16315550002"}
    )
    assert fresh.status_code == 202
    assert len(audit_actions(db, "meta_whatsapp_outreach.opt_in_link_issued")) == 3


def test_public_opt_in_refuses_bad_expired_or_disconnected_links(app: Any, db: Session) -> None:
    o = org(app, db, "wo-pub")
    _with_keywords(db, o)
    token = _token(o.call("POST", o.acc + "/opt-in-link").json()["url"])
    anonymous = TestClient(app)
    phone = {"phone": "+16315551234"}

    def post(value: str) -> Any:
        return anonymous.post(f"/api/meta/whatsapp/opt-in/{value}", json=phone)

    db.refresh(o.account)
    salt = str(o.account.settings["opt_in_link_salt"])
    expired, _ = opt_in.issue(
        meta_settings(),
        tenant_id=o.users.tenant_id,
        account_id=o.account.id,
        salt=salt,
        now=datetime.now(UTC) - timedelta(days=31),
    )
    other_tenant, _ = opt_in.issue(
        meta_settings(), tenant_id=uuid4(), account_id=o.account.id, salt=salt
    )
    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    for value in ("garbage", "wa1.zz.1.x", expired, other_tenant, tampered):
        response = post(value)
        assert response.status_code == 404, (value, response.text)

    # Keywords removed: the link is disabled (Many's 409).
    o.account.settings = {**o.account.settings, "opt_in_keywords": []}
    db.commit()
    disabled = post(token)
    assert disabled.status_code == 409 and code(disabled) == "OPT_IN_KEYWORD_REQUIRED"
    o.account.settings = {**o.account.settings, "opt_in_keywords": ["START"]}
    o.account.status = "disconnected"
    db.commit()
    assert post(token).status_code == 404
    assert db.scalar(select(func.count(WhatsappConsentEvent.id))) == 0


def test_public_opt_in_rate_limits(app: Any, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    o = org(app, db, "wo-rl")
    _with_keywords(db, o)
    token = _token(o.call("POST", o.acc + "/opt-in-link").json()["url"])
    anonymous = TestClient(app)
    monkeypatch.setattr(public, "IP_LIMIT", 2)
    url = f"/api/meta/whatsapp/opt-in/{token}"
    assert anonymous.post(url, json={"phone": "+16315551234"}).status_code == 202
    # Bad tokens count against the same IP budget.
    assert (
        anonymous.post("/api/meta/whatsapp/opt-in/garbage", json={"phone": "+1"}).status_code == 404
    )
    limited = anonymous.post(url, json={"phone": "+16315551234"})
    assert limited.status_code == 429 and code(limited) == "RATE_LIMITED"
    monkeypatch.setattr(public, "IP_LIMIT", 100)
    monkeypatch.setattr(public, "ACCOUNT_LIMIT", 1)
    assert anonymous.post(url, json={"phone": "+16315551234"}).status_code == 429
