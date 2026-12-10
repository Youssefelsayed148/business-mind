"""Signature and secret handling (ported from Many `test_meta_webhook_signatures.py`,
`test_webhook_secrets.py` and the unit parts of `test_meta_webhooks.py`)."""

from pydantic import SecretStr

from app.meta.webhooks.signature import app_secrets, verify_any, verify_meta_signature
from tests.meta_webhook_helpers import SECRET_A, SECRET_B, sign

BODY = b'{"object": "instagram", "entry": [{"id": "1", "time": 1}]}'


def test_valid_signature_verifies() -> None:
    assert verify_meta_signature(BODY, sign(BODY, SECRET_A), SECRET_A) is True


def test_invalid_or_malformed_signatures_fail() -> None:
    assert verify_meta_signature(BODY, "sha256=invalid", SECRET_A) is False
    assert verify_meta_signature(BODY, None, SECRET_A) is False
    assert verify_meta_signature(BODY, "", SECRET_A) is False
    assert (
        verify_meta_signature(BODY, sign(BODY, SECRET_A).replace("sha256", "sha1"), SECRET_A)
        is False
    )
    assert verify_meta_signature(BODY, sign(BODY, SECRET_A) + "=x", SECRET_A) is False
    assert verify_meta_signature(BODY, "sha256=ünïcödé", SECRET_A) is False
    assert verify_meta_signature(BODY, sign(BODY, SECRET_A), "") is False
    # A changed body no longer matches.
    assert verify_meta_signature(BODY + b" ", sign(BODY, SECRET_A), SECRET_A) is False


def test_either_configured_secret_is_accepted_and_others_are_not() -> None:
    secrets = (SECRET_A, SECRET_B)
    assert verify_any(BODY, sign(BODY, SECRET_A), secrets)
    assert verify_any(BODY, sign(BODY, SECRET_B), secrets)
    assert not verify_any(BODY, sign(BODY, "not-either-secret"), secrets)
    assert not verify_any(BODY, sign(BODY, SECRET_A), ())


def test_app_secrets_parses_comma_list() -> None:
    assert app_secrets(None) == ()
    assert app_secrets(SecretStr("")) == ()
    assert app_secrets(SecretStr(" a , b,,a ")) == ("a", "b")
    assert app_secrets(SecretStr(f"{SECRET_A}")) == (SECRET_A,)
