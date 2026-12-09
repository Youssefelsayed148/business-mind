"""D4a automations API: CRUD, activate rules, simulate, keywords, clone, log, conflicts, roles,
tenant isolation and the META_NATIVE_ENABLED gate.

Ported/adapted from Many `test_campaign_routes.py` (create/edit/activate validation, simulate,
keywords) and the org automations routes (on/off, run log, conflicts, clone), with Business
Mind roles: viewers read and simulate, only admins (Managers+ with identity v2) change.
"""

from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.meta.automations.models import AutomationLog, CommentCampaign
from tests.test_meta_facebook_messaging import native_page
from tests.test_meta_whatsapp_messaging import meta_settings

BASE = "/api/v1/tenants/{tid}/meta/automations"


def setup(app: Any, db: Session, prefix: str, **settings: Any) -> tuple[Any, str, Any]:
    users, _connection, account = native_page(
        app, db, prefix=prefix, settings=meta_settings(**settings)
    )
    return users, BASE.format(tid=users.tenant_id), account


def create(users: Any, base: str, account: Any, **body: Any) -> dict[str, Any]:
    payload = {
        "account_id": str(account.id),
        "name": "Price DM",
        "message_template": "Hi {{username}}, prices: {{link}}",
        "link_url": "https://example.test/p",
        "keywords": ["Price", "price", "  COST "],
        **body,
    }
    response = users.call("admin", "POST", base, json=payload)
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_flag_off_every_route_is_404_before_authentication(app: Any, db: Session) -> None:
    users, base, _account = setup(app, db, "d4a-flagoff", meta_native_enabled=False)
    item = f"{base}/{uuid4()}"
    routes = [
        ("GET", base),
        ("POST", base),
        ("GET", f"{base}/conflicts"),
        ("GET", item),
        ("PATCH", item),
        ("DELETE", item),
        ("POST", f"{item}/activate"),
        ("POST", f"{item}/pause"),
        ("GET", f"{item}/log"),
        ("POST", f"{item}/clone"),
        ("POST", f"{item}/simulate"),
        ("POST", f"{item}/keywords"),
        ("DELETE", f"{item}/keywords/{uuid4()}"),
    ]
    for method, url in routes:
        for role in ("admin", "viewer", "staff"):
            response = users.call(role, method, url, json={})
            assert response.status_code == 404, (role, method, url, response.text)
            assert response.json() == {"detail": "Not Found"}
    assert TestClient(app).get(base).status_code == 404


