"""Phase D5b: migration 0048_meta_instagram_messaging upgrades, downgrades and upgrades again.

It only widens ck_channel_comments_status with 'prompt_sent' (the follow gate's waiting state).
"""

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from app.db.session import sqlalchemy_url
from tests.conftest import create_database, disposable_url, run_migrations


def _status_check(url: str) -> str:
    engine = create_engine(sqlalchemy_url(url))
    try:
        checks = inspect(engine).get_check_constraints("channel_comments")
    finally:
        engine.dispose()
    [check] = [c for c in checks if c["name"] == "ck_channel_comments_status"]
    return str(check["sqltext"])


def test_migration_0048_up_down_up(base_url: str) -> None:
    name = str(make_url(base_url).database) + "_m0048_test"
    url = disposable_url(base_url, name)
    create_database(base_url, name)
    run_migrations(url, upgrade_to="0048_meta_instagram_messaging")
    assert "prompt_sent" in _status_check(url)
    run_migrations(url, upgrade_to="", downgrade_to="0049_plans_entitlements")
    after_down = _status_check(url)
    assert "prompt_sent" not in after_down and "cooldown" in after_down
    run_migrations(url, upgrade_to="head")
    assert "prompt_sent" in _status_check(url)
