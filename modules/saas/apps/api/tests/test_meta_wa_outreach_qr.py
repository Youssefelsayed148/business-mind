"""D2b WhatsApp message QR codes: prefilled text rules, create/delete against a fake Meta
client, and inbound attribution ('START T5' from an issued code grants consent with the tag
as evidence and opens the service window).

Ported/adapted from Many `test_whatsapp_qr_codes.py`. The Graph request shapes of the QR
client are covered by tests/test_meta_graph_whatsapp.py; here Meta answers come from a
fake client or a MockGraphTransport. No network.
"""

import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ChannelConnection, MetaChannelAccount
from app.meta.graph import WhatsappManagementResult
from app.meta.whatsapp import consent as consent_module
from app.meta.whatsapp.models import WhatsappConsent, WhatsappConsentEvent
from app.meta.whatsapp_outreach import qr_service as qr
from app.meta.whatsapp_outreach.models import WhatsappQrCode
from tests.test_meta_whatsapp_messaging import deliver, meta_settings, native_whatsapp, wa_message


class FakeClient:
    def __init__(self, create: Any = None, delete: Any = None) -> None:
        self._create, self._delete = create, delete
        self.created: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self._n = 0

    def create_qr_code(self, _token: str, phone_number_id: str, prefilled: str) -> Any:
        self.created.append((phone_number_id, prefilled))
        self._n += 1
        code = f"ABCDEFGHIJKL{self._n:02d}"
        return self._create or WhatsappManagementResult(
            success=True,
            data={
                "code": code,
                "prefilled_message": prefilled,
                "deep_link_url": f"https://wa.me/message/{code}",
            },
        )

    def delete_qr_code(self, _token: str, _phone: str, code: str) -> Any:
        self.deleted.append(code)
        return self._delete or WhatsappManagementResult(success=True, data={"success": True})


def seed(
    app: Any, db: Session, prefix: str, keywords: list[str] | None = None, phone: str = "100200300"
) -> tuple[ChannelConnection, MetaChannelAccount, UUID]:
    users, connection, account = native_whatsapp(
        app, db, prefix=prefix, phone=phone, settings=meta_settings()
    )
    account.settings = {
        "opt_in_keywords": keywords if keywords is not None else ["START"],
        "opt_out_keywords": ["STOP"],
        "display_phone_number": "+15551234567",
    }
    db.commit()
    return connection, account, UUID(users.users["admin"]["id"])


def create(
    db: Session, account: MetaChannelAccount, actor: UUID, client: Any, **kw: Any
) -> tuple[WhatsappQrCode | None, WhatsappManagementResult]:
    return qr.create_qr_code(
        db,
        account=account,
        access_token="t",
        label=kw.pop("label", "Table 5"),
        keyword=kw.pop("keyword", None),
        tag=kw.pop("tag", None),
        actor_id=actor,
        client=client,
    )


def test_prefilled_message_rules() -> None:
    settings = {"opt_in_keywords": ["START", "JOIN"]}
    assert qr.build_prefilled_message(settings, None, None) == "START"
    assert qr.build_prefilled_message(settings, "join", "T5") == "JOIN T5"
    with pytest.raises(qr.QrValidationError, match="qr_keyword_not_configured"):
        qr.build_prefilled_message(settings, "HELLO", None)
    with pytest.raises(qr.QrValidationError, match="qr_tag_invalid"):
        qr.build_prefilled_message(settings, None, "bad tag!")
    # A keyword the inbound path would ignore (over 64 characters) counts as not configured.
    with pytest.raises(qr.QrConflict):
        qr.build_prefilled_message({"opt_in_keywords": ["S" * 139]}, None, "T5")
    # The longest usable keyword plus the longest tag still fits Meta's 140 characters.
    longest = qr.build_prefilled_message({"opt_in_keywords": ["S" * 64]}, None, "T" * 40)
    assert len(longest) == 105
    unusable: tuple[object, ...] = (None, [], "START")
    for configured in unusable:
        with pytest.raises(qr.QrConflict, match="opt_in_keywords_not_configured"):
            qr.build_prefilled_message({"opt_in_keywords": configured}, None, None)


def test_create_stores_row_and_rejects_duplicate_tag(app: Any, db: Session) -> None:
    connection, account, actor = seed(app, db, "qr-create")
    fake = FakeClient()
    row, result = create(db, account, actor, fake, tag="T5")
    db.commit()
    assert result.success and row is not None
    assert row.prefilled_message == "START T5" and row.code == "ABCDEFGHIJKL01"
    assert row.tenant_id == account.tenant_id and row.connection_id == connection.id
    assert row.created_by == actor
    assert fake.created == [(account.external_id, "START T5")]
    with pytest.raises(qr.QrConflict, match="qr_tag_in_use"):
        create(db, account, actor, fake, label="Dup", tag="t5")
    assert len(fake.created) == 1  # nothing sent to Meta for the rejected duplicate
    with pytest.raises(qr.QrValidationError, match="qr_label_invalid"):
        create(db, account, actor, fake, label="  ")


