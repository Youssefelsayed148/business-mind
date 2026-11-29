import json
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest

from app.integrations.meta.whatsapp_management_client import WhatsappManagementClient, WhatsappManagementResult
from app.integrations.meta.whatsapp_webhooks import ParsedWhatsappMessageEvent
from app.models.user import User
from app.models.whatsapp_account import WhatsappAccount
from app.models.whatsapp_consent_event import WhatsappConsentEvent
from app.models.whatsapp_contact import WhatsappContact
from app.models.whatsapp_qr_code import WhatsappQrCode
from app.models.workspace import Workspace
from app.services import whatsapp_qr_service as qr
from app.services.whatsapp_webhook_service import process_inbound_whatsapp_event
from tests.conftest import skip_if_no_db


def _client(handler) -> WhatsappManagementClient:
    client = WhatsappManagementClient(base_url="https://graph.test/v99.0")
    client._client.close()
    client._client = httpx.Client(transport=httpx.MockTransport(handler), timeout=30.0)
    return client


class FakeClient:
    def __init__(self, create=None, delete=None):
        self._create, self._delete = create, delete
        self.created, self.deleted = [], []
        self._n = 0

    def create_qr_code(self, token, phone_number_id, prefilled, image_format="SVG"):
        self.created.append((phone_number_id, prefilled))
        self._n += 1
        code = f"ABCDEFGHIJKL{self._n:02d}"
        return self._create or WhatsappManagementResult(
            success=True, data={"code": code, "prefilled_message": prefilled,
                                "deep_link_url": f"https://wa.me/message/{code}"})

    def delete_qr_code(self, token, phone_number_id, code):
        self.deleted.append(code)
        return self._delete or WhatsappManagementResult(success=True, data={"success": True})

    def close(self):
        pass


def _seed(db, keywords=("START",)):
    workspace = Workspace(name="QR", slug=f"qr-{uuid4().hex}")
    user = User(email=f"qr-{uuid4().hex}@example.test", password_hash="x", role="admin")
    db.add_all([workspace, user]); db.flush()
    account = WhatsappAccount(workspace_id=workspace.id, phone_number_id=f"pn-{uuid4().hex}",
        display_phone_number="+15551234567", whatsapp_business_account_id=f"waba-{uuid4().hex}",
        status="connected", opt_in_keywords=list(keywords) if keywords is not None else None)
    db.add(account); db.commit()
    return workspace, user, account


def _inbound(account, text, wa_id="15550001111"):
    return ParsedWhatsappMessageEvent(
        phone_number_id=account.phone_number_id, sender_wa_id=wa_id, text=text,
        sender_profile_name="Customer", message_id=f"wamid.{uuid4().hex}",
        timestamp="1700000600", message_type="text", referral=None, raw_event={})


# --- client: request shapes match Meta's documented API -----------------------

def test_client_create_and_update_post_to_the_collection():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"code": "C", "prefilled_message": "x", "deep_link_url": "https://wa.me/message/C"})

    client = _client(handler)
    client.create_qr_code("tok", "pn1", "START T5")
    client.update_qr_code("tok", "pn1", "C", "START T6")
    assert [r.method for r in seen] == ["POST", "POST"]
    assert all(r.url.path == "/v99.0/pn1/message_qrdls" for r in seen)
    assert json.loads(seen[0].content) == {"prefilled_message": "START T5", "generate_qr_image": "SVG"}
    assert json.loads(seen[1].content) == {"code": "C", "prefilled_message": "START T6"}
    assert seen[0].headers["Authorization"] == "Bearer tok"
    client.close()


def test_client_get_list_delete_shapes():
    seen = []
    client = _client(lambda r: (seen.append(r), httpx.Response(200, json={"data": [], "success": True}))[1])
    client.list_qr_codes("tok", "pn1")
    client.get_qr_code("tok", "pn1", "CODE1", image_format="SVG")
    client.delete_qr_code("tok", "pn1", "CODE1")
    assert [r.method for r in seen] == ["GET", "GET", "DELETE"]
    assert seen[1].url.path == "/v99.0/pn1/message_qrdls/CODE1"
    assert seen[1].url.params["fields"] == "code,prefilled_message,deep_link_url,qr_image_url.format(SVG)"
    assert seen[2].url.path == "/v99.0/pn1/message_qrdls/CODE1"
    client.close()


def test_client_error_redacts_token_and_never_raises():
    client = _client(lambda r: httpx.Response(403, json={"error": {"message": "bad tok-secret", "code": 200}}))
    result = client.create_qr_code("tok-secret", "pn1", "START")
    assert result.success is False and "tok-secret" not in result.error_message
    assert result.meta_error_code == 200

    def boom(request):
        raise httpx.ConnectError("down")

    assert _client(boom).delete_qr_code("t", "pn1", "C").success is False


# --- prefilled message building ----------------------------------------------

def test_prefilled_message_rules():
    account = WhatsappAccount(opt_in_keywords=["START", "JOIN"])
    assert qr.build_prefilled_message(account, None, None) == "START"
    assert qr.build_prefilled_message(account, "join", "T5") == "JOIN T5"
    with pytest.raises(qr.QrValidationError):
        qr.build_prefilled_message(account, "HELLO", None)
    with pytest.raises(qr.QrValidationError):
        qr.build_prefilled_message(account, None, "bad tag!")
    # A keyword the webhook would ignore (over 64 chars) counts as not configured.
    with pytest.raises(qr.QrConflict):
        qr.build_prefilled_message(WhatsappAccount(opt_in_keywords=["S" * 139]), None, "T5")
    # Longest usable keyword + longest tag still fits Meta's 140-character limit.
    assert len(qr.build_prefilled_message(WhatsappAccount(opt_in_keywords=["S" * 64]), None, "T" * 40)) == 105
    with pytest.raises(qr.QrConflict):
        qr.build_prefilled_message(WhatsappAccount(opt_in_keywords=None), None, None)
    with pytest.raises(qr.QrConflict):
        qr.build_prefilled_message(WhatsappAccount(opt_in_keywords=[]), None, None)


