"""No query string in the access log; TOTP past-step window. No database, synthetic data."""

import logging

from app.core.access_log import DropQueryString, install_access_log_filter
from app.identity import mfa

SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


def _record(path: str) -> logging.LogRecord:
    args = ("10.0.0.1:1", "GET", path, "1.1", 200)
    return logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)


def test_query_string_is_dropped_from_the_access_log() -> None:
    record = _record("/api/meta/webhook?hub.mode=subscribe&hub.verify_token=s3cret")
    assert DropQueryString().filter(record) is True
    assert record.getMessage() == '10.0.0.1:1 - "GET /api/meta/webhook HTTP/1.1" 200'


def test_filter_is_installed_once() -> None:
    install_access_log_filter()
    install_access_log_filter()
    filters = logging.getLogger("uvicorn.access").filters
    assert sum(isinstance(f, DropQueryString) for f in filters) == 1


def test_past_steps_widen_only_the_past_side() -> None:
    at = 1_000_000.0
    step = int(at // 30)
    old = mfa.totp(SECRET, at - 60)
    assert mfa.match_totp(SECRET, old, at=at, last_used_step=None) is None
    assert mfa.match_totp(SECRET, old, at=at, last_used_step=None, past_steps=3) == step - 2
    future = mfa.totp(SECRET, at + 60)
    assert mfa.match_totp(SECRET, future, at=at, last_used_step=None, past_steps=3) is None
    # A used step stays used.
    assert mfa.match_totp(SECRET, old, at=at, last_used_step=step - 2, past_steps=3) is None
