from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.auth.security import hash_password
from app.db.models import Session, User
from scripts.revoke_all_sessions import count_live, count_unexpired, revoke_all


def _user(db: Any, email: str) -> User:
    user = User(id=uuid4(), email=email, password_hash=hash_password("long-enough-password"))
    db.add(user)
    db.flush()
    return user


def _session(db: Any, user: User, token: str, *, revoked: bool = False) -> None:
    now = datetime.now(UTC)
    db.add(
        Session(
            id=uuid4(),
            token_hash=token,
            user_id=user.id,
            expires_at=now + timedelta(days=1),
            revoked_at=now - timedelta(hours=1) if revoked else None,
        )
    )


def test_revoke_all_ends_every_live_session_and_keeps_old_revocation_times(db: Any) -> None:
    first, second = _user(db, "a@example.com"), _user(db, "b@example.com")
    _session(db, first, "t1")
    _session(db, first, "t2")
    _session(db, second, "t3")
    _session(db, second, "t4", revoked=True)
    db.commit()
    old = db.scalar(select(Session.revoked_at).where(Session.token_hash == "t4"))
    assert count_live(db) == 3

    assert revoke_all(db) == 3

    assert count_live(db) == 0
    assert db.scalar(select(Session.revoked_at).where(Session.token_hash == "t4")) == old
    assert revoke_all(db) == 0  # second run changes nothing


def test_cli_dry_run_changes_nothing_and_prints_only_counts(
    db: Any, monkeypatch: Any, capsys: Any
) -> None:
    import os

    from scripts import revoke_all_sessions

    user = _user(db, "c@example.com")
    _session(db, user, "secret-token-hash")
    db.commit()
    monkeypatch.setenv("DATABASE_URL", os.environ["DATABASE_URL"])
    monkeypatch.setenv("ENVIRONMENT", "production")

    assert revoke_all_sessions.main([]) == 0
    out = capsys.readouterr().out
    assert "1 not-yet-revoked session(s), 1 of them unexpired" in out and "Dry run" in out
    assert "secret-token-hash" not in out
    assert count_live(db) == 1

    assert revoke_all_sessions.main(["--confirm"]) == 0
    assert "Revoked 1 session(s)" in capsys.readouterr().out
    db.expire_all()
    assert count_live(db) == 0


def test_unexpired_count_leaves_out_expired_sessions(db: Any) -> None:
    user = _user(db, "d@example.com")
    _session(db, user, "fresh")
    db.add(
        Session(
            id=uuid4(),
            token_hash="old",
            user_id=user.id,
            expires_at=datetime.now(UTC) - timedelta(days=1),
        )
    )
    db.commit()
    assert count_live(db) == 2
    assert count_unexpired(db) == 1
