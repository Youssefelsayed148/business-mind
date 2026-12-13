"""D2c WhatsApp campaign routes, roles, tenant isolation, the flag, and WABA-level events.

Ported/adapted from Many `test_routes_whatsapp_outreach.py` (campaigns, health, settings).
Every Meta call goes to a MockGraphTransport; no network.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import Job, MetaChannelAccount
from app.meta.events import MetaEvent, dispatch, resolve_account
from app.meta.graph.testing import MockGraphTransport
from app.meta.registry import load_meta_engine
from app.meta.whatsapp_campaigns import engine, policy
from app.meta.whatsapp_campaigns.models import WhatsappCampaign
from app.meta.whatsapp_outreach.models import WhatsappTemplate
from tests.test_meta_wa_campaigns_engine import (
    BODY,
    MAPPING,
    contact,
    drain,
    healthy,
    recipients,
    sent_ok,
)
from tests.test_meta_whatsapp_messaging import graph as graph  # noqa: F401 (fixture)
from tests.test_meta_whatsapp_messaging import meta_settings, native_whatsapp

PREFIX = "/api/v1/tenants/{tenant_id}/meta/whatsapp"


@pytest.fixture
def settings() -> Iterator[Settings]:
    load_meta_engine()
    yield meta_settings()


def base(tenant_id: Any) -> str:
    return PREFIX.format(tenant_id=tenant_id)


def create(users: Any, account: MetaChannelAccount, **extra: Any) -> dict[str, Any]:
    body = {
        "account_id": str(account.id),
        "name": "Spring offer",
        "template_name": "spring_offer",
        "template_language": "en_US",
        "variable_mapping": MAPPING,
        **extra,
    }
    response = users.call("admin", "POST", base(users.tenant_id) + "/campaigns", json=body)
    assert response.status_code == 201, response.text
    return dict(response.json())


def approve(db: Session, campaign_id: str) -> WhatsappCampaign:
    campaign = db.get(WhatsappCampaign, campaign_id)
    assert campaign is not None
    campaign.template_status = "approved"
    campaign.template_category = "marketing"
    campaign.template_components = BODY
    db.commit()
    return campaign


def test_flag_off_answers_404_on_every_campaign_route(
    app: Any, db: Session, settings: Settings
) -> None:
    users, _, account = native_whatsapp(app, db, prefix="waa-flag", settings=settings)
    campaign = create(users, account)
    app.dependency_overrides[get_settings] = lambda: meta_settings(meta_native_enabled=False)
    root = base(users.tenant_id)
    cid, aid = campaign["id"], account.id
    for method, path in (
        ("GET", "/campaigns"),
        ("POST", "/campaigns"),
        ("GET", f"/campaigns/{cid}"),
        ("PATCH", f"/campaigns/{cid}"),
        ("POST", f"/campaigns/{cid}/dry-run"),
        ("POST", f"/campaigns/{cid}/start"),
        ("POST", f"/campaigns/{cid}/pause"),
        ("POST", f"/campaigns/{cid}/resume"),
        ("POST", f"/campaigns/{cid}/cancel"),
        ("GET", f"/campaigns/{cid}/stats"),
        ("GET", "/health"),
        ("POST", f"/health/{aid}/refresh"),
        ("PATCH", f"/outreach-settings/{aid}"),
    ):
        response = users.call("admin", method, root + path, json={})
        assert response.status_code == 404, (method, path, response.text)
        assert response.json() == {"detail": "Not Found"}


def test_create_queues_template_sync_and_viewer_cannot_change_or_start(
    app: Any, db: Session, settings: Settings
) -> None:
    users, _, account = native_whatsapp(app, db, prefix="waa-roles", settings=settings)
    healthy(db, account)
    campaign = create(users, account)
    assert campaign["status"] == "draft" and campaign["template_status"] == "unknown"
    sync = db.scalar(select(Job).where(Job.type == engine.TEMPLATE_JOB))
    assert sync is not None and sync.payload == {"account_id": str(account.id)}
    approve(db, campaign["id"])
    root = base(users.tenant_id) + f"/campaigns/{campaign['id']}"

    for role in ("viewer", "editor"):
        assert users.call(role, "POST", root + "/start").status_code == 403
        assert users.call(role, "POST", root + "/cancel").status_code == 403
        assert users.call(role, "PATCH", root, json={"name": "x"}).status_code == 403
        assert users.call(role, "GET", root).status_code == 200
        assert users.call(role, "GET", root + "/stats").status_code == 200
    assert db.scalar(select(Job).where(Job.type == engine.START_JOB)) is None

    started = users.call("admin", "POST", root + "/start")
    assert started.status_code == 202, started.text
    assert db.scalar(select(Job).where(Job.type == engine.START_JOB)) is not None


def test_start_refuses_unapproved_template_and_unhealthy_account(
    app: Any, db: Session, settings: Settings
) -> None:
    users, _, account = native_whatsapp(app, db, prefix="waa-refuse", settings=settings)
    campaign = create(users, account)
    path = base(users.tenant_id) + f"/campaigns/{campaign['id']}/start"
    response = users.call("admin", "POST", path)
    assert (response.status_code, response.json()["error"]["code"]) == (
        409,
        "TEMPLATE_NOT_APPROVED",
    )
    approve(db, campaign["id"])
    response = users.call("admin", "POST", path)  # health never polled
    assert (response.status_code, response.json()["error"]["code"]) == (409, "HEALTH_UNKNOWN")


def test_full_lifecycle_dry_run_start_pause_resume_cancel_and_stats(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    users, connection, account = native_whatsapp(app, db, prefix="waa-life", settings=settings)
    healthy(db, account)
    for wa_id in ("15550000101", "15550000102"):
        contact(db, connection, wa_id)
    contact(db, connection, "15550000103", consent="unknown")
    contact(db, connection, "15550000104", consent="opted_out")
    campaign = create(users, account)
    approve(db, campaign["id"])
    root = base(users.tenant_id) + f"/campaigns/{campaign['id']}"

    dry = users.call("admin", "POST", root + "/dry-run", json={})
    assert dry.status_code == 200, dry.text
    assert dry.json()["eligible"] == 2
    assert dry.json()["terminal_skips"]["reasons"] == {
        "marketing_consent_required": 1,
        "contact_opted_out": 1,
    }
    assert not graph.calls  # a dry run never sends

    assert users.call("admin", "POST", root + "/start").status_code == 202
    db.query(Job).filter(Job.type == engine.TEMPLATE_JOB).delete()
    db.commit()
    # Start freezes the audience; pause before the first batch.
    from tests.test_meta_wa_campaigns_engine import run_next

    assert run_next(db, settings) is not None
    paused = users.call("admin", "POST", root + "/pause")
    assert paused.json()["status"] == "paused", paused.text
    assert users.call("admin", "POST", root + "/pause").status_code == 409
    drain(db, settings)  # the queued dispatch sees a paused campaign and sends nothing
    assert not graph.calls

    stale = users.call("admin", "POST", root + "/resume", json={"note": "checked"})
    assert stale.json()["error"]["code"] == "HEALTH_UNCONFIRMED"
    account_row = db.get(MetaChannelAccount, account.id)
    assert account_row is not None
    policy.update_account_settings(
        account_row, health_checked_at=datetime.now(UTC) + timedelta(seconds=1)
    )
    db.commit()
    resumed = users.call("admin", "POST", root + "/resume", json={"note": "checked"})
    assert resumed.status_code == 200 and resumed.json()["status"] == "running", resumed.text

    sent_ok(graph, 2)
    drain(db, settings)
    stats = users.call("viewer", "GET", root + "/stats").json()
    assert stats["recipient_statuses"] == {"sent": 2, "skipped_not_eligible": 1}
    assert stats["reasons"] == {"marketing_consent_required": 1}
    assert stats["campaign"]["status"] == "completed"
    assert stats["campaign"]["sent_count"] == 2
    assert set(recipients(db, approve(db, campaign["id"]))) == {
        "15550000101",
        "15550000102",
        "15550000103",
    }
    assert users.call("admin", "POST", root + "/cancel").status_code == 409  # completed

    second = create(users, account, name="Second")
    cancelled = users.call(
        "admin", "POST", base(users.tenant_id) + f"/campaigns/{second['id']}/cancel"
    )
    assert cancelled.json()["status"] == "cancelled"


def test_health_list_refresh_and_outreach_settings(
    app: Any, db: Session, settings: Settings
) -> None:
    users, _, account = native_whatsapp(app, db, prefix="waa-health", settings=settings)
    root = base(users.tenant_id)
    items = users.call("viewer", "GET", root + "/health").json()["items"]
    assert len(items) == 1
    assert items[0]["blocked_reason"] == "health_unknown"
    assert items[0]["daily_cap"] == policy.DEFAULT_DAILY_CAP

    refresh = users.call("admin", "POST", root + f"/health/{account.id}/refresh")
    assert refresh.status_code == 202
    assert users.call("admin", "POST", root + f"/health/{account.id}/refresh").status_code == 429
    assert db.scalar(select(Job).where(Job.type == engine.HEALTH_JOB)) is not None
    assert users.call("viewer", "POST", root + f"/health/{account.id}/refresh").status_code == 403

    patched = users.call(
        "admin",
        "PATCH",
        root + f"/outreach-settings/{account.id}",
        json={"outreach_daily_cap": 40, "ctwa_counts_as_consent": True},
    )
    assert patched.status_code == 200, patched.text
    assert (patched.json()["daily_cap"], patched.json()["ctwa_counts_as_consent"]) == (40, True)
    denied = users.call(
        "viewer", "PATCH", root + f"/outreach-settings/{account.id}", json={"outreach_daily_cap": 1}
    )
    assert denied.status_code == 403


def test_tenant_a_cannot_see_or_change_tenant_b(app: Any, db: Session, settings: Settings) -> None:
    users_a, _, account_a = native_whatsapp(app, db, prefix="waa-iso-a", settings=settings)
    users_b, _, account_b = native_whatsapp(
        app, db, prefix="waa-iso-b", phone="100200301", settings=settings
    )
    campaign_b = create(users_b, account_b)
    root_a = base(users_a.tenant_id)
    for method, path, body in (
        ("GET", f"/campaigns/{campaign_b['id']}", None),
        ("GET", f"/campaigns/{campaign_b['id']}/stats", None),
        ("PATCH", f"/campaigns/{campaign_b['id']}", {"name": "stolen"}),
        ("POST", f"/campaigns/{campaign_b['id']}/start", None),
        ("POST", f"/campaigns/{campaign_b['id']}/cancel", None),
        ("POST", f"/campaigns/{campaign_b['id']}/dry-run", {}),
        ("POST", f"/health/{account_b.id}/refresh", None),
        ("PATCH", f"/outreach-settings/{account_b.id}", {"outreach_daily_cap": 1}),
    ):
        response = users_a.call("admin", method, root_a + path, json=body)
        assert response.status_code == 404, (method, path, response.text)
    # Tenant A cannot create a campaign on tenant B's number.
    response = users_a.call(
        "admin",
        "POST",
        root_a + "/campaigns",
        json={
            "account_id": str(account_b.id),
            "name": "x",
            "template_name": "spring_offer",
            "template_language": "en_US",
        },
    )
    assert response.status_code == 404
    assert users_a.call("admin", "GET", root_a + "/campaigns").json()["items"] == []
    assert [
        i["account_id"] for i in users_a.call("admin", "GET", root_a + "/health").json()["items"]
    ] == [str(account_a.id)]
    # Tenant B's own tenant path with tenant A's session: not a member.
    other = users_a.call("admin", "GET", base(users_b.tenant_id) + "/campaigns")
    assert other.status_code in {403, 404}
    db.expire_all()
    stored = db.get(WhatsappCampaign, campaign_b["id"])
    assert stored is not None and stored.name == "Spring offer" and stored.status == "draft"


def template_event(waba: str, name: str = "spring_offer", status: str = "PAUSED") -> MetaEvent:
    return MetaEvent(
        platform="whatsapp",
        kind="template_status",
        external_account_id=waba,
        event_key=f"{waba}:{name}:{status}",
        payload={
            "event": status,
            "message_template_name": name,
            "message_template_language": "en_US",
        },
    )


def test_waba_events_resolve_to_one_tenant_only(app: Any, db: Session, settings: Settings) -> None:
    users_a, _, account_a = native_whatsapp(app, db, prefix="waba-a", settings=settings)
    users_b, _, account_b = native_whatsapp(
        app, db, prefix="waba-b", phone="100200302", settings=settings
    )
    campaign_a = approve(db, create(users_a, account_a)["id"])
    campaign_b = approve(db, create(users_b, account_b)["id"])

    # Both tenants' numbers sit under WABA 900800: refused, nobody is touched.
    assert resolve_account(db, "whatsapp", "900800") is None
    assert dispatch(db, settings, template_event("900800")) == "unrouted"
    db.commit()
    db.refresh(campaign_a)
    assert campaign_a.template_status == "approved"

    # Once only tenant A's number is under the WABA, the event routes to tenant A only.
    row_b = db.get(MetaChannelAccount, account_b.id)
    assert row_b is not None
    row_b.parent_external_id = "900801"
    db.commit()
    resolved = resolve_account(db, "whatsapp", "900800")
    assert resolved is not None and resolved.tenant_id == users_a.tenant_id
    assert resolve_account(db, "whatsapp", account_a.external_id) is not None  # phone id still wins
    assert dispatch(db, settings, template_event("900800")) == "processed"
    db.commit()
    db.refresh(campaign_a)
    db.refresh(campaign_b)
    assert campaign_a.template_status == "paused"
    assert campaign_b.template_status == "approved"
    # Messenger/Instagram resolution is unchanged (no WABA fallback).
    assert resolve_account(db, "messenger", "900800") is None


def test_phone_quality_event_pauses_running_campaign(
    app: Any, db: Session, settings: Settings
) -> None:
    users, _, account = native_whatsapp(app, db, prefix="waba-quality", settings=settings)
    campaign = approve(db, create(users, account)["id"])
    campaign.status = "running"
    db.commit()
    outcome = dispatch(
        db,
        settings,
        MetaEvent(
            platform="whatsapp",
            kind="phone_quality",
            external_account_id="900800",
            event_key="quality-1",
            payload={"display_phone_number": "", "event": "FLAGGED", "current_limit": "TIER_1K"},
        ),
    )
    db.commit()
    assert outcome == "processed"
    db.refresh(campaign)
    assert (campaign.status, campaign.paused_reason) == ("paused", "account_health")
    row = db.get(MetaChannelAccount, account.id)
    assert row is not None and policy.account_health(row).outreach_paused


def test_health_poll_with_a_dead_token_asks_for_a_reconnect(
    app: Any, db: Session, graph: MockGraphTransport, settings: Settings
) -> None:
    _, connection, account = native_whatsapp(app, db, prefix="waa-dead", settings=settings)
    engine.enqueue_once(
        db,
        settings,
        tenant_id=account.tenant_id,
        job_type=engine.HEALTH_JOB,
        key="account_id",
        value=account.id,
    )
    db.commit()
    graph.reply({"error": {"message": "expired", "code": 190}}, status_code=401)
    drain(db, settings)
    db.refresh(account)
    db.refresh(connection)
    assert (account.status, connection.health_status, connection.health_reason) == (
        "needs_reauth",
        "degraded",
        "token_expired",
    )


def test_a_newer_template_sync_counts_for_an_existing_campaign(
    app: Any, db: Session, settings: Settings
) -> None:
    users, connection, account = native_whatsapp(app, db, prefix="waa-tpl", settings=settings)
    campaign = create(users, account)
    root = base(users.tenant_id) + f"/campaigns/{campaign['id']}"
    db.add(
        WhatsappTemplate(
            tenant_id=account.tenant_id,
            connection_id=connection.id,
            name="spring_offer",
            language="en_US",
            category="marketing",
            status="approved",
            components=BODY,
            last_synced_at=datetime.now(UTC),
        )
    )
    db.commit()
    assert users.call("admin", "POST", root + "/dry-run", json={}).status_code == 200
    assert users.call("viewer", "GET", root).json()["template_status"] == "approved"
    response = users.call("admin", "POST", root + "/start")
    assert response.json()["error"]["code"] == "HEALTH_UNKNOWN"  # past the template check
