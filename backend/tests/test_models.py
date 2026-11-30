import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User
from app.models.user_workspace_membership import UserWorkspaceMembership
from app.models.workspace import Workspace
from tests.conftest import skip_if_no_db


@skip_if_no_db
def test_create_admin_script_creates_user(db_session: Session):
    from app.scripts.create_admin import create_admin, create_default_workspace

    workspace = create_default_workspace(db_session)
    assert workspace.slug == "default"

    user = create_admin(db_session, "admin@test.com", "admin123", "Admin")
    assert user.email == "admin@test.com"
    assert user.role == "admin"

    # Idempotent: running again should not duplicate
    user2 = create_admin(db_session, "admin@test.com", "admin123", "Admin")
    assert user2.id == user.id


def _memberships(db: Session, user: User) -> list[tuple[str, str, str]]:
    return [
        (workspace.slug, membership.role, membership.source)
        for membership, workspace in db.query(UserWorkspaceMembership, Workspace)
        .join(Workspace, Workspace.id == UserWorkspaceMembership.workspace_id)
        .filter(UserWorkspaceMembership.user_id == user.id)
        .all()
    ]


@skip_if_no_db
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_create_admin_script_adds_default_workspace_membership(db_session: Session, role: str):
    from app.scripts.create_admin import create_admin

    user = create_admin(db_session, f"new-{role}@test.com", "admin123", "New", role)

    assert _memberships(db_session, user) == [("default", role, "local")]


@skip_if_no_db
def test_create_admin_script_repairs_a_user_without_membership_once(db_session: Session):
    from app.scripts.create_admin import create_admin

    existing = User(
        id=uuid.uuid4(),
        email="old@test.com",
        name="Old",
        password_hash=hash_password("pass"),
        role="viewer",
    )
    db_session.add(existing)
    db_session.commit()

    # The role argument must not raise an existing user's access.
    for _ in range(2):
        user = create_admin(db_session, "old@test.com", "ignored", "Ignored", "owner")

    assert user.id == existing.id
    assert user.role == "viewer"
    assert _memberships(db_session, user) == [("default", "viewer", "local")]


@skip_if_no_db
def test_create_admin_script_leaves_sso_shadow_users_alone(db_session: Session):
    from app.scripts.create_admin import create_admin

    shadow = User(
        id=uuid.uuid4(),
        email="shadow@test.com",
        password_hash=hash_password("pass"),
        role="admin",
        sso_subject=uuid.uuid4(),
        auth_source="sso",
    )
    db_session.add(shadow)
    db_session.commit()

    create_admin(db_session, "shadow@test.com", "ignored", "Ignored")

    assert _memberships(db_session, shadow) == []


@skip_if_no_db
def test_duplicate_workspace_slug_rejected(db_session: Session):
    ws1 = Workspace(id=uuid.uuid4(), name="First", slug="test-slug")
    db_session.add(ws1)
    db_session.commit()

    ws2 = Workspace(id=uuid.uuid4(), name="Second", slug="test-slug")
    db_session.add(ws2)
    with pytest.raises(Exception):
        db_session.commit()


@skip_if_no_db
def test_duplicate_user_email_rejected(db_session: Session):
    u1 = User(
        id=uuid.uuid4(),
        email="dup@test.com",
        name="User1",
        password_hash=hash_password("pass"),
        role="user",
    )
    db_session.add(u1)
    db_session.commit()

    u2 = User(
        id=uuid.uuid4(),
        email="dup@test.com",
        name="User2",
        password_hash=hash_password("pass"),
        role="user",
    )
    db_session.add(u2)
    with pytest.raises(Exception):
        db_session.commit()
