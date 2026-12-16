"""W1.4: setup wizard API (docs/W1-ONBOARDING-DESIGN.md section 4) and the organization rename (D6).

Flag off first: every route answers 404 and the config does not mention it. Then the derived
state, skips, dismissal, the lock codes, who may call it, and the rename.
"""

import secrets
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session as OrmSession

from app.core.config import get_settings
from app.db.models import AuditEvent, ChannelConnection, Tenant
from app.db.models.knowledge import Source
from tests.conftest import build_test_settings, csrf_headers
from tests.helpers import create_tenant, logged_in, make_bot, seeded_tenant

ON: dict[str, Any] = {"onboarding_wizard_enabled": True}


def use(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def url(tenant_id: Any, suffix: str = "") -> str:
    return f"/api/v1/onboarding/{tenant_id}{suffix}"


def steps(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["key"]: s for s in body["steps"]}


# --- flag off -----------------------------------------------------------------------------------


def test_flag_off_every_route_is_404_and_config_is_silent(app: FastAPI, db: OrmSession) -> None:
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    assert admin.get(url(users.tenant_id)).status_code == 404
    headers = csrf_headers(admin)
    for method, suffix in (
        ("POST", "/steps/bot/skip"),
        ("DELETE", "/steps/bot/skip"),
        ("POST", "/dismiss"),
        ("POST", "/reopen"),
    ):
        assert (
            admin.request(method, url(users.tenant_id, suffix), headers=headers).status_code == 404
        )
    assert "onboarding_wizard" not in admin.get("/api/v1/auth/config").json()
    assert db.scalar(text("SELECT count(*) FROM onboarding_state")) == 0


# --- derived state ------------------------------------------------------------------------------


def test_initial_state_is_derived_from_real_data(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    empty = admin.get(url(users.tenant_id))
    assert empty.status_code == 200, empty.text
    body = empty.json()
    assert body["enabled"] is True and body["dismissed"] is False and body["completed"] is False
    assert [s["key"] for s in body["steps"]] == ["profile", "channels", "documents", "bot", "test"]
    assert body["progress"] == {"done": 0, "total": 5}
    assert steps(body)["profile"]["status"] == "todo"  # no assistant yet
    make_bot(users, "Aida")
    got = steps(admin.get(url(users.tenant_id)).json())
    assert got["profile"]["status"] == "done"
    assert got["bot"]["status"] == "todo"  # a draft bot is not ready yet
    assert got["channels"]["lock"] == "workspace_pending"
    assert got["documents"]["lock"] == "not_available_yet"
    assert got["test"]["lock"] == "not_available_yet"
    assert got["profile"]["lock"] is None and got["bot"]["lock"] is None


def test_a_mapped_workspace_changes_the_channels_lock(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    db.execute(
        text("UPDATE tenants SET many_workspace_id = CAST(:w AS uuid) WHERE id = CAST(:t AS uuid)"),
        {"w": str(uuid4()), "t": str(users.tenant_id)},
    )
    db.commit()
    got = steps(users.as_user("admin").get(url(users.tenant_id)).json())
    assert got["channels"]["lock"] == "not_available_yet"


def test_done_follows_the_data_and_an_active_bot(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    bot = make_bot(users, "Aida")
    db.execute(
        text("UPDATE bots SET status = 'active' WHERE id = CAST(:b AS uuid)"), {"b": bot["id"]}
    )
    db.commit()
    got = steps(users.as_user("admin").get(url(users.tenant_id)).json())
    assert got["bot"]["status"] == "done"


def test_email_lock_shows_once_the_screens_exist(app: FastAPI, db: OrmSession) -> None:
    use(
        app,
        **ON,
        client_owned_bots_enabled=True,
        email_verification_enabled=True,
        email_verification_required=True,
    )
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    body = admin.get(url(users.tenant_id)).json()
    assert body["email"] == {"verified": False, "required": True}
    assert steps(body)["documents"]["lock"] == "email_unverified"
    db.execute(text("UPDATE users SET email_verified_at = now()"))
    db.commit()
    body = admin.get(url(users.tenant_id)).json()
    assert body["email"]["verified"] is True
    assert steps(body)["documents"]["lock"] is None


# --- A3: true state once the native Meta engine is on -----------------------------------------


def _connection(db: OrmSession, tenant_id: Any, bot_id: Any, *, mode: str, status: str) -> None:
    db.add(
        ChannelConnection(
            tenant_id=tenant_id,
            bot_id=bot_id,
            channel="whatsapp",
            display_name="WA",
            mode=mode,
            many_base_url=None if mode == "native" else "https://many.example.test",
            secret_ciphertext=None if mode == "native" else "x",
            status=status,
            health_status="unknown",
        )
    )
    db.commit()


def test_native_on_channels_need_an_active_native_connection(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON, meta_native_enabled=True)
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    bot_id = make_bot(users, "Aida")["id"]
    got = steps(admin.get(url(users.tenant_id)).json())
    assert got["channels"]["lock"] is None  # no Many workspace needed any more
    assert got["channels"]["status"] == "todo"
    _connection(db, users.tenant_id, bot_id, mode="delegated", status="active")
    _connection(db, users.tenant_id, bot_id, mode="native", status="paused")
    assert steps(admin.get(url(users.tenant_id)).json())["channels"]["status"] == "todo"
    _connection(db, users.tenant_id, bot_id, mode="native", status="active")
    assert steps(admin.get(url(users.tenant_id)).json())["channels"]["status"] == "done"
    # Tenant B sees none of tenant A's connection.
    other = seeded_tenant(app, db, prefix="other")
    assert steps(other.as_user("admin").get(url(other.tenant_id)).json())["channels"] == {
        "key": "channels",
        "status": "todo",
        "lock": None,
    }


def test_native_off_keeps_the_delegated_channel_rules(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    bot_id = make_bot(users, "Aida")["id"]
    _connection(db, users.tenant_id, bot_id, mode="delegated", status="active")
    got = steps(users.as_user("admin").get(url(users.tenant_id)).json())
    assert got["channels"] == {"key": "channels", "status": "done", "lock": "workspace_pending"}


def test_documents_are_done_only_once_a_source_is_indexed(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON, client_owned_bots_enabled=True)
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    bot_id = make_bot(users, "Aida")["id"]
    admin.get(url(users.tenant_id))  # makes sure the admin user exists before it is referenced
    creator = UUID(users.users["admin"]["id"])

    def add_source(status: str) -> None:
        db.add(
            Source(
                tenant_id=users.tenant_id,
                bot_id=UUID(bot_id),
                kind="txt",
                original_name=f"{status}.txt",
                storage_key=f"test/{uuid4().hex}",
                size_bytes=10,
                sha256=secrets.token_hex(32),
                status=status,
                created_by=creator,
            )
        )
        db.commit()

    for status in ("stored", "queued", "failed", "removed"):
        add_source(status)
    assert steps(admin.get(url(users.tenant_id)).json())["documents"]["status"] == "todo"
    add_source("ingested")
    assert steps(admin.get(url(users.tenant_id)).json())["documents"]["status"] == "done"


# --- skip, dismiss --------------------------------------------------------------------------------


def test_skip_unskip_dismiss_and_reopen(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    headers = csrf_headers(admin)
    skipped = admin.post(url(users.tenant_id, "/steps/documents/skip"), headers=headers)
    assert skipped.status_code == 200 and steps(skipped.json())["documents"]["status"] == "skipped"
    again = admin.post(url(users.tenant_id, "/steps/documents/skip"), headers=headers)
    assert steps(again.json())["documents"]["status"] == "skipped"  # idempotent
    back = admin.delete(url(users.tenant_id, "/steps/documents/skip"), headers=headers)
    assert steps(back.json())["documents"]["status"] == "todo"
    dismissed = admin.post(url(users.tenant_id, "/dismiss"), headers=headers)
    assert dismissed.json()["dismissed"] is True
    assert admin.get(url(users.tenant_id)).json()["dismissed"] is True  # survives a reload
    assert admin.post(url(users.tenant_id, "/reopen"), headers=headers).json()["dismissed"] is False
    actions = set(db.scalars(select(AuditEvent.action)))
    assert {
        "onboarding.skip",
        "onboarding.unskip",
        "onboarding.dismiss",
        "onboarding.reopen",
    } <= actions


def test_all_steps_skipped_counts_as_complete_and_unknown_step_is_422(
    app: FastAPI, db: OrmSession
) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    headers = csrf_headers(admin)
    for key in ("profile", "channels", "documents", "bot", "test"):
        response = admin.post(url(users.tenant_id, f"/steps/{key}/skip"), headers=headers)
        assert response.status_code == 200
    assert response.json()["completed"] is True
    bad = admin.post(url(users.tenant_id, "/steps/nonsense/skip"), headers=headers)
    assert bad.status_code == 422


def test_writes_need_the_csrf_header(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    assert admin.post(url(users.tenant_id, "/dismiss")).status_code == 403


# --- who may call it ------------------------------------------------------------------------------


def test_only_admins_of_that_tenant_and_staff_may_call(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    other = seeded_tenant(app, db, prefix="other")
    path = url(users.tenant_id)
    assert users.as_user("admin").get(path).status_code == 200
    assert users.as_user("staff").get(path).status_code == 200
    for role in ("editor", "viewer"):
        assert users.as_user(role).get(path).status_code == 404
    assert other.as_user("admin").get(path).status_code == 404  # another organization's admin
    assert TestClient(app).get(path).status_code == 401
    assert users.as_user("admin").get(url(uuid4())).status_code == 404
    assert (
        other.as_user("admin")
        .post(url(users.tenant_id, "/dismiss"), headers=csrf_headers(other.as_user("admin")))
        .status_code
        == 404
    )


def test_state_is_per_tenant(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    a = seeded_tenant(app, db, prefix="a")
    b = seeded_tenant(app, db, prefix="b")
    client = a.as_user("admin")
    client.post(url(a.tenant_id, "/dismiss"), headers=csrf_headers(client))
    assert b.as_user("admin").get(url(b.tenant_id)).json()["dismissed"] is False


# --- organization rename (D6) -----------------------------------------------------------------------


def test_rename_by_admin_keeps_slug_and_retention_and_is_audited(
    app: FastAPI, db: OrmSession
) -> None:
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    base = f"/api/v1/tenants/{users.tenant_id}"
    assert (
        admin.patch(base, json={"retention_days": 30}, headers=csrf_headers(admin)).status_code
        == 200
    )
    before = db.get(Tenant, users.tenant_id)
    slug = before.slug  # type: ignore[union-attr]
    renamed = admin.patch(base, json={"name": "  New Name  "}, headers=csrf_headers(admin))
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "New Name"
    db.expire_all()
    after = db.get(Tenant, users.tenant_id)
    assert after.name == "New Name" and after.slug == slug and after.retention_days == 30  # type: ignore[union-attr]
    audits = [
        e.metadata_json
        for e in db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.updated"))
    ]
    assert {"fields": ["name"]} in audits


def test_rename_is_admin_only_and_validated(app: FastAPI, db: OrmSession) -> None:
    users = seeded_tenant(app, db)
    base = f"/api/v1/tenants/{users.tenant_id}"
    for role in ("editor", "viewer"):
        client = users.as_user(role)
        assert (
            client.patch(base, json={"name": "X"}, headers=csrf_headers(client)).status_code == 403
        )
    admin = users.as_user("admin")
    for bad in ({"name": ""}, {"name": "   "}, {"name": "x" * 101}):
        assert admin.patch(base, json=bad, headers=csrf_headers(admin)).status_code == 422
    other = seeded_tenant(app, db, prefix="o2")
    stranger = other.as_user("admin")
    assert (
        stranger.patch(base, json={"name": "Hijack"}, headers=csrf_headers(stranger)).status_code
        == 404
    )


def test_retention_only_patch_behaves_as_before(app: FastAPI, db: OrmSession) -> None:
    client, _ = logged_in(app, "ret@example.com")
    tenant_id = create_tenant(client)
    base = f"/api/v1/tenants/{tenant_id}"
    assert (
        client.patch(base, json={"retention_days": 10}, headers=csrf_headers(client)).json()[
            "retention_days"
        ]
        == 10
    )
    assert (
        client.patch(base, json={}, headers=csrf_headers(client)).json()["retention_days"] is None
    )


def test_screen_checks_follow_real_data_and_can_be_skipped(app: FastAPI, db: OrmSession) -> None:
    use(app, **ON)
    users = seeded_tenant(app, db)
    admin = users.as_user("admin")
    empty = admin.get(url(users.tenant_id)).json()
    assert empty["bot_id"] is None
    assert not any(empty["checks"].values()) and empty["skipped_items"] == []

    bot = make_bot(users, "Aida")
    db.execute(
        text(
            "UPDATE bots SET tone_and_rules = 'Be brief.', config = config || "
            """'{"colour": "#112233", "allowed_domains": ["example.com"]}'::jsonb """
            "WHERE tenant_id = CAST(:t AS uuid)"
        ),
        {"t": str(users.tenant_id)},
    )
    db.commit()
    body = admin.get(url(users.tenant_id)).json()
    assert body["bot_id"] and bot
    checks = body["checks"]
    assert checks["tone"] and checks["appearance"] and checks["domain"]
    assert not checks["website_chat"] and not checks["automation_created"]
    assert not checks["channel_whatsapp"]

    skipped = admin.post(
        url(users.tenant_id, "/steps/channel_facebook/skip"), headers=csrf_headers(admin)
    )
    assert skipped.status_code == 200, skipped.text
    assert skipped.json()["skipped_items"] == ["channel_facebook"]
    assert skipped.json()["progress"] == body["progress"]  # items never change the five steps
