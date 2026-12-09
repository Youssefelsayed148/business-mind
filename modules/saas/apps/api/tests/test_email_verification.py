"""W1.2: email verification (docs/W1-ONBOARDING-DESIGN.md section 2).

Flag-off behaviour first: with ``email_verification_enabled`` off nothing changes. Then the
flow with the flags on: hashed single-use token, POST-only confirmation, bounded resend,
mail failure never fails signup, invited and staff-created accounts count as verified, the
costly-action gate and the public widget gate, the startup guard and the 0039 migration.
"""

import re
import time
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as OrmSession

import tests.retrieval_helpers as _rh  # noqa: F401 - registers the corpus fixture
from app.auth.security import hash_token
from app.core.config import get_settings, validate_startup_settings
from app.db.base import utcnow
from app.db.models import AuditEvent, EmailVerificationToken, User
from app.identity.mailer import console_outbox
from tests.conftest import build_test_settings, csrf_headers, run_migrations
from tests.helpers import PASSWORD, create_tenant, logged_in
from tests.test_widget_public import client_session, make_active_bot_with_knowledge

corpus = _rh.corpus

ON: dict[str, Any] = {"email_verification_enabled": True}
REQUIRED: dict[str, Any] = {
    "email_verification_enabled": True,
    "email_verification_required": True,
}


