# ruff: noqa: F811  (uni_app is a fixture imported from tests/linking_helpers.py)
"""Phase 6G: regression tests for the security-review findings fixed in the data-unification code.

G-01 retry after a crash between the erase commit and the case update (no duplicate event, no 500);
G-02 a missing channel connection must not mark the person erased.

D8: G-03 (Many's free text in the combined audit) and G-04 (a staff-set channel reference changing
the Many path) covered code that no longer exists: the combined audit no longer reads Many's log and
nothing is sent to Many any more.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ChannelConnection, ChannelEvent, Contact, ErasureCase
from tests.linking_helpers import uni_app  # noqa: F401
from tests.test_customer_erasure import _erase, _filled, _link


def _retry(users: Any, case_id: str) -> Any:
    return users.call(
        "admin", "POST", f"/api/v1/tenants/{users.tenant_id}/erasure-cases/{case_id}/retry"
    )


def test_a_missing_connection_does_not_mark_the_person_erased(
    uni_app: FastAPI, db: Session
) -> None:  # G-02
    users, w1, _w2, contact = _filled(uni_app, db, "g02")
    contact_id = contact.id
    link = _link(db, users, "linked", w1)
    for connection in db.scalars(
        select(ChannelConnection).where(ChannelConnection.tenant_id == users.tenant_id)
    ):
        connection.many_channel_ref = "somewhere-else"
    db.commit()
    response = _erase(users, link.id)
    assert response.status_code == 202, response.text
    assert response.json()["state"] == "needs_action"
    assert response.json()["reason"] == "connection_missing"
    db.expire_all()
    kept = db.get(type(link), link.id)
    assert kept is not None and kept.state == "linked"  # still visible, not hidden as erased
    assert db.scalar(select(func.count(Contact.id)).where(Contact.id == contact_id)) == 1


def test_a_retry_after_a_crash_between_commit_and_update_finishes_without_a_500(
    uni_app: FastAPI, db: Session
) -> None:  # G-01
    users, w1, _w2, _contact = _filled(uni_app, db, "g01")
    link = _link(db, users, "linked", w1)
    first = _erase(users, link.id)
    assert first.status_code == 202, first.text
    case_id = first.json()["id"]
    # Put the rows back as they were when the process died after the SaaS erase committed but
    # before the case and link were updated: the erase event exists, the case is still open.
    db.expire_all()
    case = db.get(ErasureCase, case_id)
    assert case is not None
    case.state = "requested"
    held = db.get(type(link), link.id)
    assert held is not None
    held.state = "linked"
    held.external_id = "SECRET-EXT-U1"
    db.commit()
    events_before = db.scalar(select(func.count(ChannelEvent.id)))
    retried = _retry(users, case_id)
    assert retried.status_code == 202, retried.text
    assert retried.json()["state"] == "complete"
    db.expire_all()
    assert db.scalar(select(func.count(ChannelEvent.id))) == events_before  # no second event