def test_create_list_detail_edit(app: Any, db: Session) -> None:
    users, base, account = setup(app, db, "d4a-crud")
    created = create(users, base, account)
    assert created["status"] == "draft" and created["enabled"] is False
    assert created["platform"] == "facebook"
    assert created["account_name"] == "Acme Page"
    assert sorted(k["keyword"] for k in created["keywords"]) == ["cost", "price"]
    assert created["stats"] == {"triggers": 0, "sent": 0, "failed": 0}
    assert created["comments"] == {}

    listed = users.call("viewer", "GET", base).json()["items"]
    assert [item["id"] for item in listed] == [created["id"]]
    assert users.call("viewer", "GET", f"{base}?platform=instagram").json()["items"] == []
    detail = users.call("viewer", "GET", f"{base}/{created['id']}")
    assert detail.status_code == 200 and detail.json()["name"] == "Price DM"

    url = f"{base}/{created['id']}"
    edited = users.call(
        "admin",
        "PATCH",
        url,
        json={"name": "Prices", "target_scope": "specific_post", "target_post_id": "p_1"},
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["name"], edited.json()["target_post_id"]) == ("Prices", "p_1")
    cleared = users.call("admin", "PATCH", url, json={"target_scope": "any_post"}).json()
    assert cleared["target_post_id"] is None
    bad = users.call("admin", "PATCH", url, json={"target_scope": "specific_post"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "POST_REQUIRED"
    bad = users.call("admin", "PATCH", url, json={"message_template": "Hi {{secret}}"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_TEMPLATE"
    bad = users.call("admin", "PATCH", url, json={"delivery_mode": "follow_prompt"})
    assert bad.json()["error"]["code"] == "DELIVERY_MODE_UNSUPPORTED"
    assert users.call("admin", "PATCH", url, json={"status": "active"}).json()["status"] == "draft"


def test_activate_rules_and_pause(app: Any, db: Session) -> None:
    users, base, account = setup(app, db, "d4a-activate")
    empty = create(users, base, account, keywords=[])
    response = users.call("admin", "POST", f"{base}/{empty['id']}/activate")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "KEYWORDS_REQUIRED"

    no_dm = create(users, base, account, message_template="")
    response = users.call("admin", "POST", f"{base}/{no_dm['id']}/activate")
    assert response.json()["error"]["code"] == "INVALID_TEMPLATE"

    ready = create(users, base, account)
    url = f"{base}/{ready['id']}"
    account.status = "needs_reauth"
    db.commit()
    response = users.call("admin", "POST", f"{url}/activate")
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_CONNECTED"
    account.status = "connected"
    db.commit()
    active = users.call("admin", "POST", f"{url}/activate")
    assert active.status_code == 200, active.text
    assert active.json()["status"] == "active" and active.json()["enabled"] is True
    paused = users.call("admin", "POST", f"{url}/pause").json()
    assert paused["status"] == "paused"
    log = users.call("viewer", "GET", f"{url}/log").json()["items"]
    assert [entry["action"] for entry in log] == ["campaign_paused", "campaign_activated"]
    assert len(users.call("viewer", "GET", f"{url}/log?limit=1").json()["items"]) == 1
    assert users.call("viewer", "GET", f"{url}/log?limit=0").status_code == 422


def test_simulate_is_a_dry_match(app: Any, db: Session) -> None:
    users, base, account = setup(app, db, "d4a-sim")
    created = create(users, base, account, target_scope="specific_post", target_post_id="p_1")
    url = f"{base}/{created['id']}/simulate"
    hit = users.call("viewer", "POST", url, json={"comment_text": "What's the PRICE?"}).json()
    assert hit == {
        "matched": True,
        "matched_keyword": "price",
        "rendered_message": "Hi there, prices: https://example.test/p",
        "blocked_by": ["not_active"],
    }
    named = users.call(
        "viewer", "POST", url, json={"comment_text": "cost", "username": "Mona", "post_id": "p_2"}
    ).json()
    assert named["rendered_message"] == "Hi Mona, prices: https://example.test/p"
    assert named["blocked_by"] == ["not_active", "other_post"]
    miss = users.call("viewer", "POST", url, json={"comment_text": "nice"}).json()
    assert (miss["matched"], miss["rendered_message"]) == (False, None)
    assert "no_keyword_match" in miss["blocked_by"]
    assert users.call("viewer", "POST", url, json={"comment_text": ""}).status_code == 422
    # Nothing was stored or logged by a simulation.
    assert db.scalars(select(AutomationLog)).all() == []


def test_keywords_clone_delete(app: Any, db: Session) -> None:
    users, base, account = setup(app, db, "d4a-kw")
    created = create(users, base, account)
    url = f"{base}/{created['id']}"
    added = users.call("admin", "POST", f"{url}/keywords", json={"keyword": "  Menu!! "})
    assert added.status_code == 201
    assert "menu" in [k["keyword"] for k in added.json()["keywords"]]
    dup = users.call("admin", "POST", f"{url}/keywords", json={"keyword": "MENU"})
    assert dup.status_code == 409
    empty = users.call("admin", "POST", f"{url}/keywords", json={"keyword": "\U0001f600"})
    assert empty.status_code == 422
    menu = next(k for k in added.json()["keywords"] if k["keyword"] == "menu")
    removed = users.call("admin", "DELETE", f"{url}/keywords/{menu['id']}")
    assert removed.status_code == 200
    assert "menu" not in [k["keyword"] for k in removed.json()["keywords"]]
    assert users.call("admin", "DELETE", f"{url}/keywords/{menu['id']}").status_code == 404

    users.call("admin", "POST", f"{url}/activate")
    clone = users.call("admin", "POST", f"{url}/clone")
    assert clone.status_code == 201
    copy = clone.json()
    assert copy["id"] != created["id"]
    assert (copy["name"], copy["status"]) == ("Price DM (copy)", "draft")
    assert sorted(k["keyword"] for k in copy["keywords"]) == ["cost", "price"]

    assert users.call("admin", "DELETE", url).status_code == 204
    assert users.call("admin", "GET", url).status_code == 404
    assert db.get(CommentCampaign, created["id"]) is None


def test_conflicts(app: Any, db: Session) -> None:
    users, base, account = setup(app, db, "d4a-conf")
    first = create(users, base, account, name="A", keywords=["price"])
    second = create(users, base, account, name="B", keywords=["price list", "menu"])
    create(users, base, account, name="C", keywords=["menu"])  # two drafts never conflict
    assert users.call("viewer", "GET", f"{base}/conflicts").json()["items"] == []
    users.call("admin", "POST", f"{base}/{first['id']}/activate")
    [conflict] = users.call("viewer", "GET", f"{base}/conflicts").json()["items"]
    assert conflict["keywords"] == ["price"]
    assert conflict["live"] is False
    assert [a["id"] for a in conflict["automations"]] == [first["id"], second["id"]]
    users.call("admin", "POST", f"{base}/{second['id']}/activate")
    items = users.call("viewer", "GET", f"{base}/conflicts").json()["items"]
    assert any(item["live"] for item in items)


def test_roles(app: Any, db: Session) -> None:
    users, base, account = setup(app, db, "d4a-roles")
    created = create(users, base, account)
    url = f"{base}/{created['id']}"
    for role in ("viewer", "editor"):
        assert users.call(role, "GET", base).status_code == 200
        assert users.call(role, "GET", url).status_code == 200
        assert users.call(role, "GET", f"{base}/conflicts").status_code == 200
        assert users.call(role, "GET", f"{url}/log").status_code == 200
        sim = users.call(role, "POST", f"{url}/simulate", json={"comment_text": "price"})
        assert sim.status_code == 200
        body = {"account_id": str(account.id), "name": "x"}
        assert users.call(role, "POST", base, json=body).status_code == 403
        assert users.call(role, "PATCH", url, json={"name": "x"}).status_code == 403
        assert users.call(role, "POST", f"{url}/activate").status_code == 403
        assert users.call(role, "POST", f"{url}/pause").status_code == 403
        assert users.call(role, "POST", f"{url}/clone").status_code == 403
        kw = users.call(role, "POST", f"{url}/keywords", json={"keyword": "x"})
        assert kw.status_code == 403
        assert users.call(role, "DELETE", f"{url}/keywords/{uuid4()}").status_code == 403
        assert users.call(role, "DELETE", url).status_code == 403


def test_tenant_isolation_on_every_route(app: Any, db: Session) -> None:
    settings = meta_settings()
    owner, _c, account_a = native_page(app, db, prefix="d4a-ta", settings=settings)
    other, _c2, account_b = native_page(
        app, db, prefix="d4a-tb", page_id="112233445566", settings=settings
    )
    base_a = BASE.format(tid=owner.tenant_id)
    base_b = BASE.format(tid=other.tenant_id)
    created = create(owner, base_a, account_a)
    keyword_id = created["keywords"][0]["id"]

    # Tenant B cannot create an automation on tenant A's Page.
    response = other.call(
        "admin", "POST", base_b, json={"account_id": str(account_a.id), "name": "x"}
    )
    assert response.status_code == 404
    assert other.call("admin", "GET", base_b).json()["items"] == []
    assert other.call("admin", "GET", f"{base_b}/conflicts").json()["items"] == []

    item = f"{base_b}/{created['id']}"
    routes = [
        ("GET", item, None),
        ("PATCH", item, {"name": "stolen"}),
        ("POST", f"{item}/activate", None),
        ("POST", f"{item}/pause", None),
        ("GET", f"{item}/log", None),
        ("POST", f"{item}/clone", None),
        ("POST", f"{item}/simulate", {"comment_text": "price"}),
        ("POST", f"{item}/keywords", {"keyword": "steal"}),
        ("DELETE", f"{item}/keywords/{keyword_id}", None),
        ("DELETE", item, None),
    ]
    for method, url, body in routes:
        response = other.call("admin", method, url, json=body)
        assert response.status_code == 404, (method, url, response.text)
    # Tenant A's URL with tenant B's member: not a member of A.
    response = other.call("admin", "GET", f"{base_a}/{created['id']}")
    assert response.status_code in {403, 404}
    still = owner.call("admin", "GET", f"{base_a}/{created['id']}").json()
    assert still["name"] == "Price DM" and len(still["keywords"]) == 2
    assert account_b.tenant_id == other.tenant_id