def use(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def mails_to(email: str) -> list[Any]:
    return [m for m in console_outbox() if m.to == email and m.kind == "email_verification"]


def token_from(email: str) -> str:
    body = mails_to(email)[-1].body
    match = re.search(r"token=([\w-]+)", body)
    assert match, body
    return match.group(1)


def verify(client: TestClient, token: str) -> Any:
    return client.post("/api/v1/auth/verify-email", json={"token": token})


def resend(client: TestClient) -> Any:
    return client.post("/api/v1/auth/verify-email/resend", headers=csrf_headers(client))


def user_row(db: OrmSession, email: str) -> User:
    db.expire_all()
    row = db.scalar(select(User).where(User.email == email))
    assert row is not None
    return row


# --- flags off: nothing changes ------------------------------------------------------------


def test_flag_off_register_sends_nothing_and_answers_as_before(
    app: FastAPI, db: OrmSession
) -> None:
    client = TestClient(app)
    before = len(console_outbox())
    response = client.post(
        "/api/v1/auth/register", json={"email": "off@example.com", "password": PASSWORD}
    )
    assert response.status_code == 201
    assert "email_verified" not in response.json()
    assert "email_verified" not in client.get("/api/v1/auth/me").json()
    assert len(console_outbox()) == before
    assert db.scalar(select(EmailVerificationToken.id)) is None
    assert "email_verification" not in client.get("/api/v1/auth/config").json()


def test_flag_off_verify_endpoints_do_not_exist(app: FastAPI) -> None:
    client, _ = logged_in(app, "off2@example.com")
    assert verify(client, "x" * 43).status_code == 404
    assert resend(client).status_code == 404


def test_flag_off_required_check_never_blocks(app: FastAPI, db: OrmSession) -> None:
    client, _ = logged_in(app, "off3@example.com")
    logged_in(app, "friend@example.com")  # invitations are for existing accounts (ADR-021)
    tenant_id = create_tenant(client)
    response = client.post(
        f"/api/v1/tenants/{tenant_id}/invitations",
        json={"email": "friend@example.com", "role": "viewer"},
        headers=csrf_headers(client),
    )
    assert response.status_code == 201, response.text


# --- the flow ----------------------------------------------------------------------------


def test_register_mails_a_hashed_single_use_link_and_verifies(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    client = TestClient(app)
    email = "new@example.com"
    registered = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert registered.status_code == 201
    assert registered.json()["email_verified"] is False
    assert len(mails_to(email)) == 1
    token = token_from(email)
    row = db.scalar(select(EmailVerificationToken))
    assert row is not None and row.token_hash == hash_token(token) and token not in row.token_hash
    assert timedelta(hours=23) < row.expires_at - utcnow() <= timedelta(hours=24)
    # A plain GET must not consume the token (mail scanners prefetch links).
    assert client.get("/api/v1/auth/verify-email", params={"token": token}).status_code == 405
    assert user_row(db, email).email_verified_at is None
    assert verify(TestClient(app), token).status_code == 200
    assert user_row(db, email).email_verified_at is not None
    assert client.get("/api/v1/auth/me").json()["email_verified"] is True
    again = verify(TestClient(app), token)
    assert (
        again.status_code == 400 and again.json()["error"]["code"] == "INVALID_VERIFICATION_TOKEN"
    )
    actions = set(db.scalars(select(AuditEvent.action)))
    assert {"auth.email_verification_sent", "auth.email_verified"} <= actions
    assert token not in str([e.metadata_json for e in db.scalars(select(AuditEvent))])


def test_wrong_expired_and_stale_address_tokens_look_the_same(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    client = TestClient(app)
    email = "slow@example.com"
    client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    token = token_from(email)
    unknown = verify(client, "u" * 43)
    db.execute(update(EmailVerificationToken).values(expires_at=utcnow() - timedelta(seconds=1)))
    db.commit()
    expired = verify(client, token)
    # A token for an address the account no longer has.
    client2 = TestClient(app)
    other = "moved@example.com"
    client2.post("/api/v1/auth/register", json={"email": other, "password": PASSWORD})
    moved_token = token_from(other)
    db.execute(update(User).where(User.email == other).values(email="renamed@example.com"))
    db.commit()
    stale = verify(client2, moved_token)
    responses = (unknown, expired, stale)
    assert {r.status_code for r in responses} == {400}
    assert len({r.json()["error"]["message"] for r in responses}) == 1
    assert verify(client, "short").status_code == 422


def test_a_token_verifies_only_its_own_account(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    a, b = TestClient(app), TestClient(app)
    a.post("/api/v1/auth/register", json={"email": "a@example.com", "password": PASSWORD})
    b.post("/api/v1/auth/register", json={"email": "b@example.com", "password": PASSWORD})
    assert verify(TestClient(app), token_from("a@example.com")).status_code == 200
    assert user_row(db, "a@example.com").email_verified_at is not None
    assert user_row(db, "b@example.com").email_verified_at is None


def test_resend_limits_in_detail(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON, email_resend_cooldown_seconds=1, email_resend_user_daily_limit=2)
    client = TestClient(app)
    email = "detail@example.com"
    client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    first = token_from(email)
    ok1 = resend(client)
    assert ok1.status_code == 200, ok1.text
    second = token_from(email)
    assert first != second
    assert verify(TestClient(app), first).status_code == 400  # older token retired
    assert resend(client).status_code == 429  # cooldown
    time.sleep(1.2)
    assert resend(client).status_code == 200
    time.sleep(1.2)
    capped = resend(client)
    assert capped.status_code == 429 and capped.json()["error"]["code"] == "RATE_LIMITED"
    assert verify(TestClient(app), token_from(email)).status_code == 200
    assert "already verified" in resend(client).json()["message"]


def test_resend_needs_a_signed_in_user(app: FastAPI) -> None:
    use(app, **ON)
    client = TestClient(app)
    response = client.post("/api/v1/auth/verify-email/resend")
    assert response.status_code in (401, 403)


def test_a_mail_failure_never_fails_signup(
    app: FastAPI, db: OrmSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(app, **ON)

    class Broken:
        def send(self, message: Any) -> None:
            raise OSError("smtp down")

    monkeypatch.setattr("app.identity.email_verification.get_mailer", lambda settings: Broken())
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/register", json={"email": "down@example.com", "password": PASSWORD}
    )
    assert response.status_code == 201
    assert "auth.email_verification_send_failed" in set(db.scalars(select(AuditEvent.action)))


# --- accounts whose address is already vouched for ------------------------------------------


def test_staff_created_accounts_are_verified(app: FastAPI, db: OrmSession) -> None:
    from tests.helpers import seeded_tenant

    use(app, **ON)
    users = seeded_tenant(app, db)
    staff = users.as_user("staff")
    created = staff.post(
        "/api/v1/platform/users",
        json={"email": "vouched@example.com", "password": PASSWORD},
        headers=csrf_headers(staff),
    )
    assert created.status_code == 201, created.text
    assert user_row(db, "vouched@example.com").email_verified_at is not None
    assert mails_to("vouched@example.com") == []


def test_accepting_an_invitation_verifies_an_existing_unverified_account(
    app: FastAPI, db: OrmSession
) -> None:
    use(app, **ON)
    owner, _ = logged_in(app, "boss2@example.com")
    tenant_id = create_tenant(owner)
    guest, _ = logged_in(app, "late@example.com")  # registered with its own unverified address
    assert user_row(db, "late@example.com").email_verified_at is None
    invite = owner.post(
        f"/api/v1/tenants/{tenant_id}/invitations",
        json={"email": "late@example.com", "role": "viewer"},
        headers=csrf_headers(owner),
    )
    token = invite.json()["link_path"].split("token=")[1]
    accepted = guest.post(
        "/api/v1/invitations/accept", json={"token": token}, headers=csrf_headers(guest)
    )
    assert accepted.status_code == 200, accepted.text
    assert user_row(db, "late@example.com").email_verified_at is not None


# --- the gate on costly actions --------------------------------------------------------------


def test_required_blocks_an_unverified_admin_from_inviting_until_verified(
    app: FastAPI, db: OrmSession
) -> None:
    use(app, **REQUIRED)
    client = TestClient(app)
    email = "gate@example.com"
    client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    logged_in(app, "mate@example.com")  # invitations are for existing accounts (ADR-021)
    tenant_id = create_tenant(client)
    body = {"email": "mate@example.com", "role": "viewer"}
    blocked = client.post(
        f"/api/v1/tenants/{tenant_id}/invitations", json=body, headers=csrf_headers(client)
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
    assert verify(TestClient(app), token_from(email)).status_code == 200
    allowed = client.post(
        f"/api/v1/tenants/{tenant_id}/invitations", json=body, headers=csrf_headers(client)
    )
    assert allowed.status_code == 201, allowed.text


def test_required_never_blocks_platform_staff(app: FastAPI, db: OrmSession) -> None:
    from app.identity.email_verification import require_verified

    settings = build_test_settings(None, **REQUIRED)
    staff = User(email="staff@example.com", password_hash="x", is_platform_staff=True)
    require_verified(settings, staff)  # no raise


def test_the_public_widget_stays_closed_until_an_admin_is_verified(
    app: FastAPI, db: OrmSession, corpus: dict[str, Any]
) -> None:
    users = corpus["users_a"]
    bot = make_active_bot_with_knowledge(app, users, db, name="Gated bot")
    locator = db.scalar(
        text("SELECT widget_locator FROM bots WHERE id = CAST(:b AS uuid)"), {"b": bot["id"]}
    )
    # Flags off: the widget answers as before.
    client_session(app, locator)
    use(app, **REQUIRED)
    db.execute(text("UPDATE users SET email_verified_at = NULL"))
    db.commit()
    closed = TestClient(app).post(f"/api/public/v1/widgets/{locator}/sessions", json={})
    assert closed.status_code == 409 and closed.json()["error"]["code"] == "BOT_NOT_READY"
    db.execute(
        text(
            "UPDATE users SET email_verified_at = now() WHERE id IN "
            "(SELECT user_id FROM memberships WHERE tenant_id = CAST(:t AS uuid) "
            "AND role = 'admin' AND status = 'active')"
        ),
        {"t": str(users.tenant_id)},
    )
    db.commit()
    opened = TestClient(app).post(f"/api/public/v1/widgets/{locator}/sessions", json={})
    assert opened.status_code == 201, opened.text


# --- startup guard ------------------------------------------------------------------------


def test_required_without_enabled_is_refused_at_startup() -> None:
    with pytest.raises(RuntimeError, match="EMAIL_VERIFICATION_ENABLED"):
        validate_startup_settings(build_test_settings(email_verification_required=True))


def test_self_serve_with_required_and_a_console_mailer_is_refused_in_production() -> None:
    settings = build_test_settings(
        environment="production",
        self_serve_signup=True,
        email_verification_enabled=True,
        email_verification_required=True,
    )
    with pytest.raises(RuntimeError):
        validate_startup_settings(settings)


# --- migration 0039 -----------------------------------------------------------------------


def test_migration_0039_backfills_and_round_trips(engine: Engine) -> None:
    url = engine.url.render_as_string(hide_password=False)
    run_migrations(url, upgrade_to="", downgrade_to="0038_grant_location_scope")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, is_active, is_platform_staff, "
                "created_at, failed_login_count) VALUES (gen_random_uuid(), 'old@example.com', "
                "'x', true, false, '2024-01-02T03:04:05Z', 0)"
            )
        )
    run_migrations(url)
    with engine.connect() as conn:
        verified = conn.execute(
            text("SELECT email_verified_at = created_at FROM users WHERE email = 'old@example.com'")
        ).scalar_one()
        assert verified is True
        assert conn.execute(text("SELECT to_regclass('email_verification_tokens')")).scalar_one()
    run_migrations(url, upgrade_to="", downgrade_to="0038_grant_location_scope")
    with engine.connect() as conn:
        assert (
            conn.execute(text("SELECT to_regclass('email_verification_tokens')")).scalar_one()
            is None
        )
        columns = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'"
                )
            )
        }
        assert "email_verified_at" not in columns
    run_migrations(url)
