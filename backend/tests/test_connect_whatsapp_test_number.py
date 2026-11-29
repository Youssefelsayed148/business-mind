import asyncio
import uuid
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings
from app.models.meta_authorization import MetaAuthorization
from app.models.whatsapp_account import WhatsappAccount
from app.models.whatsapp_token import WhatsappToken
from app.scripts import connect_whatsapp_test_number as script
from app.utils.crypto import decrypt_text
from tests.test_contact_erasure import world  # noqa: F401  (fixture)

DEBUG = {"is_valid": True, "app_id": "test-app", "user_id": "999", "type": "SYSTEM_USER", "expires_at": 0}


@pytest.fixture
def meta(monkeypatch):
    monkeypatch.setattr(settings, "FACEBOOK_APP_ID", "test-app")
    mocks = {
        "verify_user_access_token": AsyncMock(return_value=dict(DEBUG)),
        "fetch_waba_grant": AsyncMock(return_value=({"id": "789"}, [{"id": "456"}])),
        "fetch_phone_number_metadata": AsyncMock(return_value={"id": "456", "display_phone_number": "+1 555 000 1111"}),
        "subscribe_app_to_waba": AsyncMock(),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(script, name, mock)
    return mocks


def _verify(token="secret-token", waba="789", phone="456", subscribe=True):
    return asyncio.run(script.verify_with_meta(token, waba, phone, subscribe=subscribe))


def test_dry_run_verifies_but_does_not_subscribe(meta):
    _verify(subscribe=False)
    meta["subscribe_app_to_waba"].assert_not_awaited()


def test_apply_subscribes_app_to_waba(meta):
    _verify(subscribe=True)
    meta["subscribe_app_to_waba"].assert_awaited_once_with("secret-token", "789")


def test_phone_not_in_waba_is_rejected(meta):
    with pytest.raises(script.ConnectError):
        _verify(phone="000")
    meta["subscribe_app_to_waba"].assert_not_awaited()


def test_token_from_other_app_is_rejected(meta):
    meta["verify_user_access_token"].return_value = {**DEBUG, "app_id": "other-app"}
    with pytest.raises(script.ConnectError):
        _verify()
    meta["subscribe_app_to_waba"].assert_not_awaited()


def test_metadata_id_mismatch_is_rejected(meta):
    meta["fetch_phone_number_metadata"].return_value = {"id": "111"}
    with pytest.raises(script.ConnectError):
        _verify()


def test_upsert_creates_account_encrypted_token_and_grant(db_session, world, meta):  # noqa: F811
    debug, identity, metadata = _verify()
    account, is_new = script.upsert_account(db_session, world.workspace.id, "secret-token", "789", "456",
                                            debug, identity, metadata)
    assert is_new and account.status == "connected"
    assert account.display_phone_number == "+1 555 000 1111"
    assert account.ai_enabled is False
    assert account.saas_delegation_enabled in (False, None)
    token = db_session.query(WhatsappToken).filter_by(whatsapp_account_id=account.id).one()
    assert token.access_token != "secret-token" and decrypt_text(token.access_token) == "secret-token"
    assert token.expires_at is None  # System User token: never expires
    assert db_session.query(MetaAuthorization).filter_by(channel_id=account.id, platform="whatsapp").count() == 1


def test_upsert_is_idempotent_and_replaces_token(db_session, world, meta):  # noqa: F811
    debug, identity, metadata = _verify()
    first, _ = script.upsert_account(db_session, world.workspace.id, "old", "789", "456", debug, identity, metadata)
    second, is_new = script.upsert_account(db_session, world.workspace.id, "new", "789", "456", debug, identity, metadata)
    assert not is_new and second.id == first.id
    tokens = db_session.query(WhatsappToken).filter_by(whatsapp_account_id=first.id).all()
    assert len(tokens) == 1 and decrypt_text(tokens[0].access_token) == "new"


def test_number_in_other_workspace_is_refused(db_session, world, meta):  # noqa: F811
    debug, identity, metadata = _verify()
    script.upsert_account(db_session, world.workspace.id, "t", "789", "456", debug, identity, metadata)
    with pytest.raises(script.ConnectError):
        script.upsert_account(db_session, uuid.uuid4(), "t", "789", "456", debug, identity, metadata)


def test_unknown_workspace_is_refused(db_session, meta):
    debug, identity, metadata = _verify()
    with pytest.raises(script.ConnectError):
        script.upsert_account(db_session, uuid.uuid4(), "t", "789", "456", debug, identity, metadata)
    assert db_session.query(WhatsappAccount).filter_by(phone_number_id="456").count() == 0


def test_expiring_token_records_expiry(db_session, world, meta):  # noqa: F811
    meta["verify_user_access_token"].return_value = {**DEBUG, "expires_at": 4102444800}
    debug, identity, metadata = _verify()
    account, _ = script.upsert_account(db_session, world.workspace.id, "t", "789", "456", debug, identity, metadata)
    token = db_session.query(WhatsappToken).filter_by(whatsapp_account_id=account.id).one()
    assert token.expires_at is not None


def test_missing_token_env_exits_2_without_calling_meta(monkeypatch, meta, capsys):
    monkeypatch.delenv(script.TOKEN_ENV, raising=False)
    assert script.run(uuid.uuid4(), "789", "456", apply=False) == 2
    meta["verify_user_access_token"].assert_not_awaited()


def test_dry_run_never_prints_the_token(monkeypatch, meta, capsys):
    monkeypatch.setenv(script.TOKEN_ENV, "super-secret-value")
    assert script.run(uuid.uuid4(), "789", "456", apply=False) == 0
    out = capsys.readouterr()
    assert "super-secret-value" not in out.out + out.err
    meta["subscribe_app_to_waba"].assert_not_awaited()
