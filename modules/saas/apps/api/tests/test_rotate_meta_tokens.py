"""Phase E key-rotation drill: dry run changes nothing, --confirm re-encrypts under the newest
key, an undecryptable token is counted (never printed) and makes the run exit 1."""

from typing import Any

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy.orm import Session as OrmSession

from app.db.models.meta import ChannelCredential
from app.meta.credentials import decrypt_token, store_credential
from scripts import rotate_meta_tokens
from scripts.rotate_meta_tokens import rotate_all
from tests.meta_webhook_helpers import make_account


def test_dry_run_then_apply_rotates_every_token_and_counts_failures(db: OrmSession) -> None:
    old, new, lost = (Fernet.generate_key().decode() for _ in range(3))
    account = make_account(db)
    for kind in ("access_token", "page_token"):
        store_credential(
            db,
            tenant_id=account.tenant_id,
            connection_id=account.connection_id,
            kind=kind,
            token=f"EAAG-{kind}",
            key_value=SecretStr(old),
        )
    other = make_account(db, external_id="phone-2")
    store_credential(
        db,
        tenant_id=other.tenant_id,
        connection_id=other.connection_id,
        kind="access_token",
        token="EAAG-lost",
        key_value=SecretStr(lost),
    )
    db.commit()
    both = SecretStr(f"{new},{old}")

    dry = rotate_all(db, both, apply=False)
    assert (dry.total, dry.to_rotate, dry.rotated, dry.failed) == (3, 3, 0, 0)
    db.expire_all()
    assert all(
        decrypt_token(row.ciphertext, SecretStr(old))
        for row in db.query(ChannelCredential)
        if row.connection_id == account.connection_id
    )

    applied = rotate_all(db, both, apply=True)
    assert (applied.to_rotate, applied.rotated, applied.failed) == (3, 2, 1)
    db.expire_all()
    mine = db.query(ChannelCredential).filter_by(connection_id=account.connection_id).all()
    assert sorted(decrypt_token(row.ciphertext, SecretStr(new)) for row in mine) == [
        "EAAG-access_token",
        "EAAG-page_token",
    ]
    assert rotate_all(db, SecretStr(new), apply=False).to_rotate == 1  # only the lost one


def test_cli_without_keys_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    class NoKeys:
        meta_token_encryption_keys = None

    monkeypatch.setattr(rotate_meta_tokens, "get_settings", lambda: NoKeys())
    assert rotate_meta_tokens.main([]) == 2
    assert "not set" in capsys.readouterr().out
