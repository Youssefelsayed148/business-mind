"""Pure outbound retry and splitting tests; no network or database."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

import app.channels.outbound as outbound
from app.channels.outbound import split_reply


@pytest.fixture(autouse=True)
def clean_tables() -> None:
    """Override the integration-only DB cleanup for this pure unit suite."""


def test_date_retry_after() -> None:
    future = format_datetime(datetime.now(UTC) + timedelta(seconds=150))
    assert 148 <= outbound.retry_delay(1, future) <= 151
    assert 14 <= outbound.retry_delay(1, "bad-date") <= 22
    assert 14 <= outbound.retry_delay(1, "NaN") <= 22


@pytest.mark.parametrize("channel", ["whatsapp", "instagram", "messenger"])
def test_split_sentence_boundaries_and_unbroken_text(channel: str) -> None:
    full = "One sentence. " * 140
    parts = split_reply(full, channel)
    assert "".join(parts) == full and all(len(p) <= 1000 for p in parts)
    assert all(len(p.encode("utf-8")) <= 900 for p in parts) or channel != "instagram"
    assert all(p.endswith(". ") for p in parts)
    if channel == "instagram":
        # Instagram is limited in UTF-8 bytes (900): "س" is two bytes, so 450 per part.
        assert split_reply("س" * 2100, channel) == ["س" * 450] * 4 + ["س" * 300]
    else:
        assert split_reply("س" * 2100, channel) == ["س" * 1000, "س" * 1000, "س" * 100]
