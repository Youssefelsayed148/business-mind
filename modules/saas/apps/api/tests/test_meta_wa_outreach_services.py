"""D2b WhatsApp outreach services: consent (grant, revoke, attested import, ledger), template
validation, rendering, sync and delete, and the template-send invariant.

Ported/adapted from Many `test_whatsapp_consent_template_services.py`,
`test_whatsapp_template_send_invariant.py` and `test_templates.py` (Many's renderer cases are
for Instagram DM text; the equivalent cases here cover the WhatsApp template renderer).
Meta calls use a fake management client; no network.
"""

import ast
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChannelConnection, MetaChannelAccount
from app.meta.graph import WhatsappManagementResult
from app.meta.whatsapp.models import WhatsappConsent, WhatsappConsentEvent
from app.meta.whatsapp_outreach import consent_service, template_service
from app.meta.whatsapp_outreach.consent_service import ConsentValidationError
from app.meta.whatsapp_outreach.models import WhatsappTemplate
from app.meta.whatsapp_outreach.template_service import TemplateValidationError
from tests.helpers import TenantUsers
from tests.test_meta_whatsapp_messaging import meta_settings, native_whatsapp

WA = "16315551234"


def seed(
    app: Any, db: Session, prefix: str
) -> tuple[TenantUsers, ChannelConnection, MetaChannelAccount, UUID]:
    users, connection, account = native_whatsapp(app, db, prefix=prefix, settings=meta_settings())
    return users, connection, account, UUID(users.users["admin"]["id"])


def contact(
    db: Session, connection: ChannelConnection, wa_id: str = WA, consent: str = "unknown"
) -> WhatsappConsent:
    row = WhatsappConsent(
        tenant_id=connection.tenant_id,
        connection_id=connection.id,
        wa_id=wa_id,
        marketing_consent=consent,
    )
    db.add(row)
    db.flush()
    return row


def ledger(db: Session, row: WhatsappConsent) -> list[WhatsappConsentEvent]:
    return list(
        db.scalars(
            select(WhatsappConsentEvent)
            .where(WhatsappConsentEvent.consent_id == row.id)
            .order_by(WhatsappConsentEvent.created_at)
        )
    )


# --- Consent ----------------------------------------------------------------------------


def test_unattested_import_is_refused_and_preserves_existing_opt_in(app: Any, db: Session) -> None:
    _users, connection, _account, actor = seed(app, db, "wo-unatt")
    row = contact(db, connection, consent="opted_in")
    with pytest.raises(ConsentValidationError, match="import_attestation_required"):
        consent_service.import_contacts(
            db,
            connection=connection,
            csv_data=f"wa_id,name\n+{WA},Existing\n",
            filename="unattested.csv",
            actor_user_id=actor,
        )
    assert row.marketing_consent == "opted_in" and row.consent_at is None
    assert ledger(db, row) == []


def test_attested_import_grants_unknown_skips_opted_out_and_records_evidence(
    app: Any, db: Session
) -> None:
    _users, connection, _account, actor = seed(app, db, "wo-att")
    opted_out = contact(db, connection, consent="opted_out")
    csv_data = (
        "phone,display_name\n"
        f"+{WA},Out\n"
        "+16315550000,New Person\n"
        "+16315550000,Duplicate row\n"
        "6315550001,No plus\n"
        "+1 631 555 0002,Formatted\n"
    )
    result = consent_service.import_contacts(
        db,
        connection=connection,
        csv_data=csv_data,
        filename="C:\\Users\\me\\list.csv",
        actor_user_id=actor,
        attestation_text="I attest that these contacts opted in.",
    )
    assert (result.imported, result.created, result.deduplicated, result.invalid) == (2, 1, 2, 2)
    assert opted_out.marketing_consent == "opted_out"
    [event] = ledger(db, opted_out)
    assert event.event_type == "import" and event.source == "imported_attested"
    assert event.evidence["skipped_opted_out"] is True
    assert event.evidence["filename"] == "list.csv" and len(event.evidence["file_hash"]) == 64
    new = db.scalar(select(WhatsappConsent).where(WhatsappConsent.wa_id == "16315550000"))
    assert new is not None and new.marketing_consent == "opted_in"
    assert new.consent_source == "imported_attested" and new.display_name == "New Person"
    assert new.tenant_id == connection.tenant_id
    [new_event] = ledger(db, new)
    assert new_event.evidence["row_number"] == 3 and new_event.actor_user_id == actor


