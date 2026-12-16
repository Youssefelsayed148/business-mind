"""A6 sign-up hardening (docs/A6-SIGNUP-HARDENING.md).

Each fix is behind an existing or new flag with a safe default, so the flags-off answers are
checked too: the alias-folding per-email key, the daily breaker, the honeypot, the weak-password
refusal, the per-IP organization budget on POST /tenants, equal login cost for unknown
addresses on the legacy path, the JSON-only sign-up body (CSRF), and API docs off in production.
"""

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as OrmSession

from app import main as app_main
from app.auth import service as auth_service
from app.auth.signup_guards import common_passwords, limit_key_for_email
from app.core.config import get_settings
from app.db.models import User
from tests.conftest import build_test_settings, csrf_headers
from tests.helpers import PASSWORD, logged_in

GUARDS: dict[str, Any] = {"signup_guards_enabled": True}


def use(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def register(
    app: FastAPI, email: str, ip: str = "10.0.0.1", password: str = PASSWORD, **extra: Any
) -> Any:
    return TestClient(app).post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, **extra},
        headers={"X-Forwarded-For": ip},
    )


def users_named(db: OrmSession, email: str) -> int:
    db.expire_all()
    return int(db.scalar(select(func.count()).select_from(User).where(User.email == email)) or 0)


# --- per-email key folds aliases ----------------------------------------------------------------


def test_limit_key_folds_plus_tags_and_gmail_dots_only() -> None:
    assert limit_key_for_email(" Ann+x@Example.com ") == "ann@example.com"
    assert limit_key_for_email("a.n.n+1@gmail.com") == "ann@gmail.com"
    assert limit_key_for_email("a.n.n@googlemail.com") == "ann@googlemail.com"
    # Dots matter outside Gmail, so they are kept.
    assert limit_key_for_email("a.n.n@example.com") == "a.n.n@example.com"
    assert limit_key_for_email("no-at-sign") == "no-at-sign"


def test_plus_tag_aliases_share_one_per_email_budget(app: FastAPI) -> None:
    use(app, **GUARDS, signup_email_hourly_limit=2)
    codes = [register(app, f"alias+{i}@example.com", f"10.5.5.{i}").status_code for i in range(3)]
    assert codes == [201, 201, 429]
    # A different person at the same domain is not affected.
    assert register(app, "someone@example.com", "10.5.5.9").status_code == 201


# --- daily breaker ------------------------------------------------------------------------------


def test_daily_breaker_answers_signup_busy(app: FastAPI, db: OrmSession) -> None:
    use(app, **GUARDS, signup_global_hourly_limit=1000, signup_global_daily_limit=2)
    assert register(app, "d1@example.com", "10.6.6.1").status_code == 201
    assert register(app, "d2@example.com", "10.6.6.2").status_code == 201
    busy = register(app, "d3@example.com", "10.6.6.3")
    assert busy.status_code == 429 and busy.json()["error"]["code"] == "SIGNUP_BUSY"
    assert users_named(db, "d3@example.com") == 0


def test_flags_off_still_count_nothing(app: FastAPI, db: OrmSession) -> None:
    for i in range(3):
        assert register(app, f"off{i}+x@example.com").status_code == 201
    count = db.scalar(
        text("SELECT count(*) FROM rate_limit_counters WHERE bucket_key LIKE 'register-%'")
    )
    assert count == 0


# --- honeypot -----------------------------------------------------------------------------------


def test_honeypot_refuses_with_guards_on_and_creates_nobody(app: FastAPI, db: OrmSession) -> None:
    use(app, **GUARDS)
    refused = register(app, "bot@example.com", website="http://spam.example")
    assert refused.status_code == 400
    assert refused.json()["error"]["code"] == "SIGNUP_REJECTED"
    assert users_named(db, "bot@example.com") == 0
    # An empty field (what the real form sends when people use it) passes.
    assert register(app, "human@example.com", website="").status_code == 201


def test_honeypot_is_ignored_with_guards_off(app: FastAPI) -> None:
    assert register(app, "legacy@example.com", website="x").status_code == 201


# --- weak passwords -----------------------------------------------------------------------------