# --- service (fake Meta client, real DB) --------------------------------------

@skip_if_no_db
def test_create_stores_row_and_rejects_duplicate_tag(db_session):
    _, user, account = _seed(db_session)
    fake = FakeClient()
    row, result = qr.create_qr_code(db_session, account=account, access_token="t", label="Table 5",
        keyword=None, tag="T5", actor_id=user.id, client=fake)
    db_session.commit()
    assert result.success and row.prefilled_message == "START T5" and row.code == "ABCDEFGHIJKL01"
    assert fake.created == [(account.phone_number_id, "START T5")]
    with pytest.raises(qr.QrConflict):
        qr.create_qr_code(db_session, account=account, access_token="t", label="Dup",
            keyword=None, tag="t5", actor_id=user.id, client=fake)
    assert len(fake.created) == 1  # nothing sent to Meta for the rejected duplicate


@skip_if_no_db
def test_meta_failure_stores_nothing(db_session):
    _, user, account = _seed(db_session)
    fake = FakeClient(create=WhatsappManagementResult(success=False, error_message="nope"))
    row, result = qr.create_qr_code(db_session, account=account, access_token="t", label="L",
        keyword=None, tag=None, actor_id=user.id, client=fake)
    assert row is None and not result.success
    assert db_session.query(WhatsappQrCode).count() == 0


@skip_if_no_db
def test_delete_marks_row_and_tolerates_already_gone_on_meta(db_session):
    _, user, account = _seed(db_session)
    maker = FakeClient()
    row, _ = qr.create_qr_code(db_session, account=account, access_token="t", label="L",
        keyword=None, tag="A1", actor_id=user.id, client=maker)
    gone = FakeClient(delete=WhatsappManagementResult(success=False, meta_error_code=803))
    assert qr.delete_qr_code(db_session, row=row, account=account, access_token="t", client=gone).success
    assert row.deleted_at is not None
    row2, _ = qr.create_qr_code(db_session, account=account, access_token="t", label="L2",
        keyword=None, tag="A2", actor_id=user.id, client=maker)
    failing = FakeClient(delete=WhatsappManagementResult(success=False, error_message="x", meta_error_code=2))
    assert not qr.delete_qr_code(db_session, row=row2, account=account, access_token="t", client=failing).success
    assert row2.deleted_at is None


# --- webhook attribution: consent + window, with the QR tag -------------------

@skip_if_no_db
def test_scan_with_issued_tag_grants_consent_with_tag_evidence_and_opens_window(db_session):
    _, user, account = _seed(db_session)
    qr.create_qr_code(db_session, account=account, access_token="t", label="Table 5",
        keyword=None, tag="T5", actor_id=user.id, client=FakeClient())
    db_session.commit()
    result = process_inbound_whatsapp_event(db_session, _inbound(account, "START T5"))
    assert result is not None and result.consent_action == "opt_in"
    contact = db_session.query(WhatsappContact).filter_by(whatsapp_account_id=account.id).one()
    assert contact.marketing_consent == "opted_in" and contact.consent_source == "inbound_keyword"
    assert contact.last_inbound_at is not None  # 24-hour service window is open
    event = db_session.query(WhatsappConsentEvent).filter_by(contact_id=contact.id, event_type="opt_in").one()
    assert event.evidence["qr_tag"] == "t5" and event.evidence["keyword"] == "start"


@skip_if_no_db
def test_unissued_or_deleted_tag_and_garbage_do_not_grant(db_session):
    _, user, account = _seed(db_session)
    row, _ = qr.create_qr_code(db_session, account=account, access_token="t", label="L",
        keyword=None, tag="T5", actor_id=user.id, client=FakeClient())
    row.deleted_at = datetime.now(timezone.utc); db_session.commit()
    for text in ("START T5", "START whatever", "hello START T5"):
        res = process_inbound_whatsapp_event(db_session, _inbound(account, text))
        assert res is None or res.consent_action is None
    contact = db_session.query(WhatsappContact).filter_by(whatsapp_account_id=account.id).one()
    assert contact.marketing_consent != "opted_in"


@skip_if_no_db
def test_stop_with_trailing_word_is_not_reinterpreted_and_plain_keyword_still_works(db_session):
    _, user, account = _seed(db_session)
    account.opt_out_keywords = ["STOP"]
    qr.create_qr_code(db_session, account=account, access_token="t", label="L",
        keyword=None, tag="T5", actor_id=user.id, client=FakeClient())
    db_session.commit()
    res = process_inbound_whatsapp_event(db_session, _inbound(account, "START"))
    assert res.consent_action == "opt_in"
    res = process_inbound_whatsapp_event(db_session, _inbound(account, "STOP"))
    assert res.consent_action == "opt_out"
    res = process_inbound_whatsapp_event(db_session, _inbound(account, "STOP T5"))
    assert res is None or res.consent_action is None
    contact = db_session.query(WhatsappContact).filter_by(whatsapp_account_id=account.id).one()
    assert contact.marketing_consent == "opted_out"
