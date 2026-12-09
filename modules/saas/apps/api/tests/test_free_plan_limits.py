"""W1.5: free-plan limits. Every plan counter is enforced somewhere, or listed here as not.

The enforcement map is checked against COUNTERS so adding a counter forces an entry; each entry
names the source file and a marker that must still be present in it. Numbers are PLACEHOLDERS.
"""

from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text

from app.core.config import Settings
from app.quotas.plans import PLACEHOLDER_PLAN_LIMITS
from app.quotas.rag import FREE_PLAN_RAG_CEILING, scope
from app.quotas.rag_contracts import RagLimits
from app.quotas.service import COUNTERS
from tests.conftest import build_test_settings
from tests.helpers import make_bot, seeded_tenant

APP = Path(__file__).resolve().parents[1] / "app"

# counter -> (file, marker proving the limit is checked, what is enforced)
ENFORCED: dict[str, tuple[str, str, str]] = {
    "bots": ("bots/factory.py", 'require_capacity(db, tenant, "bots")', "bot creation"),
    "seats": ("identity/team.py", 'require_capacity(db, tenant, "seats")', "invitations"),
    "monthly_messages": (
        "widget/service.py",
        'require_capacity(db, tenant, "monthly_messages")',
        "widget and chat replies",
    ),
    "contacts": ("contacts/router.py", '"contacts"', "contact creation"),
    "channel_connections": ("channels/router.py", ".channel_connections", "connecting a channel"),
    "sentiment_runs": ("quotas/sentiment.py", "sentiment_runs", "sentiment jobs"),
    "pages_per_bot": ("knowledge/ingest.py", ".pages_per_bot", "crawl and ingest page cap"),
    "upload_file_mb": ("knowledge/service.py", ".upload_file_mb", "per-file upload size"),
}
# Honest gaps: limit enforced, but the usage figure shown to the customer is not measured.
USAGE_NOT_MEASURED = {"upload_file_mb"}


def test_every_counter_has_an_enforcement_entry_and_the_code_is_still_there() -> None:
    assert set(ENFORCED) == set(COUNTERS)
    for counter, (file, marker, _what) in ENFORCED.items():
        assert marker in (APP / file).read_text(), f"{counter}: {marker!r} missing in {file}"


def test_free_plan_has_a_ceiling_for_every_counter() -> None:
    free = PLACEHOLDER_PLAN_LIMITS["free"]
    assert all(getattr(free, name) >= 0 for name in COUNTERS)
    assert free.bots == 1 and free.seats == 2 and free.channel_connections == 1
    assert free.sentiment_runs == 0  # not part of the free plan
    assert USAGE_NOT_MEASURED == {"upload_file_mb"}


def test_free_plan_token_ceiling_is_off_by_default_and_on_by_flag(app: Any, db: Any) -> None:
    users = seeded_tenant(app, db)
    bot = make_bot(users, "Aida")
    db.execute(
        text("UPDATE tenants SET plan_label='free' WHERE id=CAST(:t AS uuid)"),
        {"t": str(users.tenant_id)},
    )
    db.commit()
    off = build_test_settings()
    _, limits = scope(db, users.tenant_id, UUID(bot["id"]), off)
    assert limits.monthly_tokens is None  # uncapped, as before
    on = build_test_settings(free_plan_rag_ceiling_enabled=True)
    _, limits = scope(db, users.tenant_id, UUID(bot["id"]), on)
    assert limits.monthly_tokens == FREE_PLAN_RAG_CEILING.monthly_tokens == 200_000
    # An explicit configuration for "free" always wins over the placeholder.
    explicit = build_test_settings(
        free_plan_rag_ceiling_enabled=True, rag_plan_limits={"free": RagLimits(monthly_tokens=5)}
    )
    _, limits = scope(db, users.tenant_id, UUID(bot["id"]), explicit)
    assert limits.monthly_tokens == 5


def test_flag_defaults_off() -> None:
    assert Settings.model_fields["free_plan_rag_ceiling_enabled"].default is False
