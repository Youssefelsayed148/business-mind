# ruff: noqa: F811  (uni_app is a fixture imported from tests/linking_helpers.py)
"""Phase 5C: one erasure request for one person. Synthetic data.

D8: Many is switched off, so the second leg (asking Many to erase) is gone; a case completes
once the Business Mind side is erased. Covers: the SaaS side ends empty, idempotent repeats,
historic stuck cases complete on retry or lose their raw id after the retention period, roles,
flag off, tenant isolation, and that no identifier is left behind.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.chat.conversations import append_message
from app.core.config import get_settings
from app.db.models import AuditEvent, Contact, Conversation, ErasureCase, Message
from tests.identity_helpers import build_org
from tests.linking_helpers import (  # noqa: F401  (uni_app is a fixture)
    _connection,
    _identity,
    _lead,
    _links,
    _sync,
    _world,
    uni_app,
    unification_settings,
)
from tests.test_phase3_review_fixes import _limit_to_a_new_location


def _chat(db: Session, users: Any, connection: Any, contact: Contact) -> Conversation:
    conversation = Conversation(
        tenant_id=users.tenant_id,
        bot_id=connection.bot_id,
        source="channel",
        channel="whatsapp",
        connection_id=connection.id,
        contact_id=contact.id,
        external_conversation_id=f"conv-{uuid4().hex[:8]}",
        mode="human",
        status="open",
    )
    db.add(conversation)
    db.commit()
    append_message(db, conversation, sender_type="ai", text="SECRET-REPLY-TEXT", can_answer=True)
    db.commit()
    return conversation


def _filled(uni_app: FastAPI, db: Session, label: str) -> tuple[Any, ...]:
    users, w1, w2, f1 = _world(uni_app, db, label)
    connection = _connection(db, users, "whatsapp", w1)
    contact = _identity(db, users, connection, "whatsapp", "SECRET-EXT-U1")
    _chat(db, users, connection, contact)
    db.commit()
    leads = [
        _lead("whatsapp", w1, "SECRET-EXT-U1"),  # linked, has chat data
        _lead("whatsapp", w2, "SECRET-EXT-U2"),  # many_only, no SaaS data
    ]
    assert _sync(users, [w1, w2], [f1], leads).status_code == 200
    return users, w1, w2, contact


def _link(db: Session, users: Any, state: str, channel: str) -> Any:
    return next(
        r for r in _links(db, users.tenant_id) if r.state == state and r.many_channel_id == channel
    )


def _erase(users: Any, link_id: Any, request_id: UUID | None = None, role: str = "admin") -> Any:
    return users.call(
        role,
        "POST",
        f"/api/v1/tenants/{users.tenant_id}/customer-links/{link_id}/erase",
        json={"request_id": str(request_id or uuid4())},
    )


def _stuck(db: Session, users: Any, link: Any, external_id: str) -> str:
    """Erase, then put the case back as a historic Many-era stuck case (reason many_unavailable,
    raw id kept for the second leg)."""
    body = _erase(users, link.id).json()
    db.expire_all()  # the erase ran in the app's own session
    case = db.get(ErasureCase, UUID(body["id"]))
    assert case is not None
    case.state, case.reason = "needs_action", "many_unavailable"
    row = db.get(type(link), link.id)
    assert row is not None
    row.external_id = external_id
    db.commit()
    return str(body["id"])


def _nothing_left(db: Session, tenant_id: UUID, *needles: str) -> None:
    tables = (
        "customer_links",
        "erasure_cases",
        "contacts",
        "contact_identities",
        "conversations",
        "messages",
        "audit_events",
    )
    for table in tables:
        for row in db.execute(text(f"SELECT * FROM {table}")).all():  # noqa: S608
            blob = " ".join(str(v) for v in row)
            for needle in needles:
                assert needle not in blob, (table, needle)


# --- the whole flow ---------------------------------------------------------------------------


def test_erasing_a_linked_person_empties_the_saas_side(uni_app: FastAPI, db: Session) -> None:
    users, w1, _w2, contact = _filled(uni_app, db, "ce-both")
    contact_id = contact.id
    link = _link(db, users, "linked", w1)
    response = _erase(users, link.id, uuid4())
    assert response.status_code == 202, response.text
    assert response.json()["state"] == "complete"
    # SaaS side: contact, identities, conversation and messages are gone.
    db.expire_all()
    assert db.scalar(select(func.count(Contact.id)).where(Contact.id == contact_id)) == 0
    assert db.scalar(select(func.count(Conversation.id))) == 0
    assert db.scalar(select(func.count(Message.id))) == 0
    # The link is erased and scrubbed; the case is complete with no Many event.
    db.expire_all()
    row = db.get(type(link), link.id)
    assert row is not None
    assert (row.state, row.external_id, row.display_name, row.many_lead_id, row.contact_id) == (
        "erased",
        None,
        None,
        None,
        None,
    )
    case = db.scalar(select(ErasureCase))
    assert case is not None and case.state == "complete" and case.many_event_id is None
    # No identifier or message text is left anywhere we wrote, audit included.
    _nothing_left(db, users.tenant_id, "SECRET-EXT-U1", "SECRET-REPLY-TEXT")
    actions = {a.action for a in db.scalars(select(AuditEvent))}
    assert {
        "customer_erasure.requested",
        "customer_erasure.saas_erased",
        "customer_erasure.complete",
    } <= actions


def test_a_person_known_only_to_the_old_service_completes(uni_app: FastAPI, db: Session) -> None:
    users, _w1, w2, _contact = _filled(uni_app, db, "ce-many-only")
    link = _link(db, users, "many_only", w2)
    response = _erase(users, link.id)
    assert response.json()["state"] == "complete"
    db.expire_all()
    other = db.get(type(link), link.id)
    assert other is not None and other.external_id is None and other.state == "erased"
    # The other person is untouched.
    assert db.scalar(select(func.count(Contact.id))) == 1


def test_the_same_request_id_changes_nothing_a_second_time(uni_app: FastAPI, db: Session) -> None:
    users, w1, _w2, _c = _filled(uni_app, db, "ce-idem")
    link = _link(db, users, "linked", w1)
    request_id = uuid4()
    first = _erase(users, link.id, request_id).json()
    second = _erase(users, link.id, request_id).json()
    assert first["id"] == second["id"] and second["state"] == "complete"
    assert db.scalar(select(func.count(ErasureCase.id))) == 1
    again = _erase(users, link.id)  # a new request for an erased person
    assert again.status_code == 409 and again.json()["error"]["code"] == "ALREADY_ERASED"


# --- historic stuck cases ---------------------------------------------------------------------


def test_a_historic_stuck_case_completes_on_retry(uni_app: FastAPI, db: Session) -> None:
    users, w1, _w2, _c = _filled(uni_app, db, "ce-retry")
    link = _link(db, users, "linked", w1)
    case_id = _stuck(db, users, link, "SECRET-EXT-U1")
    retried = users.call(
        "admin", "POST", f"/api/v1/tenants/{users.tenant_id}/erasure-cases/{case_id}/retry"
    )
    assert retried.status_code == 202 and retried.json()["state"] == "complete"
    db.expire_all()
    done = db.get(type(link), link.id)
    assert done is not None and done.external_id is None
    listed = users.call("admin", "GET", f"/api/v1/tenants/{users.tenant_id}/erasure-cases").json()
    assert [c["state"] for c in listed["items"]] == ["complete"]


def test_a_stuck_case_loses_its_raw_identity_after_the_retention_period(
    uni_app: FastAPI, db: Session
) -> None:
    from app.linking.erasure import expire_stuck_cases

    users, w1, _w2, _c = _filled(uni_app, db, "ce-expire")
    link = _link(db, users, "linked", w1)
    case_id = _stuck(db, users, link, "SECRET-EXT-U1")
    settings = get_settings()
    # Inside the period nothing changes.
    assert expire_stuck_cases(db, settings) == 0
    db.expire_all()
    held = db.get(type(link), link.id)
    assert held is not None and held.external_id == "SECRET-EXT-U1"
    # Past the period the raw id is removed; the case stays with a plain reason.
    later = datetime.now(UTC) + timedelta(days=settings.erasure_stuck_case_days + 1)
    assert expire_stuck_cases(db, settings, now=later) == 1
    db.expire_all()
    gone = db.get(type(link), link.id)
    assert gone is not None and gone.external_id is None
    case = db.get(ErasureCase, UUID(case_id))
    assert case is not None and case.state == "needs_action" and case.reason == "identity_expired"
    assert expire_stuck_cases(db, settings, now=later) == 0  # a second run changes nothing
    assert (
        db.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.action == "customer_erasure.identity_expired"
            )
        )
        == 1
    )
    _nothing_left(db, users.tenant_id, "SECRET-EXT-U1")


def test_a_completed_case_is_never_touched_by_the_expiry(uni_app: FastAPI, db: Session) -> None:
    from app.linking.erasure import expire_stuck_cases

    users, w1, _w2, _c = _filled(uni_app, db, "ce-expire-done")
    link = _link(db, users, "linked", w1)
    assert _erase(users, link.id).json()["state"] == "complete"
    later = datetime.now(UTC) + timedelta(days=400)
    assert expire_stuck_cases(db, get_settings(), now=later) == 0


# --- who may, flag, isolation -----------------------------------------------------------------


def test_only_owner_or_admin_may_erase_and_the_flag_gates_it(uni_app: FastAPI, db: Session) -> None:
    users, w1, _w2, _c = _filled(uni_app, db, "ce-roles")
    link = _link(db, users, "linked", w1)
    for role in ("editor", "viewer"):
        assert _erase(users, link.id, role=role).status_code == 403, role
    uni_app.dependency_overrides[get_settings] = lambda: unification_settings()  # flag off
    assert _erase(users, link.id).status_code == 404


def test_a_location_limited_admin_may_not_erase(uni_app: FastAPI, db: Session) -> None:
    org = build_org(uni_app, db, "CeLoc")
    admin = org.people["admin"]
    _limit_to_a_new_location(db, org.tenant_id, admin.user_id)
    response = admin.client.get(f"/api/v1/tenants/{org.tenant_id}/erasure-cases")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "LOCATION_SCOPE_UNSUPPORTED"


def test_one_organization_cannot_erase_or_see_anothers_people(
    uni_app: FastAPI, db: Session
) -> None:
    a, w1, _w2, _c = _filled(uni_app, db, "ce-iso-a")
    b, *_ = _world(uni_app, db, "ce-iso-b")
    link = _link(db, a, "linked", w1)
    assert _erase(b, link.id).status_code == 404
    assert b.call("admin", "GET", f"/api/v1/tenants/{b.tenant_id}/erasure-cases").json() == {
        "items": []
    }
    case = _erase(a, link.id).json()
    retry = b.call(
        "admin", "POST", f"/api/v1/tenants/{b.tenant_id}/erasure-cases/{case['id']}/retry"
    )
    assert retry.status_code == 404


def test_a_request_id_cannot_be_reused_for_another_person(uni_app: FastAPI, db: Session) -> None:
    users, w1, w2, _c = _filled(uni_app, db, "ce-reuse")
    one, two = _link(db, users, "linked", w1), _link(db, users, "many_only", w2)
    request_id = uuid4()
    assert _erase(users, one.id, request_id).status_code == 202
    clash = _erase(users, two.id, request_id)
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "REQUEST_ID_REUSED"


def test_a_missing_identity_is_refused(uni_app: FastAPI, db: Session) -> None:
    users, w1, _w2, _c = _filled(uni_app, db, "ce-noid")
    link = _link(db, users, "linked", w1)
    link.external_id = None
    db.commit()
    response = _erase(users, link.id)
    assert (
        response.status_code == 409 and response.json()["error"]["code"] == "IDENTITY_UNAVAILABLE"
    )


def test_the_link_lists_never_carry_the_raw_identity(uni_app: FastAPI, db: Session) -> None:
    users, *_ = _filled(uni_app, db, "ce-hide")
    body = users.call("admin", "GET", f"/api/v1/tenants/{users.tenant_id}/customer-links").text
    assert "SECRET-EXT" not in body
