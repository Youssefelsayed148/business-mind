"""D6 cutover tooling: per-connection switch delegated <-> native, checklist, rollback, audit."""

import argparse
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChannelConnection, ChannelCredential, MetaChannelAccount
from app.meta.credentials import store_credential
from app.meta.cutover import (
    CutoverRefused,
    cutover_status,
    native_checklist,
    rollback_to_delegated,
    switch_to_native,
)
from scripts import meta_cutover
from tests.helpers import audit_actions
from tests.test_channel_events import _connection
from tests.test_meta_whatsapp_messaging import meta_settings

TOKEN = "migrated-long-lived-token-abcdef"


def _delegated_with_meta(
    app: Any, db: Session, *, phone: str = "15550001", token: bool = True
) -> tuple[ChannelConnection, Any]:
    """A Many-delegated WhatsApp connection as the D7 import leaves it: Meta account and token
    present in Business Mind, mode still delegated."""
    settings = meta_settings()
    connection_id, _secret = _connection(app, db)
    connection = db.get(ChannelConnection, connection_id)
    assert connection is not None and connection.mode == "delegated"
    db.add(
        MetaChannelAccount(
            tenant_id=connection.tenant_id,
            connection_id=connection.id,
            platform="whatsapp",
            external_id=phone,
            parent_external_id="9988",
            display_name="Imported number",
        )
    )
    if token:
        store_credential(
            db,
            tenant_id=connection.tenant_id,
            connection_id=connection.id,
            kind="access_token",
            token=TOKEN,
            key_value=settings.meta_token_encryption_keys,
        )
    db.commit()
    return connection, settings


def _failed(checklist: Any) -> set[str]:
    return {check.name for check in checklist.checks if not check.ok}


def test_checklist_passes_for_an_imported_connection_and_never_shows_the_token(
    app: Any, db: Session
) -> None:
    connection, settings = _delegated_with_meta(app, db)
    checklist = native_checklist(db, settings, connection.id, backup_confirmed=True)
    assert checklist.ok, [(c.name, c.detail) for c in checklist.checks]
    assert TOKEN not in repr(checklist)
    assert {check.name for check in checklist.checks} >= {
        "flag",
        "backup",
        "mode",
        "status",
        "health",
        "sender",
        "account",
        "token",
        "rollback",
    }


def test_checklist_names_each_missing_precondition(app: Any, db: Session) -> None:
    connection, settings = _delegated_with_meta(app, db, token=False)
    off = meta_settings(meta_native_enabled=False)
    checklist = native_checklist(db, off, connection.id, backup_confirmed=False)
    assert not checklist.ok
    assert _failed(checklist) == {"flag", "backup", "token"}

    connection.health_status = "unhealthy"
    connection.status = "paused"
    db.commit()
    checklist = native_checklist(db, settings, connection.id, backup_confirmed=True)
    assert {"health", "status", "token"} <= _failed(checklist)
    assert not native_checklist(db, settings, uuid4(), backup_confirmed=True).ok


def test_token_under_an_unknown_key_or_expired_fails_the_check(app: Any, db: Session) -> None:
    connection, settings = _delegated_with_meta(app, db)
    other_key = meta_settings(meta_token_encryption_keys=SecretStr(Fernet.generate_key().decode()))
    assert "token" in _failed(native_checklist(db, other_key, connection.id, backup_confirmed=True))
    credential = db.scalar(
        select(ChannelCredential).where(ChannelCredential.connection_id == connection.id)
    )
    assert credential is not None
    credential.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert "token" in _failed(native_checklist(db, settings, connection.id, backup_confirmed=True))


def test_switch_then_rollback_round_trip_with_audit(app: Any, db: Session) -> None:
    connection, settings = _delegated_with_meta(app, db)
    switch_to_native(db, settings, connection.id, operator="ops-1", backup_confirmed=True)
    db.commit()
    db.refresh(connection)
    assert connection.mode == "native"
    # Many delegation fields are kept: this is what makes the rollback possible.
    assert connection.many_base_url is not None and connection.secret_ciphertext is not None
    assert audit_actions(db, "meta_cutover.switched_native", connection.tenant_id)

    with pytest.raises(CutoverRefused):
        switch_to_native(db, settings, connection.id, operator="ops-1", backup_confirmed=True)
    db.rollback()

    rollback_to_delegated(db, connection.id, operator="ops-1", reason="watch alarm")
    db.commit()
    db.refresh(connection)
    assert connection.mode == "delegated"
    assert audit_actions(db, "meta_cutover.rolled_back", connection.tenant_id)
    with pytest.raises(CutoverRefused):
        rollback_to_delegated(db, connection.id, operator="ops-1", reason="again")


def test_refused_switch_changes_nothing(app: Any, db: Session) -> None:
    connection, settings = _delegated_with_meta(app, db, token=False)
    with pytest.raises(CutoverRefused) as refused:
        switch_to_native(db, settings, connection.id, operator="ops", backup_confirmed=True)
    db.rollback()
    assert refused.value.checklist is not None and "token" in _failed(refused.value.checklist)
    db.refresh(connection)
    assert connection.mode == "delegated"
    assert not audit_actions(db, "meta_cutover.switched_native", connection.tenant_id)


def test_natively_created_connection_cannot_roll_back(app: Any, db: Session) -> None:
    connection, _settings = _delegated_with_meta(app, db)
    connection.mode = "native"
    connection.many_base_url = None  # type: ignore[assignment]
    connection.secret_ciphertext = None  # type: ignore[assignment]
    db.commit()
    with pytest.raises(CutoverRefused, match="natively"):
        rollback_to_delegated(db, connection.id, operator="ops", reason="x")


def test_status_lists_modes_in_cutover_order_and_filters_by_tenant(app: Any, db: Session) -> None:
    first, _ = _delegated_with_meta(app, db, phone="15550001")
    second, _ = _delegated_with_meta(app, db, phone="15550002")
    rows = cutover_status(db)
    assert {row.connection_id for row in rows} == {first.id, second.id}
    assert all(row.has_account and row.mode == "delegated" for row in rows)
    only = cutover_status(db, first.tenant_id)
    assert [row.connection_id for row in only] == [first.id]


def test_cli_switch_is_a_dry_run_without_confirm(
    app: Any, db: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    connection, settings = _delegated_with_meta(app, db)
    args = argparse.Namespace(
        command="switch",
        connection=str(connection.id),
        backup_confirmed=True,
        operator="ops",
        confirm=False,
    )
    assert meta_cutover.run(db, settings, args) == 0
    db.refresh(connection)
    assert connection.mode == "delegated"
    out = capsys.readouterr().out
    assert "Dry run" in out and "Ready to switch." in out and TOKEN not in out

    args.confirm = True
    assert meta_cutover.run(db, settings, args) == 0
    db.refresh(connection)
    assert connection.mode == "native"
    rollback = argparse.Namespace(
        command="rollback",
        connection=str(connection.id),
        operator="ops",
        reason="test",
        confirm=True,
    )
    assert meta_cutover.run(db, settings, rollback) == 0
    db.refresh(connection)
    assert connection.mode == "delegated"
    check = argparse.Namespace(command="check", connection=str(UUID(int=0)), backup_confirmed=True)
    assert meta_cutover.run(db, settings, check) == 2
