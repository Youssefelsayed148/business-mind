"""D4a pure matching and DM rendering. Ported from Many `test_campaigns.py` (normalization,
keyword match types, template variables) plus the overlap rule used by `/conflicts`."""

import pytest

from app.meta.automations.matching import (
    find_matching_keyword,
    keyword_matches,
    keywords_overlap,
    normalize_comment,
    post_matches,
    render_template,
    template_variables,
    validate_template,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  PRICE!!  ", "price"),
        ("Price \U0001f600 please", "price please"),
        ("بِكَمْ السعر؟", "بكم السعر؟"),
        ("أريد إشتراك آخر", "اريد اشتراك اخر"),
        ("مدرسة على", "مدرسه علي"),
        ("", ""),
        ("   ", ""),
    ],
)
def test_normalize_comment(raw: str, expected: str) -> None:
    assert normalize_comment(raw) == expected


def test_match_types() -> None:
    assert keyword_matches("What is the PRICE?", "price", "contains")
    assert not keyword_matches("What is the cost?", "price", "contains")
    assert keyword_matches("Price!", "price", "exact")
    assert not keyword_matches("price please", "price", "exact")
    assert keyword_matches("price please", "price", "starts_with")
    assert not keyword_matches("the price", "price", "starts_with")
    assert keyword_matches("كم السعر", "السعر", "contains")
    assert keyword_matches("أسعار", "اسعار", "exact")
    assert not keyword_matches("", "price", "contains")
    assert not keyword_matches("price", "", "contains")


def test_find_matching_keyword_returns_first_hit() -> None:
    assert find_matching_keyword("cost and price", ["price", "cost"], "contains") == "price"
    assert find_matching_keyword("nothing here", ["price", "cost"], "contains") is None


def test_post_matches() -> None:
    assert post_matches("any_post", None, "p1")
    assert post_matches("any_post", None, None)
    assert post_matches("specific_post", "p1", "p1")
    assert not post_matches("specific_post", "p1", "p2")
    assert not post_matches("specific_post", "p1", None)
    assert not post_matches("specific_post", None, "p1")


def test_template_variables_and_rendering() -> None:
    assert template_variables("Hi {{username}}, see {link} for {{ keyword }}") == {
        "username",
        "link",
        "keyword",
    }
    validate_template("Hi {{username}} {{campaign_name}} {{media_url}}")
    with pytest.raises(ValueError, match="Unknown template variables: secret"):
        validate_template("Hi {{secret}}")
    assert render_template("Hi {{username}}! {{link}}", {"username": "Mona"}) == "Hi Mona!"
    assert render_template("Hi {username}", {}) == "Hi there"
    with pytest.raises(ValueError, match="empty"):
        render_template("{{link}}", {"link": ""})
    with pytest.raises(ValueError, match="1000"):
        render_template("x" * 1001, {})


def test_keywords_overlap() -> None:
    assert keywords_overlap("price", "price", "exact", "exact")
    assert not keywords_overlap("price", "price list", "exact", "exact")
    assert keywords_overlap("price list", "price", "exact", "contains")
    assert keywords_overlap("price list", "price", "exact", "starts_with")
    assert not keywords_overlap("the price", "price", "exact", "starts_with")
    assert keywords_overlap("price", "the price", "contains", "exact")
    assert keywords_overlap("price", "price list", "contains", "contains")
    assert not keywords_overlap("price", "cost", "contains", "starts_with")