def test_common_password_list_is_loaded_and_meets_the_minimum() -> None:
    listed = common_passwords()
    assert "password123" in listed and "12345678" in listed
    assert all(len(entry) >= 8 for entry in listed)


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("weak1@example.com", "Password123"),
        ("weak2@example.com", "qwertyuiop"),
        ("john.smith99@example.com", "John.Smith99"),
        ("whole@example.com", "whole@example.com"),
    ],
)
def test_weak_password_refused_with_the_flag(
    app: FastAPI, db: OrmSession, email: str, password: str
) -> None:
    use(app, signup_block_weak_passwords=True)
    refused = register(app, email, password=password)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "WEAK_PASSWORD"
    assert users_named(db, email) == 0


def test_strong_password_passes_and_flag_off_keeps_old_rule(app: FastAPI) -> None:
    use(app, signup_block_weak_passwords=True)
    assert register(app, "strong@example.com").status_code == 201
    use(app)
    assert register(app, "old-rule@example.com", password="password123").status_code == 201


# --- organization budget on POST /tenants -------------------------------------------------------


def create(client: TestClient, name: str, ip: str) -> int:
    headers = {**csrf_headers(client), "X-Forwarded-For": ip}
    return client.post("/api/v1/tenants", json={"name": name}, headers=headers).status_code


def test_post_tenants_has_the_provisioning_ip_budget_with_guards(app: FastAPI) -> None:
    use(app, **GUARDS, provision_ip_hourly_limit=2)
    # One organization per account, so the address budget is spent by three accounts.
    clients = [logged_in(app, f"orgs{i}@example.com")[0] for i in range(3)]
    codes = [create(client, f"Org {i}", "10.8.8.8") for i, client in enumerate(clients)]
    assert codes == [201, 201, 429]


def test_post_tenants_unlimited_with_guards_off(app: FastAPI) -> None:
    use(app, provision_ip_hourly_limit=1)
    clients = [logged_in(app, f"orgs-off{i}@example.com")[0] for i in range(3)]
    codes = [create(client, f"Free {i}", "10.8.8.9") for i, client in enumerate(clients)]
    assert codes == [201, 201, 201]


# --- legacy login does not reveal unknown addresses by timing -----------------------------------


def test_legacy_login_spends_a_hash_check_for_an_unknown_address(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(auth_service, "burn_password_check", lambda pw: calls.append(pw))
    logged_in(app, "known@example.com")
    client = TestClient(app)
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": "Whatever123"}
    )
    known_wrong = client.post(
        "/api/v1/auth/login", json={"email": "known@example.com", "password": "Whatever123"}
    )
    assert unknown.status_code == known_wrong.status_code == 401
    for key in ("code", "message"):
        assert unknown.json()["error"][key] == known_wrong.json()["error"][key]
    assert calls == ["Whatever123"]  # only the unknown address burned the dummy check


# --- CSRF: sign-up only accepts a JSON body ----------------------------------------------------


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("text/plain", '{"email": "csrf@example.com", "password": "Str0ngPass!"}'),
        ("application/x-www-form-urlencoded", "email=csrf%40example.com&password=Str0ngPass%21"),
    ],
)
def test_cross_site_simple_form_cannot_register(
    app: FastAPI, db: OrmSession, content_type: str, body: str
) -> None:
    response = TestClient(app).post(
        "/api/v1/auth/register", content=body, headers={"Content-Type": content_type}
    )
    assert response.status_code == 422
    assert response.cookies.get("chatbot_session") is None
    assert users_named(db, "csrf@example.com") == 0


# --- API docs -----------------------------------------------------------------------------------


def docs_status(monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> tuple[int, int]:
    monkeypatch.setattr(app_main, "get_settings", lambda: build_test_settings(**overrides))
    monkeypatch.setattr(app_main, "validate_startup_settings", lambda settings: None)
    client = TestClient(app_main.create_app())
    return client.get("/openapi.json").status_code, client.get("/docs").status_code


def test_api_docs_off_in_production_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert docs_status(monkeypatch, environment="production") == (404, 404)


def test_api_docs_can_be_turned_on_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    assert docs_status(monkeypatch, environment="production", api_docs_enabled=True) == (200, 200)


def test_api_docs_on_in_development_and_can_be_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert docs_status(monkeypatch, environment="development") == (200, 200)
    assert docs_status(monkeypatch, environment="development", api_docs_enabled=False) == (
        404,
        404,
    )
