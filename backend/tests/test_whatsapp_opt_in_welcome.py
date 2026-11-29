from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from app.integrations.meta.whatsapp_client import MetaMessageResult
from app.integrations.meta.whatsapp_webhooks import ParsedWhatsappMessageEvent
from app.models.lead import Lead
from app.models.message import Message
from app.models.whatsapp_account import WhatsappAccount
from app.models.whatsapp_contact import WhatsappContact
from app.models.workspace import Workspace
from app.services.whatsapp_webhook_service import process_inbound_whatsapp_event
from app.workers import tasks
from tests.conftest import skip_if_no_db


def _seed(db, welcome="Welcome! Reply here any time.", status="connected"):
    ws = Workspace(name="W", slug=f"w-{uuid4().hex}")
    db.add(ws); db.flush()
    account = WhatsappAccount(workspace_id=ws.id, phone_number_id=f"pn-{uuid4().hex}",
        display_phone_number="+15551234567", whatsapp_business_account_id=f"waba-{uuid4().hex}",
        status=status, opt_in_keywords=["START"], opt_in_welcome_message=welcome)
    db.add(account); db.commit()
    return account


def _scan(db, account, wa_id="15550001111"):
    event = ParsedWhatsappMessageEvent(
        phone_number_id=account.phone_number_id, sender_wa_id=wa_id, text="START",
        sender_profile_name="C", message_id=f"wamid.{uuid4().hex}", timestamp=str(int(datetime.now(timezone.utc).timestamp())),
        message_type="text", referral=None, raw_event={})
    return process_inbound_whatsapp_event(db, event)


class _Client:
    sent = []
    ok = True

    def send_text_message(self, access_token, phone_number_id, recipient_wa_id, text):
        _Client.sent.append((phone_number_id, recipient_wa_id, text))
        return MetaMessageResult(success=_Client.ok, provider_message_id="wamid.out" if _Client.ok else None,
                                 error_code=None if _Client.ok else "x", error_message=None if _Client.ok else "boom")

    def close(self):
        pass


def _run(db, result):
    _Client.sent, _Client.ok = [], True
    with patch.object(tasks, "_get_db", return_value=db), patch.object(db, "close"), \
         patch.object(tasks, "WhatsappClient", _Client), \
         patch.object(tasks.whatsapp_token_service, "get_decrypted_token", return_value="tok"):
        tasks.send_whatsapp_opt_in_welcome(str(result.account.id), str(result.contact.id), str(result.lead.id))
    return list(_Client.sent)


@skip_if_no_db
def test_scan_sends_welcome_once_and_records_message(db_session):
    account = _seed(db_session)
    result = _scan(db_session, account)
    assert result.consent_action == "opt_in"
    sent = _run(db_session, result)
    assert sent == [(account.phone_number_id, "15550001111", "Welcome! Reply here any time.")]
    msg = db_session.query(Message).filter_by(message_type="opt_in_welcome").one()
    assert msg.status == "sent" and msg.direction == "outbound" and msg.provider_message_id == "wamid.out"
    # repeating the keyword within 24h stays quiet
    assert _run(db_session, _scan(db_session, account)) == []


@skip_if_no_db
def test_no_welcome_when_unset_or_disconnected_or_opted_out_or_window_closed(db_session):
    account = _seed(db_session, welcome=None)
    assert _run(db_session, _scan(db_session, account)) == []
    account.opt_in_welcome_message = "Hi"; account.status = "disconnected"; db_session.commit()
    assert _run(db_session, _scan(db_session, account)) == []
    account.status = "connected"; db_session.commit()
    result = _scan(db_session, account, wa_id="15550002222")
    result.contact.last_inbound_at = datetime.now(timezone.utc) - timedelta(hours=30); db_session.commit()
    assert _run(db_session, result) == []
    result.contact.last_inbound_at = datetime.now(timezone.utc)
    result.contact.marketing_consent = "opted_out"; db_session.commit()
    assert _run(db_session, result) == []
    assert db_session.query(Message).filter_by(message_type="opt_in_welcome").count() == 0


@skip_if_no_db
def test_failed_send_is_recorded_not_raised(db_session):
    account = _seed(db_session)
    result = _scan(db_session, account)
    _Client.sent, _Client.ok = [], False
    with patch.object(tasks, "_get_db", return_value=db_session), patch.object(db_session, "close"), \
         patch.object(tasks, "WhatsappClient", _Client), \
         patch.object(tasks.whatsapp_token_service, "get_decrypted_token", return_value="tok"):
        tasks.send_whatsapp_opt_in_welcome(str(account.id), str(result.contact.id), str(result.lead.id))
    msg = db_session.query(Message).filter_by(message_type="opt_in_welcome").one()
    assert msg.status == "failed" and msg.error_message == "boom"


@skip_if_no_db
def test_dispatch_queues_welcome_only_for_opt_in_with_text(db_session):
    account = _seed(db_session)
    result = _scan(db_session, account)
    event = ParsedWhatsappMessageEvent(
        phone_number_id=account.phone_number_id, sender_wa_id="15550001111", text="START",
        sender_profile_name="C", message_id=f"wamid.{uuid4().hex}", timestamp="1700000000",
        message_type="text", referral=None, raw_event={})
    with patch.object(tasks, "process_inbound_whatsapp_event", return_value=result), \
         patch.object(tasks.send_whatsapp_opt_in_welcome, "delay") as delay:
        tasks._process_whatsapp_message_events(db_session, [event])
        delay.assert_called_once_with(str(account.id), str(result.contact.id), str(result.lead.id))
        delay.reset_mock()
        account.opt_in_welcome_message = None
        tasks._process_whatsapp_message_events(db_session, [event])
        delay.assert_not_called()


@skip_if_no_db
def test_settings_route_saves_trims_and_clears_welcome(db_session):
    from app.api import routes_whatsapp_outreach as routes
    from app.models.user import User
    from app.authz import WorkspaceContext

    account = _seed(db_session, welcome=None)
    user = User(email=f"w-{uuid4().hex}@example.test", password_hash="x", role="admin")
    db_session.add(user); db_session.commit()
    ctx = WorkspaceContext(user=user, workspace_id=account.workspace_id)
    out = routes.update_outreach_settings(account.id, routes.OutreachSettings(opt_in_welcome_message="  Hi there  "),
                                          db=db_session, ctx=ctx)
    assert out["opt_in_welcome_message"] == "Hi there"
    out = routes.update_outreach_settings(account.id, routes.OutreachSettings(opt_in_welcome_message="   "),
                                          db=db_session, ctx=ctx)
    assert out["opt_in_welcome_message"] is None
    assert routes.outreach_health(account.id, db=db_session, ctx=ctx)["opt_in_welcome_message"] is None