def test_meta_failure_or_bad_answer_stores_nothing(app: Any, db: Session) -> None:
    _connection, account, actor = seed(app, db, "qr-fail")
    failing: Any = FakeClient(create=WhatsappManagementResult(success=False, error_message="nope"))
    row, result = create(db, account, actor, failing)
    assert row is None and not result.success
    odd = FakeClient(create=WhatsappManagementResult(success=True, data={"code": 5}))
    row, result = create(db, account, actor, odd)
    assert row is None and result.error_message == "Unexpected QR response from Meta"
    assert db.scalar(select(func.count(WhatsappQrCode.id))) == 0


def test_delete_marks_row_and_tolerates_already_gone_on_meta(app: Any, db: Session) -> None:
    _connection, account, actor = seed(app, db, "qr-del")
    maker: Any = FakeClient()
    row, _ = create(db, account, actor, maker, tag="A1")
    assert row is not None
    gone: Any = FakeClient(delete=WhatsappManagementResult(success=False, meta_error_code=803))
    assert qr.delete_qr_code(db, row=row, account=account, access_token="t", client=gone).success
    assert row.deleted_at is not None
    # A deleted code frees its tag.
    row2, _ = create(db, account, actor, maker, label="L2", tag="A1")
    assert row2 is not None
    failing: Any = FakeClient(
        delete=WhatsappManagementResult(success=False, error_message="x", meta_error_code=2)
    )
    result = qr.delete_qr_code(db, row=row2, account=account, access_token="t", client=failing)
    assert not result.success and row2.deleted_at is None


def test_tag_lookup_is_scoped_to_the_connection(app: Any, db: Session) -> None:
    connection, account, actor = seed(app, db, "qr-scope-a")
    other_connection, _other, _ = seed(app, db, "qr-scope-b", phone="100200399")
    create(db, account, actor, FakeClient(), tag="T5")
    db.commit()
    assert qr.tag_is_active(db, account.tenant_id, connection.id, "t5") is True
    assert qr.tag_is_active(db, account.tenant_id, other_connection.id, "t5") is False
    assert qr.tag_is_active(db, other_connection.tenant_id, connection.id, "t5") is False
    assert consent_module.qr_tag_resolver is qr.tag_is_active


# --- Inbound attribution -----------------------------------------------------------------


def _row(db: Session, connection: ChannelConnection) -> WhatsappConsent:
    row = db.scalar(select(WhatsappConsent).where(WhatsappConsent.connection_id == connection.id))
    assert row is not None
    db.refresh(row)
    return row


def _inbound(db: Session, account: MetaChannelAccount, message_id: str, text: str) -> None:
    payload = wa_message(message_id, text=text)
    payload["message"]["timestamp"] = str(int(time.time()) + int(message_id[-1]))
    deliver(db, meta_settings(), account.external_id, payload)


def test_scan_with_issued_tag_grants_consent_with_tag_evidence_and_opens_window(
    app: Any, db: Session
) -> None:
    connection, account, actor = seed(app, db, "qr-scan")
    create(db, account, actor, FakeClient(), tag="T5")
    db.commit()
    _inbound(db, account, "wamid.Q1", "START T5")
    row = _row(db, connection)
    assert row.marketing_consent == "opted_in" and row.consent_source == "inbound_keyword"
    assert row.last_inbound_at is not None  # the 24-hour service window is open
    event = db.scalar(
        select(WhatsappConsentEvent).where(
            WhatsappConsentEvent.consent_id == row.id, WhatsappConsentEvent.event_type == "opt_in"
        )
    )
    assert event is not None and event.source == "inbound_keyword"
    assert event.evidence == {"message_id": "wamid.Q1", "keyword": "start", "qr_tag": "t5"}


def test_unissued_or_deleted_tag_and_garbage_do_not_grant(app: Any, db: Session) -> None:
    connection, account, actor = seed(app, db, "qr-garbage")
    row, _ = create(db, account, actor, FakeClient(), tag="T5")
    assert row is not None
    row.deleted_at = datetime.now(UTC)
    db.commit()
    for index, text in enumerate(("START T5", "START whatever", "hello START T5"), start=1):
        _inbound(db, account, f"wamid.G{index}", text)
    assert _row(db, connection).marketing_consent != "opted_in"
    assert db.scalar(select(func.count(WhatsappConsentEvent.id))) == 0


def test_stop_with_trailing_word_is_not_reinterpreted_and_plain_keyword_still_works(
    app: Any, db: Session
) -> None:
    connection, account, actor = seed(app, db, "qr-stop")
    create(db, account, actor, FakeClient(), tag="T5")
    db.commit()
    _inbound(db, account, "wamid.P1", "START")
    assert _row(db, connection).marketing_consent == "opted_in"
    _inbound(db, account, "wamid.P2", "STOP")
    assert _row(db, connection).marketing_consent == "opted_out"
    _inbound(db, account, "wamid.P3", "STOP T5")
    row = _row(db, connection)
    assert row.marketing_consent == "opted_out"
    kinds = list(
        db.scalars(
            select(WhatsappConsentEvent.event_type)
            .where(WhatsappConsentEvent.consent_id == row.id)
            .order_by(WhatsappConsentEvent.created_at)
        )
    )
    assert kinds == ["opt_in", "opt_out"]
