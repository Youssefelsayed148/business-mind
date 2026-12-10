"""D5a daily Instagram token refresh (scheduled task).

Adapted from Many `test_instagram_token_refresh.py`: the documented refresh endpoint and
parameters, a Meta error raises, a network error never leaks the token, success stores the new
encrypted token and expiry, failure keeps the old token, a token under 24 hours old is not sent
to Meta, an expired token is marked without calling Meta, only tokens expiring within the
window are picked, the run counts outcomes, the schedule is registered daily at 03:30 UTC and
the account answer shows the token expiry. Business Mind difference: a failed refresh marks
the account (connection health "degraded" with a reason); a later success clears it.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChannelConnection, ChannelCredential, MetaChannelAccount
from app.meta import registry, scheduling
from app.meta.credentials import read_credential
from app.meta.graph import GraphConfig, GraphError, GraphTimeoutError
from app.meta.graph.testing import MockGraphTransport
from app.meta.instagram import tokens
from app.meta.instagram.graph import refresh_long_lived_token
from tests.helpers import TenantUsers, audit_actions
from tests.test_meta_instagram_connect import (
    BASE,
    IG_2,
    LONG_TOKEN,
    IgGraph,
    connect_instagram,
    connect_unified,
    install_graph,
    settings_on,
    tenant,
)

NEW_TOKEN = "ig-refreshed-token-0123456789abcdef"
CONFIG = GraphConfig(api_version="v26.0")


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[IgGraph]:
    yield install_graph(monkeypatch)


def test_refresh_calls_the_documented_endpoint() -> None:
    mock = MockGraphTransport().reply(
        {"access_token": NEW_TOKEN, "token_type": "bearer", "expires_in": 5_183_944}
    )
    data = refresh_long_lived_token(mock, CONFIG, LONG_TOKEN)
    assert data["access_token"] == NEW_TOKEN
    call = mock.last
    assert call.method == "GET" and call.path == "/refresh_access_token"
    assert call.params == {"grant_type": "ig_refresh_token"}
    assert call.token == LONG_TOKEN and call.token_location == "query"


def test_refresh_errors_raise_without_the_token() -> None:
    mock = MockGraphTransport().reply(
        {"error": {"code": 190, "message": f"Session expired {LONG_TOKEN}"}}, status_code=400
    )
    with pytest.raises(GraphError) as error:
        refresh_long_lived_token(mock, CONFIG, LONG_TOKEN)
    assert LONG_TOKEN not in str(error.value)
    mock.reply({"token_type": "bearer"})
    with pytest.raises(GraphError):
        refresh_long_lived_token(mock, CONFIG, LONG_TOKEN)
    mock.fail(GraphTimeoutError("Request timed out"))
    with pytest.raises(GraphTimeoutError) as timeout:
        refresh_long_lived_token(mock, CONFIG, LONG_TOKEN)
    assert LONG_TOKEN not in str(timeout.value)


def _legacy(
    app: Any, db: Session, graph: IgGraph, prefix: str
) -> tuple[Any, TenantUsers, dict[str, Any]]:
    settings = settings_on()
    users = tenant(app, db, prefix, settings)
    item = connect_instagram(users, graph).json()["connected"][0]
    return settings, users, item


def _credential(db: Session, item: dict[str, Any]) -> ChannelCredential:
    db.expire_all()
    credential = db.scalar(
        select(ChannelCredential).where(
            ChannelCredential.connection_id == UUID(item["connection_id"])
        )
    )
    assert credential is not None
    return credential


def _age(db: Session, item: dict[str, Any], *, expires_in: timedelta, age: timedelta) -> None:
    credential = _credential(db, item)
    now = datetime.now(UTC)
    credential.expires_at = now + expires_in
    credential.updated_at = now - age
    db.commit()


def _state(db: Session, item: dict[str, Any]) -> tuple[MetaChannelAccount, ChannelConnection]:
    db.expire_all()
    account = db.get(MetaChannelAccount, UUID(item["id"]))
    connection = db.get(ChannelConnection, UUID(item["connection_id"]))
    assert account is not None and connection is not None
    return account, connection


def test_refresh_success_stores_the_new_encrypted_token_and_expiry(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, _users, item = _legacy(app, db, graph, "ig-tok-ok")
    _age(db, item, expires_in=timedelta(days=5), age=timedelta(days=55))
    version = _credential(db, item).key_version
    graph.hosts.clear()
    graph.mock.reply({"access_token": NEW_TOKEN, "token_type": "bearer", "expires_in": 5_184_000})
    now = datetime.now(UTC)
    counts = tokens.refresh_expiring_tokens(db, settings, now)
    assert counts["refreshed"] == 1 and counts["failed"] == 0
    assert graph.hosts == ["instagram"] and graph.mock.last.token == LONG_TOKEN
    assert graph.configs[-1].app_id == "ig-app-9"
    credential = _credential(db, item)
    assert credential.key_version == version + 1
    assert NEW_TOKEN not in credential.ciphertext
    assert credential.expires_at is not None
    assert abs(credential.expires_at - (now + timedelta(days=60))) < timedelta(seconds=5)
    assert (
        read_credential(
            db,
            tenant_id=credential.tenant_id,
            connection_id=credential.connection_id,
            kind="access_token",
            key_value=settings.meta_token_encryption_keys,
        )
        == NEW_TOKEN
    )
    account, connection = _state(db, item)
    assert account.status == "connected" and connection.health_status == "healthy"
    assert audit_actions(db, "meta_instagram.token_refreshed", account.tenant_id)


def test_refresh_failure_keeps_the_old_token_and_marks_the_account(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, users, item = _legacy(app, db, graph, "ig-tok-fail")
    _age(db, item, expires_in=timedelta(days=3), age=timedelta(days=57))
    before = _credential(db, item)
    old_cipher, old_expiry = before.ciphertext, before.expires_at
    graph.mock.reply({"error": {"code": 190, "message": "invalid"}}, status_code=400)
    counts = tokens.refresh_expiring_tokens(db, settings)
    assert counts["failed"] == 1
    after = _credential(db, item)
    assert after.ciphertext == old_cipher and after.expires_at == old_expiry
    account, connection = _state(db, item)
    # The token still works: the account stays connected but is marked.
    assert account.status == "connected"
    assert connection.health_status == "degraded"
    assert connection.health_reason == tokens.FAILED_REASON
    assert "token_refresh_failed_at" in account.settings
    assert audit_actions(db, "meta_instagram.token_refresh_failed", account.tenant_id)
    url = BASE.format(tid=users.tenant_id) + f"/accounts/{item['id']}"
    shown = users.call("viewer", "GET", url).json()
    assert shown["health_status"] == "degraded"
    assert shown["health_reason"] == tokens.FAILED_REASON

    # The next successful run clears the mark.
    graph.mock.reply({"access_token": NEW_TOKEN, "expires_in": 5_184_000})
    assert tokens.refresh_expiring_tokens(db, settings)["refreshed"] == 1
    account, connection = _state(db, item)
    assert connection.health_status == "healthy" and connection.health_reason is None
    assert "token_refresh_failed_at" not in account.settings


def test_too_young_token_is_not_sent_to_meta(app: Any, db: Session, graph: IgGraph) -> None:
    settings, _users, item = _legacy(app, db, graph, "ig-tok-young")
    _age(db, item, expires_in=timedelta(days=5), age=timedelta(hours=2))
    calls = len(graph.mock.calls)
    counts = tokens.refresh_expiring_tokens(db, settings)
    assert counts["too_young"] == 1 and len(graph.mock.calls) == calls


def test_expired_token_marks_needs_reauth_without_calling_meta(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, _users, item = _legacy(app, db, graph, "ig-tok-exp")
    _age(db, item, expires_in=timedelta(hours=-1), age=timedelta(days=61))
    calls = len(graph.mock.calls)
    counts = tokens.refresh_expiring_tokens(db, settings)
    assert counts["expired"] == 1 and len(graph.mock.calls) == calls
    account, connection = _state(db, item)
    assert account.status == "needs_reauth"
    assert connection.health_status == "unhealthy"
    assert connection.health_reason == tokens.EXPIRED_REASON
    assert audit_actions(db, "meta_instagram.token_expired", account.tenant_id)
    # A needs_reauth account is no longer picked by later runs.
    assert tokens.due_credentials(db) == []


def test_only_live_instagram_login_tokens_inside_the_window_are_due(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings, users, near = _legacy(app, db, graph, "ig-tok-due")
    unified = connect_unified(users, graph, (IG_2,)).json()["connected"][0]
    _age(db, near, expires_in=timedelta(days=9), age=timedelta(days=51))
    assert _credential(db, unified).expires_at is None  # Unified tokens carry no expiry
    due = tokens.due_credentials(db)
    assert [target.account_id for target in due] == [UUID(near["id"])]

    # Outside the window: not due.
    _age(db, near, expires_in=timedelta(days=11), age=timedelta(days=49))
    assert tokens.due_credentials(db) == []
    # Disconnected: not due (its token is gone anyway).
    _age(db, near, expires_in=timedelta(days=2), age=timedelta(days=58))
    users.call("admin", "DELETE", BASE.format(tid=users.tenant_id) + f"/accounts/{near['id']}")
    assert tokens.due_credentials(db) == []
    assert tokens.refresh_expiring_tokens(db, settings) == {
        "refreshed": 0,
        "too_young": 0,
        "expired": 0,
        "failed": 0,
        "skipped": 0,
    }


def test_schedule_is_registered_daily_at_0330_utc() -> None:
    assert "app.meta.instagram" in registry._MODULES
    registry.load_meta_engine()
    schedule = scheduling.registered()[tokens.SCHEDULE_NAME]
    assert schedule.daily_at_minute == 210 and schedule.interval_seconds is None
    assert schedule is tokens.SCHEDULE


def test_scheduled_handler_runs_through_the_scheduler(
    app: Any, db: Session, graph: IgGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, _users, item = _legacy(app, db, graph, "ig-tok-sched")
    _age(db, item, expires_in=timedelta(days=4), age=timedelta(days=56))
    graph.mock.reply({"access_token": NEW_TOKEN, "expires_in": 5_184_000})
    # Only this schedule is due in this run.
    monkeypatch.setattr(scheduling, "_REGISTRY", {tokens.SCHEDULE_NAME: tokens.SCHEDULE})
    scheduling.ensure_schedules(db, now=datetime.now(UTC) - timedelta(days=2))
    ran = scheduling.run_due_task(db, "worker-test", settings)
    assert ran == tokens.SCHEDULE_NAME
    token = read_credential(
        db,
        tenant_id=_users.tenant_id,
        connection_id=UUID(item["connection_id"]),
        kind="access_token",
        key_value=settings.meta_token_encryption_keys,
    )
    assert token == NEW_TOKEN
