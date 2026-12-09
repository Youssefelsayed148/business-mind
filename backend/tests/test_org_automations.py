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
