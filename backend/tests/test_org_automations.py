"""W4: unified Automations list, Instagram on/off, create/edit and run log, per workspace."""

from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.automation_log import AutomationLog
from app.models.campaign import Campaign
from app.models.facebook_campaign import FacebookCampaign
from app.models.whatsapp_campaign import WhatsappCampaign
from app.models.whatsapp_template import WhatsappTemplate
from tests.conftest import skip_if_no_db
from app.models.user import User
from tests.test_org_channels import _h, _login, flag_on, world  # noqa: F401


@pytest.fixture
def campaigns(db_session: Session, world):  # noqa: F811
    ws_a, ws_b, acc = world
    made = {}
    owner = db_session.query(User).filter(User.email == "owner-a-w3@test.com").one()
    for key, ws in (("a", ws_a), ("b", ws_b)):
        ig, fb, wa = acc[key]
        ic = Campaign(id=uuid4(), workspace_id=ws.id, instagram_account_id=ig.id,
                      name=f"ig-{key}", message_template="hi", status="draft",
                      total_triggers=3, successful_sends=2, failed_sends=1)
        fc = FacebookCampaign(id=uuid4(), workspace_id=ws.id, facebook_page_id=fb.id,
                              name=f"fb-{key}", message_template="hi", status="active")
        tpl = WhatsappTemplate(workspace_id=ws.id, whatsapp_account_id=wa.id, name="t",
                               language="en_US", category="marketing", status="approved")
        db_session.add_all([ic, fc, tpl])
        db_session.flush()
        wc = WhatsappCampaign(workspace_id=ws.id, whatsapp_account_id=wa.id,
                              template_id=tpl.id, name=f"wa-{key}", status="running", created_by=owner.id)
        db_session.add(wc)
        db_session.add(AutomationLog(campaign_id=ic.id, instagram_account_id=ig.id, action="sent"))
        made[key] = (ic, fc, wc)
    db_session.commit()
    return made


@skip_if_no_db
def test_flag_off_404(client, db_session, world):  # noqa: F811
    ws_a, _, _ = world
    assert settings.INSTAGRAM_WORKSPACE_SCOPING is False
    r = client.get("/org-channels/automations", headers=_h(_login(client, "owner-a-w3@test.com"), ws_a))
    assert r.status_code == 404


@skip_if_no_db
def test_list_is_scoped_filtered_and_counted(client, db_session, campaigns, world, flag_on):  # noqa: F811
    ws_a, _, _ = world
    h = _h(_login(client, "owner-a-w3@test.com"), ws_a)
    items = client.get("/org-channels/automations", headers=h).json()
    assert {i["name"] for i in items} == {"ig-a", "fb-a", "wa-a"}
    ig = next(i for i in items if i["platform"] == "instagram")
    assert (ig["triggers"], ig["sent"], ig["failed"], ig["enabled"]) == (3, 2, 1, False)
    assert next(i for i in items if i["platform"] == "facebook")["enabled"] is True
    only = client.get("/org-channels/automations?channel=facebook", headers=h).json()
    assert [i["name"] for i in only] == ["fb-a"]


@skip_if_no_db
def test_cross_workspace_is_404(client, db_session, campaigns, world, flag_on):  # noqa: F811
    _, ws_b, _ = world
    h = _h(_login(client, "owner-b-w3@test.com"), ws_b)
    ic, fc, wc = campaigns["a"]
    for path in (f"instagram/{ic.id}/activate", f"instagram/{ic.id}/pause"):
        assert client.post(f"/org-channels/automations/{path}", headers=h).status_code == 404
    assert client.patch(f"/org-channels/automations/instagram/{ic.id}",
                        json={"name": "x"}, headers=h).status_code == 404
    for plat, obj in (("instagram", ic), ("facebook", fc), ("whatsapp", wc)):
        assert client.get(f"/org-channels/automations/{plat}/{obj.id}/log", headers=h).status_code == 404
    db_session.expire_all()
    assert db_session.get(Campaign, ic.id).status == "draft"


