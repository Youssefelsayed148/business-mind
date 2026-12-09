"""Meta error classification (ported from Many ``test_meta_errors.py``) and GraphError (DB-free)."""

from collections.abc import Iterator

import pytest

from app.meta.graph.errors import (
    GraphError,
    GraphNetworkError,
    GraphOAuthError,
    GraphTimeoutError,
    classify_meta_error,
    redact,
)


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    """Override the DB-backed autouse fixture: these tests are DB-free."""
    yield


@pytest.mark.parametrize(
    ("status", "body", "category", "retryable"),
    [
        (500, {"error": {"message": "Internal server error"}}, "retryable", True),
        (429, {"error": {"message": "Rate limit"}}, "retryable", True),
        (400, {"error": {"message": "Invalid token", "code": 190}}, "token_error", False),
        (
            403,
            {"error": {"message": "Insufficient permission", "code": 200}},
            "permission_error",
            False,
        ),
        (
            400,
            {"error": {"message": "Private reply expired", "error_subcode": 2018278}},
            "expired_private_reply",
            False,
        ),
        (400, {"error": {"message": "Policy violation detected"}}, "policy_error", False),
        (400, {"error": {"message": "User is not available"}}, "user_unreachable", False),
        (404, {"error": {"message": "Comment does not exist"}}, "invalid_reference", False),
        # Unrecognized errors are retried, not dropped.
        (400, {"error": {"message": "Something weird", "code": 99999}}, "unclassified", True),
        # Localized (non-English) messages must not become permanent failures.
        (
            400,
            {"error": {"message": "L'utilisateur demandé est introuvable.", "code": 100}},
            "unclassified",
            True,
        ),
        # "not authorized" is a permission error, not a token error ("auth" substring).
        (400, {"error": {"message": "User not authorized"}}, "permission_error", False),
        # Numeric-string codes are understood.
        (400, {"error": {"message": "x", "code": "190"}}, "token_error", False),
    ],
)
def test_classify_meta_error(
    status: int, body: dict[str, object], category: str, retryable: bool
) -> None:
    result = classify_meta_error(status, body)
    assert result.category == category
    assert result.retryable is retryable


def test_classify_tolerates_malformed_bodies() -> None:
    assert classify_meta_error(400, []).category == "unclassified"
    assert classify_meta_error(400, {"error": "boom"}).category == "unclassified"
    assert classify_meta_error(400, {"error": {"message": 5}}).category == "unclassified"


def test_graph_error_exposes_codes_and_flags_without_body_in_repr() -> None:
    body = {"error": {"message": "Rate", "code": 130429, "error_subcode": "7", "data": "private"}}
    exc = GraphError("Rate", status_code=400, response_body=body)
    assert exc.meta_code == 130429
    assert exc.meta_subcode == 7
    assert exc.is_rate_limited is True
    assert exc.is_auth_expired is False
    assert exc.retryable is True  # unclassified 400 -> retryable, as in Many
    assert "private" not in str(exc) and "private" not in repr(exc)


@pytest.mark.parametrize("code", [190, 102])
def test_graph_error_auth_expired(code: int) -> None:
    exc = GraphOAuthError("x", status_code=400, response_body={"error": {"code": code}})
    assert isinstance(exc, GraphError)
    assert exc.is_auth_expired is True
    assert exc.retryable is False


def test_http_429_is_rate_limited_and_messenger_codes_too() -> None:
    assert GraphError("x", status_code=429).is_rate_limited is True
    for code in (4, 17, 32, 613, 131056):
        exc = GraphError("x", status_code=400, response_body={"error": {"code": code}})
        assert exc.is_rate_limited is True


def test_transport_errors_are_typed() -> None:
    assert GraphTimeoutError("t").error_code == "timeout"
    assert GraphNetworkError("n").error_code == "network_error"
    assert GraphTimeoutError("t").classification is None
    assert isinstance(GraphTimeoutError("t"), GraphError)


def test_redact_replaces_every_secret() -> None:
    text = "token tok-abcdef and tok-abcdef, secret s3cret-xyz, short t"
    assert redact(text, ["tok-abcdef", "", "s3cret-xyz", "t"]) == (
        "token [REDACTED] and [REDACTED], secret [REDACTED], short t"
    )
