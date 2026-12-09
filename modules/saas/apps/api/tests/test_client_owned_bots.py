"""W2: a client Owner or Admin owns the bot, its knowledge and the playground (ADR-026).

Flag off first: every route answers exactly as before. Then the flag on, in both permission
systems (legacy roles and identity v2), the staff-only list, the publish gate, the playground
cap, trimming and cross-organization isolation. Throwaway database only.
"""

import secrets
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import (
    CLIENT_OWNED_ALLOWED_PERMISSIONS,
    CLIENT_OWNED_PERMISSION_OVERRIDES,
    TENANT_ROUTE_PERMISSIONS,
    TENANT_ROUTE_ROLES,
    client_owned_permission,
)
from app.db.models import Bot
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import ROLES, Org, Person, build_org, make_person

ON: dict[str, Any] = {"client_owned_bots_enabled": True}
# Keys a client may ever see on a bot (the design's allow-list; no secret appears).
BOT_KEYS = {
    "id", "tenant_id", "name", "status", "config", "tone_and_rules", "widget_locator",
    "tier", "published_revision_id", "created_at", "updated_at", "rag_limits",
}  # fmt: skip


def use(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def org_with_plan(app: FastAPI, db: Session, name: str = "Alpha") -> Org:
    org = build_org(app, db, name)
    db.execute(
        text("UPDATE tenants SET plan_label = 'business' WHERE id = CAST(:t AS uuid)"),
        {"t": str(org.tenant_id)},
    )
    db.commit()
    return org


def add_bot(db: Session, tenant_id: UUID, name: str = "Bot") -> UUID:
    bot = Bot(
        id=uuid4(),
        tenant_id=tenant_id,
        name=name,
        status="draft",
        config={"support_email": "a@b.co"},
        tone_and_rules="Be brief.",
        widget_locator="w" + secrets.token_hex(16),
    )
    db.add(bot)
    db.commit()
    return bot.id


def call(person: Person, method: str, path: str, **kwargs: Any) -> Any:
    headers = csrf_headers(person.client) if method != "GET" else {}
    return person.client.request(method, path, headers=headers, **kwargs)


def base(org: Org, bot_id: UUID | None = None) -> str:
    root = f"/api/v1/tenants/{org.tenant_id}"
    return root if bot_id is None else f"{root}/bots/{bot_id}"


def staff_only_message(response: Any) -> bool:
    return response.status_code == 403


# --- the route overrides are narrow and consistent -------------------------------------------


def test_overrides_only_open_staff_only_routes_to_the_allowed_permissions() -> None:
    for key, permission in CLIENT_OWNED_PERMISSION_OVERRIDES.items():
        assert TENANT_ROUTE_ROLES[key] == "platform_staff_only"
        assert permission in CLIENT_OWNED_ALLOWED_PERMISSIONS
    for key, permission in TENANT_ROUTE_PERMISSIONS.items():
        opened = client_owned_permission(*key)
        if permission in ("rag.settings", "org.delete"):
            assert opened is None, key  # RAG settings, deletion and purge stay staff only
        if opened is not None:
            assert TENANT_ROUTE_ROLES[key] == "platform_staff_only"
            assert opened in CLIENT_OWNED_ALLOWED_PERMISSIONS


# --- flag off: byte-for-byte today ------------------------------------------------------------


@pytest.mark.parametrize("v2", [False, True])
def test_flag_off_clients_are_refused_everywhere_and_the_bot_stays_trimmed(
    app: FastAPI, db: Session, v2: bool
) -> None:
    use(app, identity_v2_enabled=v2)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    admin = org.people["admin"]
    owner = org.people["owner"]
    for person in (admin, owner):
        assert call(person, "POST", base(org) + "/bots", json={"name": "X"}).status_code == 403
        assert call(person, "PATCH", base(org, bot_id), json={"name": "Y"}).status_code == 403
        assert call(person, "GET", base(org, bot_id) + "/tone-and-rules").status_code == 403
        assert call(person, "GET", base(org, bot_id) + "/readiness").status_code == 403
        assert call(person, "DELETE", base(org, bot_id)).status_code == 403
        assert (
            call(person, "POST", base(org, bot_id) + "/playground/messages", json={"text": "hi"})
        ).status_code == 403
        assert (
            call(person, "POST", base(org, bot_id) + "/playground/conversation/new")
        ).status_code == 403
    shown = call(admin, "GET", base(org, bot_id)).json()
    assert shown["config"] == {} and shown["tone_and_rules"] is None
    assert shown["widget_locator"] is None
    assert "client_owned_bots" not in admin.client.get("/api/v1/auth/config").json()


# --- flag on, legacy roles ---------------------------------------------------------------------


def test_legacy_admin_creates_edits_and_archives_a_bot(app: FastAPI, db: Session) -> None:
    use(app, **ON)
    org = org_with_plan(app, db)
    admin = org.people["admin"]
    created = call(admin, "POST", base(org) + "/bots", json={"name": "Shop helper"})
    assert created.status_code == 201, created.text
    bot_id = created.json()["id"]
    shown = call(admin, "GET", base(org, UUID(bot_id))).json()
    assert shown["widget_locator"], "an Owner or Admin sees the full bot"
    patched = call(
        admin,
        "PATCH",
        base(org, UUID(bot_id)),
        json={"name": "Shop", "config": {"support_email": "help@shop.example"}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["config"]["support_email"] == "help@shop.example"
    tone = call(admin, "PATCH", base(org, UUID(bot_id)), json={"tone_and_rules": "Be kind."})
    assert tone.json()["tone_and_rules"] == "Be kind."
    assert call(admin, "GET", base(org, UUID(bot_id)) + "/tone-and-rules").status_code == 200
    assert call(admin, "GET", base(org, UUID(bot_id)) + "/readiness").status_code == 200
    archived = call(admin, "DELETE", base(org, UUID(bot_id)))
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    actions = {
        r[0]
        for r in db.execute(
            text("SELECT action FROM audit_events WHERE tenant_id = CAST(:t AS uuid)"),
            {"t": str(org.tenant_id)},
        )
    }
    assert {"bot.created", "bot.updated", "bot.archived"} <= actions


def test_legacy_other_roles_cannot_edit_and_see_a_trimmed_bot(app: FastAPI, db: Session) -> None:
    use(app, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    for role in ("manager", "agent", "viewer"):
        person = org.people[role]
        assert call(person, "POST", base(org) + "/bots", json={"name": "X"}).status_code == 403
        assert call(person, "PATCH", base(org, bot_id), json={"name": "Y"}).status_code == 403
        assert call(person, "GET", base(org, bot_id) + "/tone-and-rules").status_code == 403
        assert call(person, "DELETE", base(org, bot_id)).status_code == 403
        shown = call(person, "GET", base(org, bot_id)).json()
        assert shown["config"] == {} and shown["tone_and_rules"] is None
        assert shown["widget_locator"] is None


def test_bot_quota_is_still_enforced_for_a_client(app: FastAPI, db: Session) -> None:
    use(app, **ON)
    org = build_org(app, db, "Freebie")
    db.execute(
        text("UPDATE tenants SET plan_label = 'free' WHERE id = CAST(:t AS uuid)"),
        {"t": str(org.tenant_id)},
    )
    db.commit()
    add_bot(db, org.tenant_id)
    refused = call(org.people["admin"], "POST", base(org) + "/bots", json={"name": "Second"})
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "QUOTA_EXCEEDED"


# --- the staff-only list stays staff only --------------------------------------------------------


@pytest.mark.parametrize("v2", [False, True])
def test_staff_only_list_stays_closed_to_an_owner(app: FastAPI, db: Session, v2: bool) -> None:
    use(app, identity_v2_enabled=v2, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    owner = org.people["owner"]
    closed = [
        ("GET", base(org, bot_id) + "/rag"),
        ("PATCH", base(org, bot_id) + "/rag"),
        ("POST", base(org, bot_id) + "/rag/backfill"),
        ("GET", base(org, bot_id) + "/rag/costs"),
        ("GET", base(org, bot_id) + "/rag/traces"),
        ("GET", base(org) + "/data/deletion-preview"),
        ("DELETE", base(org) + "/data"),
    ]
    for method, path in closed:
        assert call(owner, method, path, json={}).status_code == 403, (method, path)


# --- knowledge and the playground ----------------------------------------------------------------


def test_legacy_admin_may_upload_but_an_agent_may_not(app: FastAPI, db: Session) -> None:
    use(app, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    files = {"files": ("faq.md", b"# FAQ\nWe open at nine.\n", "text/markdown")}
    admin, agent = org.people["admin"], org.people["agent"]
    uploaded = call(admin, "POST", base(org, bot_id) + "/sources/files", files=files)
    assert uploaded.status_code == 201, uploaded.text
    denied = call(agent, "POST", base(org, bot_id) + "/sources/files", files=files)
    assert denied.status_code == 403
    assert call(admin, "GET", base(org, bot_id) + "/sources").status_code == 200


def test_playground_gate_cap_and_unverified_email(app: FastAPI, db: Session) -> None:
    use(app, client_playground_daily_limit=2, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    admin = org.people["admin"]
    url = base(org, bot_id) + "/playground/messages"
    # No chat model is configured in tests: 503 proves the caller got past the gate.
    first = call(admin, "POST", url, json={"text": "hello"})
    second = call(admin, "POST", url, json={"text": "hello"})
    assert first.status_code == second.status_code == 503, first.text
    third = call(admin, "POST", url, json={"text": "hello"})
    assert third.status_code == 429 and third.json()["error"]["code"] == "RATE_LIMITED"
    assert call(org.people["agent"], "POST", url, json={"text": "x"}).status_code == 403
    # Starting a new conversation is not a turn and is not counted.
    assert call(admin, "POST", base(org, bot_id) + "/playground/conversation/new").status_code in (
        200,
        201,
    )


def test_staff_is_not_capped_in_the_playground(app: FastAPI, db: Session) -> None:
    use(app, client_playground_daily_limit=1, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    staff = make_person(app, "staff", staff=True, db=db)
    url = base(org, bot_id) + "/playground/messages"
    for _ in range(3):
        assert call(staff, "POST", url, json={"text": "hi"}).status_code == 503


def test_unverified_email_blocks_create_playground_and_publish(app: FastAPI, db: Session) -> None:
    use(app, email_verification_enabled=True, email_verification_required=True, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    admin = org.people["admin"]
    for method, path, body in (
        ("POST", base(org) + "/bots", {"name": "X"}),
        ("POST", base(org, bot_id) + "/playground/messages", {"text": "hi"}),
        ("PATCH", base(org, bot_id), {"status": "active"}),
    ):
        response = call(admin, method, path, json=body)
        assert response.status_code == 403, (path, response.text)
        assert response.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"


def test_publish_needs_a_clean_checklist(
    app: FastAPI, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(app, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    admin = org.people["admin"]
    refused = call(admin, "PATCH", base(org, bot_id), json={"status": "active"})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "BOT_NOT_READY"
    assert refused.json()["error"]["details"]["todo"], "the answer names what to fix"
    from app.bots import router as bots_router
    from app.bots.schemas import ReadinessItem

    ok = ReadinessItem(id="x", label="x", status="ok", detail="", section="contact")
    monkeypatch.setattr(bots_router, "readiness_items", lambda *a, **k: [ok])
    allowed = call(admin, "PATCH", base(org, bot_id), json={"status": "active"})
    assert allowed.status_code == 200 and allowed.json()["status"] == "active"
    # Pausing never needs the checklist.
    assert call(admin, "PATCH", base(org, bot_id), json={"status": "paused"}).status_code == 200


def test_staff_publish_is_not_gated(app: FastAPI, db: Session) -> None:
    use(app, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    staff = make_person(app, "staff", staff=True, db=db)
    assert call(staff, "PATCH", base(org, bot_id), json={"status": "active"}).status_code == 200


# --- cross-organization --------------------------------------------------------------------------


@pytest.mark.parametrize("v2", [False, True])
def test_another_organizations_admin_gets_404(app: FastAPI, db: Session, v2: bool) -> None:
    use(app, identity_v2_enabled=v2, **ON)
    mine = org_with_plan(app, db, "Mine")
    theirs = org_with_plan(app, db, "Theirs")
    their_bot = add_bot(db, theirs.tenant_id)
    admin = mine.people["admin"]
    assert call(admin, "GET", base(theirs, their_bot)).status_code == 404
    assert call(admin, "PATCH", base(theirs, their_bot), json={"name": "x"}).status_code == 404
    assert call(admin, "POST", base(theirs) + "/bots", json={"name": "x"}).status_code == 404
    # Their bot id under my organization is also a plain 404.
    assert call(admin, "GET", base(mine, their_bot)).status_code == 404
    assert call(admin, "PATCH", base(mine, their_bot), json={"name": "x"}).status_code == 404
    assert (
        call(admin, "POST", base(mine, their_bot) + "/playground/messages", json={"text": "x"})
    ).status_code in (403, 404)


# --- identity v2 -----------------------------------------------------------------------------------


def test_v2_roles_for_every_client_ability(v2_app: FastAPI, db: Session) -> None:
    use(v2_app, identity_v2_enabled=True, **ON)
    org = org_with_plan(v2_app, db)
    bot_id = add_bot(db, org.tenant_id)
    expected = {  # role -> (bot edit, playground, upload, tone)
        "owner": (True, True, True, True),
        "admin": (True, True, True, True),
        "manager": (False, True, True, False),
        "agent": (False, False, False, False),
        "viewer": (False, False, False, False),
    }
    for role in ROLES:
        person = org.people[role]
        edit, play, upload, tone = expected[role]
        patch = call(person, "PATCH", base(org, bot_id), json={"name": f"By {role}"})
        assert (patch.status_code == 200) is edit, (role, "edit", patch.status_code)
        turn = call(person, "POST", base(org, bot_id) + "/playground/messages", json={"text": "x"})
        assert (turn.status_code == 503) is play, (role, "playground", turn.status_code)
        mine = {
            "files": ("faq.md", f"# FAQ\nOpen at nine, said {role}.\n".encode(), "text/markdown")
        }
        sent = call(person, "POST", base(org, bot_id) + "/sources/files", files=mine)
        assert (sent.status_code == 201) is upload, (role, "upload", sent.status_code)
        read = call(person, "GET", base(org, bot_id) + "/tone-and-rules")
        assert (read.status_code == 200) is tone, (role, "tone", read.status_code)
        ready = call(person, "GET", base(org, bot_id) + "/readiness")
        assert (ready.status_code == 200) is play, (role, "readiness", ready.status_code)


def test_v2_owner_sees_only_allow_listed_bot_keys(v2_app: FastAPI, db: Session) -> None:
    use(v2_app, identity_v2_enabled=True, **ON)
    org = org_with_plan(v2_app, db)
    bot_id = add_bot(db, org.tenant_id)
    for role in ("owner", "admin", "manager", "viewer"):
        keys = set(call(org.people[role], "GET", base(org, bot_id)).json())
        assert keys <= BOT_KEYS, (role, keys - BOT_KEYS)
    seen = call(org.people["viewer"], "GET", base(org, bot_id)).json()
    assert seen["config"] == {} and seen["tone_and_rules"] is None


def test_v2_agency_people_never_get_client_bot_rights(v2_app: FastAPI, db: Session) -> None:
    from tests.test_agency_grants import _setup

    use(v2_app, identity_v2_enabled=True, **ON)
    scenario = _setup(v2_app, db)
    scenario.grant(cap="admin")
    bot_id = add_bot(db, scenario.tenant_id)
    path = f"/api/v1/tenants/{scenario.tenant_id}/bots/{bot_id}"
    patch = call(scenario.agent, "PATCH", path, json={"name": "x"})
    assert patch.status_code == 403
    tone = call(scenario.agent, "GET", path + "/tone-and-rules")
    assert tone.status_code == 403


# --- config and the setup wizard -----------------------------------------------------------------


def test_config_names_the_flag_and_the_wizard_unlocks_documents_and_test(
    app: FastAPI, db: Session
) -> None:
    use(app, onboarding_wizard_enabled=True, **ON)
    org = org_with_plan(app, db)
    admin = org.people["admin"]
    assert admin.client.get("/api/v1/auth/config").json()["client_owned_bots"] is True
    view = admin.client.get(f"/api/v1/onboarding/{org.tenant_id}").json()
    locks = {s["key"]: s["lock"] for s in view["steps"]}
    assert locks["documents"] is None and locks["test"] is None
    assert locks["channels"] is not None  # channels wait for W3
    use(app, onboarding_wizard_enabled=True)
    view = admin.client.get(f"/api/v1/onboarding/{org.tenant_id}").json()
    assert {s["key"]: s["lock"] for s in view["steps"]}["documents"] == "not_available_yet"


def test_owner_view_drops_config_keys_that_are_not_documented(app: FastAPI, db: Session) -> None:
    use(app, **ON)
    org = org_with_plan(app, db)
    bot_id = add_bot(db, org.tenant_id)
    db.execute(
        text("UPDATE bots SET config = CAST(:c AS jsonb) WHERE id = CAST(:b AS uuid)"),
        {
            "c": '{"support_email": "a@b.co", "internal_note": "x", "api_key": "y"}',
            "b": str(bot_id),
        },
    )
    db.commit()
    shown = call(org.people["admin"], "GET", base(org, bot_id)).json()
    assert shown["config"] == {"support_email": "a@b.co"}
    full = call(make_person(app, "staff", staff=True, db=db), "GET", base(org, bot_id)).json()
    assert "internal_note" in full["config"]


# --- capabilities report ---------------------------------------------------------------------------


def caps(person: Person, org: Org) -> dict[str, bool]:
    response = person.client.get(f"/api/v1/capabilities/{org.tenant_id}")
    assert response.status_code == 200, response.text
    return dict(response.json())


@pytest.mark.parametrize("v2", [False, True])
def test_capabilities_follow_the_flag_and_the_role(app: FastAPI, db: Session, v2: bool) -> None:
    use(app, identity_v2_enabled=v2)
    org = org_with_plan(app, db)
    assert not any(caps(org.people["owner"], org).values()), "flag off: nothing for a client"
    staff = make_person(app, "staff", staff=True, db=db)
    assert all(v for k, v in caps(staff, org).items() if k != "client_owned")
    use(app, identity_v2_enabled=v2, **ON)
    assert caps(org.people["admin"], org)["manage_bots"] is True
    assert caps(org.people["admin"], org)["use_playground"] is True
    assert caps(org.people["viewer"], org)["manage_bots"] is False
    assert caps(org.people["viewer"], org)["use_playground"] is False
    if v2:
        manager = caps(org.people["manager"], org)
        assert manager["use_playground"] is True and manager["manage_bots"] is False
        assert caps(org.people["agent"], org)["edit_knowledge"] is False


def test_capabilities_hide_other_organizations(app: FastAPI, db: Session) -> None:
    use(app, **ON)
    mine, theirs = org_with_plan(app, db, "Mine"), org_with_plan(app, db, "Theirs")
    response = mine.people["admin"].client.get(f"/api/v1/capabilities/{theirs.tenant_id}")
    assert response.status_code == 404
