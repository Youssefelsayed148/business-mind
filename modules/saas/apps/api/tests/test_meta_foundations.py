"""Phase D1a: native Meta engine foundations (ADR-028, docs/PHASE-D-PLAN.md).

Covers migration 0041 (up/down/up), connection mode and the delegated-fields check, bot-less
meta_* jobs, the scheduler (once across replicas, lease, daily rule), token encryption and
rotation (including a Many-format ciphertext), OAuth state, event routing isolation, and the
flag-off guarantees.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import validate_startup_settings
from app.db.models import ChannelConnection, Job, MetaChannelAccount, ScheduledTask
from app.meta import events as meta_events
from app.meta import jobs as meta_jobs
from app.meta import scheduling
from app.meta.credentials import (
    CredentialMissing,
    decrypt_token,
    read_credential,
    rotate_credential,
    store_credential,
)
from app.meta.oauth_state import InvalidOAuthState, consume_state, issue_state
from tests.conftest import (
    build_test_settings,
    create_database,
    disposable_url,
    run_migrations,
)
from tests.helpers import make_bot, seeded_tenant


def _org(app: Any, db: Session) -> tuple[UUID, UUID, UUID]:
    users = seeded_tenant(app, db, prefix=f"meta-{uuid4().hex[:8]}")
    bot = make_bot(users)
    users.cleanup()
    return users.tenant_id, UUID(bot["id"]), UUID(users.users["admin"]["id"])


def _native(db: Session, tenant_id: UUID, bot_id: UUID, external_id: str) -> MetaChannelAccount:
    connection = ChannelConnection(
        tenant_id=tenant_id,
        bot_id=bot_id,
        channel="whatsapp",
        display_name="Native WA",
        mode="native",
        status="active",
        ai_enabled=True,
        secret_key_version=1,
        health_status="unknown",
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=tenant_id,
        connection_id=connection.id,
        platform="whatsapp",
        external_id=external_id,
        display_name="+1 555",
        status="connected",
    )
    db.add(account)
    db.commit()
    return account


# --- migration and constraints ----------------------------------------------------------------


def test_migration_0041_up_down_up(base_url: str) -> None:
    name = str(make_url(base_url).database) + "_m0041_test"
    url = disposable_url(base_url, name)
    create_database(base_url, name)
    run_migrations(url, upgrade_to="0041_meta_foundations")
    run_migrations(url, downgrade_to="0040_onboarding_state")
    run_migrations(url, upgrade_to="head")


def test_delegated_connection_still_requires_many_fields(app: Any, db: Session) -> None:
    tenant_id, bot_id, _ = _org(app, db)
    db.add(
        ChannelConnection(
            tenant_id=tenant_id,
            bot_id=bot_id,
            channel="whatsapp",
            display_name="Broken delegated",
            mode="delegated",
            status="active",
            ai_enabled=True,
            secret_key_version=1,
            health_status="unknown",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_live_meta_asset_belongs_to_one_tenant(app: Any, db: Session) -> None:
    a_tenant, a_bot, _ = _org(app, db)
    b_tenant, b_bot, _ = _org(app, db)
    _native(db, a_tenant, a_bot, "pnid-shared")
    with pytest.raises(IntegrityError):
        _native(db, b_tenant, b_bot, "pnid-shared")
    db.rollback()


def test_only_meta_jobs_may_omit_the_bot(app: Any, db: Session) -> None:
    tenant_id, _, _ = _org(app, db)
    settings = build_test_settings()
    meta_jobs.register_job("meta_test_noop", lambda _db, _job, _s: None)
    job = meta_jobs.enqueue_meta_job(
        db, tenant_id=tenant_id, job_type="meta_test_noop", payload={}, settings=settings
    )
    db.commit()
    assert db.get(Job, job.id) is not None
    db.add(
        Job(
            tenant_id=tenant_id,
            bot_id=None,
            type="ingest_batch",
            payload={},
            status="pending",
            run_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_meta_job_handler_runs_only_with_the_flag_on(app: Any, db: Session) -> None:
    tenant_id, _, _ = _org(app, db)
    calls: list[UUID] = []
    meta_jobs.register_job("meta_test_count", lambda _db, job, _s: calls.append(job.id))
    on = build_test_settings(meta_native_enabled=True)
    job = meta_jobs.enqueue_meta_job(
        db, tenant_id=tenant_id, job_type="meta_test_count", payload={}, settings=on
    )
    db.commit()
    assert meta_jobs.run_meta_job(db, job, build_test_settings()) is not None
    assert calls == []
    assert meta_jobs.run_meta_job(db, job, on) is None
    assert calls == [job.id]
    with pytest.raises(ValueError):
        meta_jobs.register_job("not_meta", lambda _db, _job, _s: None)


# --- scheduler -------------------------------------------------------------------------------


@pytest.fixture
def isolated_schedules() -> Any:
    saved = dict(scheduling._REGISTRY)
    scheduling._REGISTRY.clear()
    yield scheduling._REGISTRY
    scheduling._REGISTRY.clear()
    scheduling._REGISTRY.update(saved)


def test_schedule_runs_once_across_two_workers(
    engine: Engine, db: Session, isolated_schedules: Any
) -> None:
    from app.db.session import session_factory

    runs: list[int] = []
    scheduling.register(
        scheduling.Schedule("meta_test_tick", lambda _db, _s: runs.append(1), interval_seconds=60)
    )
    settings = build_test_settings()
    now = datetime.now(UTC)
    scheduling.ensure_schedules(db, now=now)
    first = session_factory(engine)()
    second = session_factory(engine)()
    try:
        assert scheduling.run_due_task(first, "w1", settings, now=now) == "meta_test_tick"
        assert scheduling.run_due_task(second, "w2", settings, now=now) is None
    finally:
        first.close()
        second.close()
    assert runs == [1]
    db.expire_all()
    row = db.get(ScheduledTask, "meta_test_tick")
    assert row is not None and row.run_count == 1 and row.lease_expires_at is None
    assert row.next_run_at >= now + timedelta(seconds=60)


def test_failing_schedule_is_recorded_and_does_not_retry_at_once(
    db: Session, isolated_schedules: Any
) -> None:
    def boom(_db: Session, _s: Any) -> None:
        raise RuntimeError("secret detail never stored")

    scheduling.register(scheduling.Schedule("meta_test_boom", boom, interval_seconds=120))
    settings = build_test_settings()
    now = datetime.now(UTC)
    scheduling.ensure_schedules(db, now=now)
    assert scheduling.run_due_task(db, "w1", settings, now=now) == "meta_test_boom"
    assert scheduling.run_due_task(db, "w1", settings, now=now) is None
    row = db.get(ScheduledTask, "meta_test_boom")
    assert row is not None and row.last_error is not None
    assert "secret detail" not in row.last_error


def test_daily_schedule_next_run_is_the_next_wall_clock_time() -> None:
    schedule = scheduling.Schedule("meta_daily", lambda _db, _s: None, daily_at_minute=210)
    before = datetime(2026, 12, 9, 1, 0, tzinfo=UTC)
    after = datetime(2026, 12, 9, 4, 0, tzinfo=UTC)
    assert scheduling.next_run(schedule, before) == datetime(2026, 12, 9, 3, 30, tzinfo=UTC)
    assert scheduling.next_run(schedule, after) == datetime(2026, 12, 10, 3, 30, tzinfo=UTC)
    with pytest.raises(ValueError):
        scheduling.Schedule("bad", lambda _db, _s: None)


# --- credentials -----------------------------------------------------------------------------


def test_tokens_are_encrypted_tenant_scoped_and_rotated(app: Any, db: Session) -> None:
    a_tenant, a_bot, _ = _org(app, db)
    b_tenant, _, _ = _org(app, db)
    account = _native(db, a_tenant, a_bot, f"pnid-{uuid4().hex[:6]}")
    old_key = Fernet.generate_key().decode()
    row = store_credential(
        db,
        tenant_id=a_tenant,
        connection_id=account.connection_id,
        kind="access_token",
        token="EAAG-test-token",
        key_value=SecretStr(old_key),
    )
    db.commit()
    assert "EAAG" not in row.ciphertext
    assert (
        read_credential(
            db,
            tenant_id=a_tenant,
            connection_id=account.connection_id,
            kind="access_token",
            key_value=old_key,
        )
        == "EAAG-test-token"
    )
    with pytest.raises(CredentialMissing):
        read_credential(
            db,
            tenant_id=b_tenant,
            connection_id=account.connection_id,
            kind="access_token",
            key_value=old_key,
        )
    new_key = Fernet.generate_key().decode()
    both = f"{new_key},{old_key}"
    assert rotate_credential(row, both) is True
    assert rotate_credential(row, both) is False
    assert decrypt_token(row.ciphertext, new_key) == "EAAG-test-token"


def test_many_format_ciphertext_decrypts_when_its_key_is_listed() -> None:
    many_key = Fernet.generate_key()
    many_ciphertext = Fernet(many_key).encrypt(b"EAAG-from-many").decode()
    keys = f"{Fernet.generate_key().decode()},{many_key.decode()}"
    assert decrypt_token(many_ciphertext, keys) == "EAAG-from-many"
    with pytest.raises(ValueError):
        decrypt_token(many_ciphertext, Fernet.generate_key().decode())


# --- OAuth state -----------------------------------------------------------------------------


def test_oauth_state_is_single_use_and_bound(app: Any, db: Session) -> None:
    tenant_id, _, user_id = _org(app, db)
    other_tenant, _, other_user = _org(app, db)
    raw = issue_state(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        provider="whatsapp",
        ttl_seconds=600,
        context={"flow": "connect"},
    )
    db.commit()
    for tenant, user, provider in (
        (other_tenant, user_id, "whatsapp"),
        (tenant_id, other_user, "whatsapp"),
        (tenant_id, user_id, "facebook"),
    ):
        with pytest.raises(InvalidOAuthState):
            consume_state(db, raw, tenant_id=tenant, user_id=user, provider=provider)
    context = consume_state(db, raw, tenant_id=tenant_id, user_id=user_id, provider="whatsapp")
    assert context == {"flow": "connect"}
    db.commit()
    with pytest.raises(InvalidOAuthState):
        consume_state(db, raw, tenant_id=tenant_id, user_id=user_id, provider="whatsapp")
    late = issue_state(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        provider="whatsapp",
        ttl_seconds=60,
        now=datetime.now(UTC) - timedelta(minutes=5),
    )
    with pytest.raises(InvalidOAuthState):
        consume_state(db, late, tenant_id=tenant_id, user_id=user_id, provider="whatsapp")
    stored = db.execute(text("SELECT state_hash FROM oauth_states")).scalars().all()
    assert raw not in stored


# --- event routing ---------------------------------------------------------------------------


def test_events_route_only_to_the_live_native_account(app: Any, db: Session) -> None:
    a_tenant, a_bot, _ = _org(app, db)
    b_tenant, b_bot, _ = _org(app, db)
    a_account = _native(db, a_tenant, a_bot, "pnid-a")
    _native(db, b_tenant, b_bot, "pnid-b")
    seen: list[UUID] = []
    saved = dict(meta_events._PROCESSORS)
    try:
        meta_events._PROCESSORS.clear()
        meta_events.register_processor(
            "whatsapp", "message", lambda _db, _s, account, _e: seen.append(account.tenant_id)
        )
        settings = build_test_settings(meta_native_enabled=True)

        def event(target: str, kind: str = "message") -> meta_events.MetaEvent:
            return meta_events.MetaEvent("whatsapp", kind, target, f"k-{uuid4().hex}")

        assert meta_events.dispatch(db, settings, event("pnid-a")) == "processed"
        assert meta_events.dispatch(db, settings, event("pnid-a", "status")) == "ignored"
        assert meta_events.dispatch(db, settings, event("pnid-unknown")) == "unrouted"
        assert seen == [a_tenant]
        connection = db.get(ChannelConnection, a_account.connection_id)
        assert connection is not None
        connection.status = "paused"
        db.commit()
        assert meta_events.dispatch(db, settings, event("pnid-a")) == "unrouted"
    finally:
        meta_events._PROCESSORS.clear()
        meta_events._PROCESSORS.update(saved)


# --- flag and startup ------------------------------------------------------------------------


def test_flag_defaults_off_and_auth_config_reports_it(client: Any) -> None:
    assert build_test_settings().meta_native_enabled is False
    assert client.get("/api/v1/auth/config").json()["meta_native"] is False


def test_startup_refuses_flag_without_valid_token_keys() -> None:
    with pytest.raises(RuntimeError, match="META_TOKEN_ENCRYPTION_KEYS"):
        validate_startup_settings(build_test_settings(meta_native_enabled=True))
    validate_startup_settings(
        build_test_settings(
            meta_native_enabled=True,
            meta_token_encryption_keys=SecretStr(Fernet.generate_key().decode()),
        )
    )


def test_production_flag_needs_the_meta_app_settings() -> None:
    settings: dict[str, Any] = {
        "meta_native_enabled": True,
        "meta_token_encryption_keys": SecretStr(Fernet.generate_key().decode()),
    }
    with pytest.raises(RuntimeError, match="META_APP_ID"):
        validate_startup_settings(
            build_test_settings(
                environment="production",
                embedding_provider="openai",
                embedding_test_stub=False,
                chat_stub_model=False,
                channel_secret_encryption_keys=SecretStr(Fernet.generate_key().decode()),
                **settings,
            )
        )


# --- accounts list ---------------------------------------------------------------------------


def test_meta_accounts_list_is_tenant_scoped_and_flag_gated(app: Any, db: Session) -> None:
    from app.core.config import get_settings

    users = seeded_tenant(app, db, prefix=f"meta-list-{uuid4().hex[:8]}")
    other = seeded_tenant(app, db, prefix=f"meta-list-{uuid4().hex[:8]}")
    try:
        mine = _native(db, users.tenant_id, UUID(make_bot(users)["id"]), "pnid-list-a")
        _native(db, other.tenant_id, UUID(make_bot(other)["id"]), "pnid-list-b")
        path = f"/api/v1/tenants/{users.tenant_id}/meta/accounts"
        assert users.call("viewer", "GET", path).status_code == 404
        app.dependency_overrides[get_settings] = lambda: build_test_settings(
            meta_native_enabled=True
        )
        answer = users.call("viewer", "GET", path)
        assert answer.status_code == 200
        accounts = answer.json()["accounts"]
        assert [a["id"] for a in accounts] == [str(mine.id)]
        assert "ciphertext" not in answer.text and "many_base_url" not in answer.text
        assert other.call("admin", "GET", path).status_code in (403, 404)
    finally:
        users.cleanup()
        other.cleanup()