def test_import_limits_and_encoding(app: Any, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    _users, connection, _account, actor = seed(app, db, "wo-lim")

    def run(data: bytes) -> Any:
        return consent_service.import_contacts(
            db,
            connection=connection,
            csv_data=data,
            filename="x.csv",
            actor_user_id=actor,
            attestation_text="ok",
        )

    with pytest.raises(ConsentValidationError, match="import_csv_must_be_utf8"):
        run(b"wa_id\n+\xff\xfe\n")
    monkeypatch.setattr(consent_service, "MAX_IMPORT_ROWS", 2)
    with pytest.raises(ConsentValidationError, match="import_row_limit_exceeded"):
        run(b"wa_id\n+16315550001\n+16315550002\n+16315550003\n")
    monkeypatch.setattr(consent_service, "MAX_IMPORT_BYTES", 10)
    with pytest.raises(ConsentValidationError, match="import_file_too_large"):
        run(b"wa_id\n+16315550001\n")
    assert db.scalar(select(WhatsappConsent)) is None


def test_manual_grant_requires_actor_and_nonempty_proof(app: Any, db: Session) -> None:
    _users, connection, _account, actor = seed(app, db, "wo-grant")
    row = contact(db, connection)
    with pytest.raises(ConsentValidationError, match="manual_consent_actor_required"):
        consent_service.grant(db, row=row, evidence={"note": "Phone confirmation"})
    with pytest.raises(ConsentValidationError, match="manual_consent_proof_required"):
        consent_service.grant(db, row=row, actor_user_id=actor, evidence={"note": "  "})
    consent_service.grant(
        db, row=row, actor_user_id=actor, evidence={"proof": "Signed paper form #42"}
    )
    [event] = ledger(db, row)
    assert row.marketing_consent == "opted_in" and row.consent_source == "manual"
    assert event.event_type == "opt_in" and event.actor_user_id == actor


def test_resubscribe_requires_evidence_and_uses_resubscribe_event(app: Any, db: Session) -> None:
    _users, connection, _account, _actor = seed(app, db, "wo-resub")
    row = contact(db, connection, consent="opted_out")
    with pytest.raises(ConsentValidationError, match="resubscribe_evidence_required"):
        consent_service.grant(db, row=row, source="web_form")
    consent_service.grant(
        db,
        row=row,
        source="web_form",
        evidence={"proof": "Signed opt-in token", "url": "https://example.test/opt-in"},
    )
    [event] = ledger(db, row)
    assert row.marketing_consent == "opted_in" and event.event_type == "resubscribe"


def test_revoke_records_ledger_and_marketing_rules(app: Any, db: Session) -> None:
    _users, connection, _account, actor = seed(app, db, "wo-rev")
    row = contact(db, connection, consent="opted_in")
    assert consent_service.is_marketing_allowed(row, {}) is True
    consent_service.revoke(db, row=row, actor_user_id=actor, evidence={"proof": "Asked by phone"})
    [event] = ledger(db, row)
    assert row.marketing_consent == "opted_out" and row.opted_out_at is not None
    assert event.event_type == "revoke" and event.evidence == {"proof": "Asked by phone"}
    assert consent_service.is_marketing_allowed(row, {"ctwa_counts_as_consent": True}) is False
    unknown = contact(db, connection, wa_id="16315550009")
    assert consent_service.is_marketing_allowed(unknown, {}) is False


def test_explicit_wa_id_never_guesses() -> None:
    assert consent_service.explicit_wa_id("+16315551234") == "16315551234"
    assert consent_service.explicit_wa_id(" +16315551234 ") == "16315551234"
    for raw in ("16315551234", "+1 631 555 1234", "+1-631", "", None, "+abc"):
        assert consent_service.explicit_wa_id(raw) is None


# --- Templates --------------------------------------------------------------------------


def _variable_template() -> WhatsappTemplate:
    return WhatsappTemplate(
        tenant_id=uuid4(),
        connection_id=uuid4(),
        name="shipping_update",
        language="en_US",
        category="utility",
        status="approved",
        components=[
            {"type": "HEADER", "format": "TEXT", "text": "Order {{1}}"},
            {"type": "BODY", "text": "Hello {{2}}, delivery is {{3}}."},
            {"type": "FOOTER", "text": "Thank you"},
        ],
    )


def test_template_variable_validation_and_rendering() -> None:
    template = _variable_template()
    template_service.validate_template_variables(template, {1: "A-42", 2: "Ada", 3: "tomorrow"})
    template_service.validate_template_variables(
        template, {"1": "A-42", "2": "Ada", "3": "tomorrow"}
    )
    assert template_service.render_template_components(template, ["A-42", "Ada", "tomorrow"]) == [
        {"type": "header", "parameters": [{"type": "text", "text": "A-42"}]},
        {
            "type": "body",
            "parameters": [{"type": "text", "text": "Ada"}, {"type": "text", "text": "tomorrow"}],
        },
    ]
    with pytest.raises(TemplateValidationError, match="template_variable_count_mismatch"):
        template_service.validate_template_variables(template, ["A-42", "Ada"])
    with pytest.raises(TemplateValidationError, match="template_variable_value_empty"):
        template_service.validate_template_variables(template, ["A-42", " ", "tomorrow"])
    with pytest.raises(TemplateValidationError, match="template_variable_keys_invalid"):
        template_service.validate_template_variables(template, {"x": "A"})
    template.components[1]["text"] = "Hello {{3}}"
    with pytest.raises(TemplateValidationError, match="template_variables_not_sequential"):
        template_service.validate_template_variables(template, ["A-42", "Ada", "tomorrow"])


def test_template_without_variables_renders_nothing_and_numbers_are_text() -> None:
    template = _variable_template()
    template.components = [{"type": "BODY", "text": "Hi there"}]
    assert template_service.render_template_components(template, []) == []
    template.components = [{"type": "BODY", "text": "Total {{1}}"}]
    assert template_service.render_template_components(template, [12.5]) == [
        {"type": "body", "parameters": [{"type": "text", "text": "12.5"}]}
    ]


@pytest.mark.parametrize(
    ("name", "language", "category", "components", "code"),
    [
        ("Bad Name", "en_US", "utility", [], "template_name_invalid"),
        ("ok_name", "english", "utility", [], "template_language_invalid"),
        ("ok_name", "en_US", "promo", [], "template_category_invalid"),
        ("ok_name", "en", "utility", [{"text": "no type"}], "template_components_invalid"),
        (
            "ok_name",
            "en",
            "utility",
            [{"type": "BODY", "text": "x" * 1025}],
            "template_component_text_too_long",
        ),
        (
            "ok_name",
            "en",
            "utility",
            [{"type": "BODY", "text": "Hi {{2}}"}],
            "template_variables_not_sequential",
        ),
        (
            "ok_name",
            "en",
            "utility",
            [{"type": "BODY", "text": "Hi {{1}}"}],
            "template_variable_examples_required",
        ),
    ],
)
def test_validate_template_rules(
    name: str, language: str, category: str, components: list[dict[str, Any]], code: str
) -> None:
    with pytest.raises(TemplateValidationError, match=code):
        template_service.validate_template(name, language, category, components)


def test_validate_template_accepts_examples() -> None:
    template_service.validate_template(
        "seasonal_offer",
        "ar",
        "marketing",
        [{"type": "BODY", "text": "Hi {{1}}", "example": {"body_text": [["Ada"]]}}],
    )


class FakeManagement:
    def __init__(self, *, list_result: Any = None, delete_result: Any = None) -> None:
        self.list_result = list_result
        self.delete_result = delete_result
        self.delete_calls: list[tuple[str, str]] = []

    def list_templates(self, _token: str, _waba: str) -> Any:
        return self.list_result

    def delete_template_by_name(self, _token: str, waba: str, name: str) -> Any:
        self.delete_calls.append((waba, name))
        return self.delete_result


def _template(
    db: Session, account: MetaChannelAccount, name: str, **values: Any
) -> WhatsappTemplate:
    row = WhatsappTemplate(
        tenant_id=account.tenant_id,
        connection_id=account.connection_id,
        name=name,
        language=values.pop("language", "en_US"),
        category=values.pop("category", "utility"),
        status=values.pop("status", "approved"),
        components=values.pop("components", []),
        **values,
    )
    db.add(row)
    db.flush()
    return row


def test_sync_templates_updates_existing_and_imports_meta_only_template(
    app: Any, db: Session
) -> None:
    _users, _connection, account, _actor = seed(app, db, "wo-sync")
    existing = _template(db, account, "shipping_update", status="pending", meta_template_id="old")
    rows = [
        {
            "id": "meta-existing",
            "name": "shipping_update",
            "language": "en_US",
            "category": "UTILITY",
            "status": "APPROVED",
            "quality_score": {"score": "GREEN"},
            "components": [{"type": "BODY", "text": "Ready"}],
        },
        {
            "id": "meta-direct",
            "name": "created_in_meta",
            "language": "ar",
            "category": "MARKETING",
            "status": "PAUSED",
            "components": [{"type": "BODY", "text": "Offer"}],
        },
        {"name": 5, "language": "en"},
        "garbage",
    ]
    client: Any = FakeManagement(list_result=WhatsappManagementResult(success=True, data=rows))
    result = template_service.sync_templates(
        db, account=account, access_token="token", client=client
    )
    assert (result.success, result.created, result.updated) == (True, 1, 1)
    assert existing.meta_template_id == "meta-existing" and existing.status == "approved"
    assert existing.quality_score == "GREEN" and existing.last_synced_at is not None
    imported = db.scalar(select(WhatsappTemplate).where(WhatsappTemplate.name == "created_in_meta"))
    assert imported is not None and imported.tenant_id == account.tenant_id
    assert imported.category == "marketing" and imported.status == "paused"


def test_sync_templates_failure_changes_nothing(app: Any, db: Session) -> None:
    _users, _connection, account, _actor = seed(app, db, "wo-syncf")
    template = _template(db, account, "unchanged")
    client: Any = FakeManagement(
        list_result=WhatsappManagementResult(success=False, error_message="Meta failed")
    )
    result = template_service.sync_templates(
        db, account=account, access_token="token", client=client
    )
    assert result.success is False and result.error_message == "Meta failed"
    assert template.status == "approved"


def test_delete_marks_all_languages_deleted_and_failure_or_use_changes_nothing(
    app: Any, db: Session
) -> None:
    _users, _connection, account, _actor = seed(app, db, "wo-del")
    rows = [
        _template(db, account, "seasonal_offer", language=lang, category="marketing")
        for lang in ("en_US", "ar")
    ]
    untouched = _template(db, account, "failed_delete")
    ok: Any = FakeManagement(delete_result=WhatsappManagementResult(success=True, data={}))
    template_service.delete_template_by_name(
        db, account=account, template=rows[0], access_token="t", client=ok
    )
    assert [row.status for row in rows] == ["deleted", "deleted"]
    assert ok.delete_calls == [("900800", "seasonal_offer")]

    failing: Any = FakeManagement(delete_result=WhatsappManagementResult(success=False))
    template_service.delete_template_by_name(
        db, account=account, template=untouched, access_token="t", client=failing
    )
    assert untouched.status == "approved"

    saved_checks = list(template_service.in_use_checks)
    template_service.in_use_checks.append(lambda _db, row: row.name == "failed_delete")
    try:
        with pytest.raises(template_service.TemplateInUseError):
            template_service.delete_template_by_name(
                db, account=account, template=untouched, access_token="t", client=ok
            )
    finally:
        template_service.in_use_checks[:] = saved_checks
    assert len(ok.delete_calls) == 1


# --- Invariant --------------------------------------------------------------------------


def test_send_template_message_has_no_unapproved_application_callers() -> None:
    """Only the Graph client defines it; the test send (D2b) and the campaign sender (D2c)
    are the only approved callers."""
    app_root = Path(__file__).resolve().parents[1] / "app"
    allowed = {
        "meta/graph/whatsapp_client.py",
        "meta/whatsapp_outreach/template_send.py",
        "meta/whatsapp_campaigns/engine.py",
    }
    violations = []
    for path in app_root.rglob("*.py"):
        relative = path.relative_to(app_root).as_posix()
        if relative in allowed:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            imported = isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                alias.name == "send_template_message" for alias in node.names
            )
            referenced = (
                isinstance(node, ast.Attribute) and node.attr == "send_template_message"
            ) or (isinstance(node, ast.Name) and node.id == "send_template_message")
            if imported or referenced:
                violations.append(f"{relative}:{getattr(node, 'lineno', 0)}")
    assert violations == [], f"send_template_message has unapproved callers: {violations}"