@skip_if_no_db
def test_instagram_pause_log_and_create(client, db_session, campaigns, world, flag_on):  # noqa: F811
    ws_a, ws_b, acc = world
    h = _h(_login(client, "owner-a-w3@test.com"), ws_a)
    ic = campaigns["a"][0]
    r = client.post(f"/org-channels/automations/instagram/{ic.id}/pause", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "paused"
    log = client.get(f"/org-channels/automations/instagram/{ic.id}/log", headers=h).json()
    assert {e["action"] for e in log} >= {"sent"}
    body = {"instagram_account_id": str(acc["a"][0].id), "name": "new", "message_template": "hello",
            "keywords": ["price"]}
    assert client.post("/org-channels/automations/instagram", json=body, headers=h).status_code == 201
    # an account of another workspace cannot be used
    body["instagram_account_id"] = str(acc["b"][0].id)
    assert client.post("/org-channels/automations/instagram", json=body, headers=h).status_code == 404


# ---- W5 safeguards -------------------------------------------------------------------------

from app.models.campaign_keyword import CampaignKeyword  # noqa: E402
from app.models.facebook_campaign_keyword import FacebookCampaignKeyword  # noqa: E402


def _kw(db, camp, words, fb=False):
    for w in words:
        db.add((FacebookCampaignKeyword if fb else CampaignKeyword)(
            campaign_id=camp.id, normalized_keyword=w))
    db.commit()


@skip_if_no_db
def test_conflicts_overlap_scoped_and_live_flag(client, db_session, campaigns, world, flag_on):  # noqa: F811
    ws_a, _, acc = world
    h = _h(_login(client, "owner-a-w3@test.com"), ws_a)
    ic = campaigns["a"][0]  # draft
    other = Campaign(id=uuid4(), workspace_id=ws_a.id, instagram_account_id=acc["a"][0].id,
                     name="ig-a2", message_template="x", status="active")
    far = Campaign(id=uuid4(), workspace_id=ws_a.id, instagram_account_id=acc["a"][0].id,
                   name="ig-far", message_template="x", status="active")
    db_session.add_all([other, far])
    db_session.commit()
    _kw(db_session, ic, ["price"])
    _kw(db_session, other, ["price list"])
    _kw(db_session, far, ["hello"])
    items = client.get("/org-channels/automations/conflicts", headers=h).json()
    assert len(items) == 1
    c = items[0]
    assert c["platform"] == "instagram" and c["live"] is False  # one side is a draft
    assert {a["name"] for a in c["automations"]} == {"ig-a", "ig-a2"}
    assert c["keywords"] == ["price"]
    # both on -> live
    ic.status = "active"
    db_session.commit()
    assert client.get("/org-channels/automations/conflicts", headers=h).json()[0]["live"] is True
    # different specific posts never overlap
    ic.target_scope, ic.target_media_id = "specific_media", "m1"
    other.target_scope, other.target_media_id = "specific_media", "m2"
    db_session.commit()
    assert client.get("/org-channels/automations/conflicts", headers=h).json() == []


@skip_if_no_db
def test_conflicts_never_show_other_workspace(client, db_session, campaigns, world, flag_on):  # noqa: F811
    ws_a, ws_b, acc = world
    for key, ws in (("a", ws_a), ("b", ws_b)):
        for n in ("one", "two"):
            c = Campaign(id=uuid4(), workspace_id=ws.id, instagram_account_id=acc[key][0].id,
                         name=f"{key}-{n}", message_template="x", status="active")
            db_session.add(c)
            db_session.commit()
            _kw(db_session, c, ["sale"])
    hb = _h(_login(client, "owner-b-w3@test.com"), ws_b)
    names = {a["name"] for i in client.get("/org-channels/automations/conflicts", headers=hb).json()
             for a in i["automations"]}
    assert names == {"b-one", "b-two"}


@skip_if_no_db
def test_clone_is_a_zeroed_draft_with_keywords(client, db_session, campaigns, world, flag_on):  # noqa: F811
    ws_a, _, _ = world
    h = _h(_login(client, "owner-a-w3@test.com"), ws_a)
    ic, fc, wc = campaigns["a"]
    ic.status = "active"
    db_session.commit()
    _kw(db_session, ic, ["promo", "deal"])
    _kw(db_session, fc, ["promo"], fb=True)
    for plat, src, kwm in (("instagram", ic, CampaignKeyword), ("facebook", fc, FacebookCampaignKeyword)):
        r = client.post(f"/org-channels/automations/{plat}/{src.id}/clone", headers=h)
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["status"] == "draft" and body["name"].endswith("(copy)")
        model = type(src)
        copy = db_session.get(model, body["id"])
        assert copy.workspace_id == src.workspace_id and copy.id != src.id
        assert (copy.total_triggers, copy.successful_sends, copy.failed_sends) == (0, 0, 0)
        assert {k.normalized_keyword for k in copy.keywords} == {k.normalized_keyword for k in src.keywords}
    # WhatsApp is not cloneable here
    assert client.post(f"/org-channels/automations/whatsapp/{wc.id}/clone", headers=h).status_code == 422


@skip_if_no_db
def test_clone_cross_workspace_404_and_viewer_blocked(client, db_session, campaigns, world, flag_on):  # noqa: F811
    ws_a, ws_b, _ = world
    ic = campaigns["a"][0]
    hb = _h(_login(client, "owner-b-w3@test.com"), ws_b)
    assert client.post(f"/org-channels/automations/instagram/{ic.id}/clone", headers=hb).status_code == 404
    n = db_session.query(Campaign).count()
    from tests.test_org_channels import _user
    from app.models.user_workspace_membership import UserWorkspaceMembership
    v = _user(db_session, "viewer-a-w5@test.com")
    db_session.commit()
    db_session.add(UserWorkspaceMembership(user_id=v.id, workspace_id=ws_a.id, role="viewer"))
    db_session.commit()
    hv = _h(_login(client, "viewer-a-w5@test.com"), ws_a)
    assert client.post(f"/org-channels/automations/instagram/{ic.id}/clone", headers=hv).status_code == 403
    assert client.get("/org-channels/automations/conflicts", headers=hv).status_code == 200
    assert db_session.query(Campaign).count() == n
