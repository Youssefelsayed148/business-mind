"""Client routes: WhatsApp contacts and consent, templates, QR codes and the opt-in link (D2b).

Ported from Many `routes_whatsapp_outreach.py` (those parts), tenant-scoped with Business
Mind roles: like Many, every route needs Admin, reads included (contact lists carry phone
numbers); contacts, QR codes and the opt-in link use `campaigns.run`, templates
`templates.manage` (app/core/permissions.py `_WA_OUTREACH_ROUTES`). Every route answers a
plain 404 while META_NATIVE_ENABLED is off (before authentication). Another tenant's ids
answer 404. Tokens are never returned or logged; phone numbers are logged masked only.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import Select, or_, select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import rate_limit
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import ChannelConnection, MetaChannelAccount
from app.identity.locations import location_filter
from app.meta.credentials import CredentialMissing, read_credential
from app.meta.graph import WhatsappManagementClient, mask_wa_id
from app.meta.whatsapp import client as graph_client
from app.meta.whatsapp.models import WhatsappConsent, WhatsappConsentEvent
from app.meta.whatsapp_outreach import (
    consent_service,
    opt_in,
    qr_service,
    template_send,
    template_service,
)
from app.meta.whatsapp_outreach.models import WhatsappQrCode, WhatsappTemplate

logger = logging.getLogger(__name__)


def require_meta_native(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.meta_native_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["meta-whatsapp-outreach"], dependencies=[Depends(require_meta_native)])
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
PREFIX = "/api/v1/tenants/{tenant_id}/meta/whatsapp"
MUTATIONS_PER_MINUTE = 30
TEST_SEND_DAILY_LIMIT = 20  # Many WHATSAPP_TEST_SEND_DAILY_LIMIT, per organization per day
NOT_FOUND = "Resource not found."


# --- Output models ------------------------------------------------------------------------


class ContactOut(BaseModel):
    id: UUID
    account_id: UUID
    wa_id: str
    display_name: str | None
    marketing_consent: str
    consent_source: str | None
    consent_at: datetime | None
    opted_out_at: datetime | None
    created_at: datetime


class ContactListOut(BaseModel):
    items: list[ContactOut]
    next_cursor: str | None


class ConsentEventOut(BaseModel):
    id: UUID
    event_type: str
    source: str
    evidence: dict[str, Any]
    actor_user_id: UUID | None
    created_at: datetime


class ContactDetailOut(ContactOut):
    consent_history: list[ConsentEventOut]


class ImportOut(BaseModel):
    imported: int
    created: int
    deduplicated: int
    invalid: int


class TemplateOut(BaseModel):
    id: UUID
    account_id: UUID
    name: str
    language: str
    category: str
    status: str
    components: list[dict[str, Any]]
    meta_template_id: str | None
    rejection_reason: str | None
    quality_score: str | None
    last_synced_at: datetime | None
    created_at: datetime


class TemplateListOut(BaseModel):
    items: list[TemplateOut]


class SyncOut(BaseModel):
    created: int
    updated: int


class DeletedOut(BaseModel):
    status: Literal["deleted"] = "deleted"
    id: UUID


class PreviewOut(BaseModel):
    components: list[dict[str, Any]]


class TestSendOut(BaseModel):
    accepted: bool
    reason_code: str | None
    provider_message_id: str | None


class QrOut(BaseModel):
    id: UUID
    code: str
    label: str
    tag: str | None
    prefilled_message: str
    deep_link_url: str
    created_at: datetime


class QrListOut(BaseModel):
    items: list[QrOut]


class QrImageOut(BaseModel):
    format: str
    qr_image_url: str


class OptInLinkOut(BaseModel):
    url: str
    expires_at: datetime
    rotated: bool
    older_links_revoked: bool


# --- Input models -------------------------------------------------------------------------


class ProofIn(BaseModel):
    proof: str = Field(min_length=1, max_length=4000)


class TemplateCreateIn(BaseModel):
    account_id: UUID
    name: str = Field(min_length=1, max_length=512)
    language: str = Field(min_length=2, max_length=16)
    category: str = Field(min_length=1, max_length=20)
    components: list[dict[str, Any]] = Field(default_factory=list, max_length=10)


class TemplatePatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=512)
    language: str | None = Field(default=None, min_length=2, max_length=16)
    category: str | None = Field(default=None, min_length=1, max_length=20)
    components: list[dict[str, Any]] | None = Field(default=None, max_length=10)


class VariablesIn(BaseModel):
    variables: list[str | int | float] | dict[str, str | int | float] = Field(default_factory=list)


class TestSendIn(VariablesIn):
    contact_id: UUID


class QrCreateIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    tag: str | None = Field(default=None, max_length=40)
    keyword: str | None = Field(default=None, max_length=64)


class OptInLinkIn(BaseModel):
    rotate: bool = False


# --- Helpers ------------------------------------------------------------------------------


def _limit(context: TenantContext, action: str) -> None:
    count, _ = rate_limit(
        context.db,
        key=f"meta-whatsapp-outreach:{action}:{context.user.id}",
        limit=MUTATIONS_PER_MINUTE,
        window_seconds=60,
    )
    if count > MUTATIONS_PER_MINUTE:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Too many changes. Please wait a moment.")


def _invalid(code: str) -> ApiError:
    return ApiError(422, code.upper(), code.replace("_", " ").capitalize() + ".")


def _conflict(code: str, message: str | None = None) -> ApiError:
    return ApiError(409, code.upper(), message or code.replace("_", " ").capitalize() + ".")


def _in_scope(context: TenantContext, connection_id: Any) -> Any:
    """The caller's locations: a connection outside them reads as not found."""
    return connection_id.in_(
        select(ChannelConnection.id).where(
            ChannelConnection.tenant_id == context.tenant_id,
            location_filter(ChannelConnection.location_id, context.location_ids),
        )
    )


def _account_query() -> Select[tuple[MetaChannelAccount, ChannelConnection]]:
    return select(MetaChannelAccount, ChannelConnection).join(
        ChannelConnection,
        (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
        & (ChannelConnection.id == MetaChannelAccount.connection_id),
    )


def _account(
    context: TenantContext, account_id: UUID, *, lock: bool = False
) -> tuple[MetaChannelAccount, ChannelConnection]:
    statement = _account_query().where(
        MetaChannelAccount.tenant_id == context.tenant_id,
        location_filter(ChannelConnection.location_id, context.location_ids),
        MetaChannelAccount.id == account_id,
        MetaChannelAccount.platform == "whatsapp",
    )
    if lock:
        statement = statement.with_for_update(of=MetaChannelAccount)
    row = context.db.execute(statement).one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND", NOT_FOUND)
    return cast(tuple[MetaChannelAccount, ChannelConnection], tuple(row))


def _account_for_connection(
    context: TenantContext, connection_id: UUID
) -> tuple[MetaChannelAccount, ChannelConnection]:
    row = context.db.execute(
        _account_query().where(
            MetaChannelAccount.tenant_id == context.tenant_id,
            location_filter(ChannelConnection.location_id, context.location_ids),
            MetaChannelAccount.connection_id == connection_id,
            MetaChannelAccount.platform == "whatsapp",
        )
    ).one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND", NOT_FOUND)
    return cast(tuple[MetaChannelAccount, ChannelConnection], tuple(row))


def _contact(
    context: TenantContext, contact_id: UUID, *, lock: bool = False
) -> tuple[WhatsappConsent, MetaChannelAccount]:
    statement = (
        select(WhatsappConsent, MetaChannelAccount)
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == WhatsappConsent.tenant_id)
            & (MetaChannelAccount.connection_id == WhatsappConsent.connection_id),
        )
        .where(
            WhatsappConsent.tenant_id == context.tenant_id,
            _in_scope(context, WhatsappConsent.connection_id),
            WhatsappConsent.id == contact_id,
            MetaChannelAccount.platform == "whatsapp",
        )
    )
    if lock:
        statement = statement.with_for_update(of=WhatsappConsent)
    row = context.db.execute(statement).one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND", NOT_FOUND)
    return cast(tuple[WhatsappConsent, MetaChannelAccount], tuple(row))


def _template(context: TenantContext, template_id: UUID, *, lock: bool = False) -> WhatsappTemplate:
    statement = select(WhatsappTemplate).where(
        WhatsappTemplate.tenant_id == context.tenant_id,
        WhatsappTemplate.id == template_id,
        _in_scope(context, WhatsappTemplate.connection_id),
    )
    if lock:
        statement = statement.with_for_update()
    template = context.db.scalar(statement)
    if template is None:
        raise ApiError(404, "NOT_FOUND", NOT_FOUND)
    return template


def _token(context: TenantContext, settings: Settings, account: MetaChannelAccount) -> str:
    try:
        return read_credential(
            context.db,
            tenant_id=context.tenant_id,
            connection_id=account.connection_id,
            kind="access_token",
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        raise ApiError(
            409, "WHATSAPP_TOKEN_UNAVAILABLE", "The WhatsApp access token is unavailable."
        ) from None


def _meta_failed(message: str) -> ApiError:
    return ApiError(502, "META_REQUEST_FAILED", message)


def _audit(
    context: TenantContext, action: str, target_type: str, target_id: UUID, **meta: Any
) -> None:
    record_audit(
        context.db,
        action=f"meta_whatsapp_outreach.{action}",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type=target_type,
        target_id=str(target_id),
        metadata=meta,
    )


def _contact_out(row: WhatsappConsent, account_id: UUID) -> ContactOut:
    return ContactOut(
        id=row.id,
        account_id=account_id,
        wa_id=row.wa_id,
        display_name=row.display_name,
        marketing_consent=row.marketing_consent,
        consent_source=row.consent_source,
        consent_at=row.consent_at,
        opted_out_at=row.opted_out_at,
        created_at=row.created_at,
    )


def _template_out(row: WhatsappTemplate, account_id: UUID) -> TemplateOut:
    return TemplateOut(
        id=row.id,
        account_id=account_id,
        name=row.name,
        language=row.language,
        category=row.category,
        status=row.status,
        components=list(row.components or []),
        meta_template_id=row.meta_template_id,
        rejection_reason=row.rejection_reason,
        quality_score=row.quality_score,
        last_synced_at=row.last_synced_at,
        created_at=row.created_at,
    )


def _qr_out(row: WhatsappQrCode) -> QrOut:
    return QrOut(
        id=row.id,
        code=row.code,
        label=row.label,
        tag=row.tag,
        prefilled_message=row.prefilled_message,
        deep_link_url=row.deep_link_url,
        created_at=row.created_at,
    )


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# --- Contacts and consent -----------------------------------------------------------------


@router.get(PREFIX + "/contacts", response_model=ContactListOut)
def list_whatsapp_contacts(
    context: TenantContextDep,
    account_id: UUID | None = None,
    consent: Literal["unknown", "opted_in", "opted_out"] | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    cursor: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ContactListOut:
    statement = (
        select(WhatsappConsent, MetaChannelAccount.id)
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == WhatsappConsent.tenant_id)
            & (MetaChannelAccount.connection_id == WhatsappConsent.connection_id),
        )
        .where(
            WhatsappConsent.tenant_id == context.tenant_id,
            _in_scope(context, WhatsappConsent.connection_id),
            MetaChannelAccount.platform == "whatsapp",
        )
    )
    if account_id is not None:
        account, _ = _account(context, account_id)
        statement = statement.where(WhatsappConsent.connection_id == account.connection_id)
    if consent:
        statement = statement.where(WhatsappConsent.marketing_consent == consent)
    if search and search.strip():
        pattern = _like(search.strip())
        statement = statement.where(
            or_(
                WhatsappConsent.wa_id.ilike(pattern, escape="\\"),
                WhatsappConsent.display_name.ilike(pattern, escape="\\"),
            )
        )
    if cursor is not None:
        statement = statement.where(WhatsappConsent.id > cursor)
    rows = context.db.execute(statement.order_by(WhatsappConsent.id).limit(limit + 1)).all()
    items = [_contact_out(row, acc_id) for row, acc_id in rows[:limit]]
    next_cursor = str(rows[limit - 1][0].id) if len(rows) > limit else None
    return ContactListOut(items=items, next_cursor=next_cursor)


@router.get(PREFIX + "/contacts/{contact_id}", response_model=ContactDetailOut)
def get_whatsapp_contact(contact_id: UUID, context: TenantContextDep) -> ContactDetailOut:
    row, account = _contact(context, contact_id)
    events = context.db.scalars(
        select(WhatsappConsentEvent)
        .where(
            WhatsappConsentEvent.tenant_id == context.tenant_id,
            WhatsappConsentEvent.consent_id == row.id,
        )
        .order_by(WhatsappConsentEvent.created_at.desc(), WhatsappConsentEvent.id)
    ).all()
    return ContactDetailOut(
        **_contact_out(row, account.id).model_dump(),
        consent_history=[
            ConsentEventOut(
                id=event.id,
                event_type=event.event_type,
                source=event.source,
                evidence=dict(event.evidence or {}),
                actor_user_id=event.actor_user_id,
                created_at=event.created_at,
            )
            for event in events
        ],
    )


@router.post(
    PREFIX + "/contacts/import", response_model=ImportOut, status_code=status.HTTP_201_CREATED
)
def import_whatsapp_contacts(
    context: TenantContextDep,
    _csrf: CsrfOk,
    account_id: Annotated[UUID, Form()],
    attestation: Annotated[str, Form(min_length=1, max_length=1000)],
    file: Annotated[UploadFile, File()],
) -> ImportOut:
    _limit(context, "import")
    _, connection = _account(context, account_id)
    data = file.file.read(consent_service.MAX_IMPORT_BYTES + 1)
    try:
        result = consent_service.import_contacts(
            context.db,
            connection=connection,
            csv_data=data,
            filename=file.filename or "contacts.csv",
            actor_user_id=context.user.id,
            attestation_text=attestation,
        )
    except consent_service.ConsentValidationError as exc:
        context.db.rollback()
        raise _invalid(str(exc)) from None
    _audit(
        context,
        "contacts_imported",
        "channel_connection",
        connection.id,
        imported=result.imported,
        created=result.created,
        invalid=result.invalid,
    )
    context.db.commit()
    return ImportOut(**result.__dict__)


def _change_consent(
    context: TenantContext, contact_id: UUID, payload: ProofIn, action: str
) -> ContactOut:
    _limit(context, action)
    row, account = _contact(context, contact_id, lock=True)
    evidence = {"proof": payload.proof.strip()}
    try:
        if action == "grant":
            consent_service.grant(
                context.db, row=row, actor_user_id=context.user.id, evidence=evidence
            )
        else:
            consent_service.revoke(
                context.db, row=row, actor_user_id=context.user.id, evidence=evidence
            )
    except consent_service.ConsentValidationError as exc:
        context.db.rollback()
        raise _invalid(str(exc)) from None
    _audit(context, f"consent_{action}", "whatsapp_consent", row.id, wa_id=mask_wa_id(row.wa_id))
    context.db.commit()
    context.db.refresh(row)
    return _contact_out(row, account.id)


@router.post(PREFIX + "/contacts/{contact_id}/grant", response_model=ContactOut)
def grant_whatsapp_contact(
    contact_id: UUID, payload: ProofIn, context: TenantContextDep, _csrf: CsrfOk
) -> ContactOut:
    return _change_consent(context, contact_id, payload, "grant")


@router.post(PREFIX + "/contacts/{contact_id}/revoke", response_model=ContactOut)
def revoke_whatsapp_contact(
    contact_id: UUID, payload: ProofIn, context: TenantContextDep, _csrf: CsrfOk
) -> ContactOut:
    return _change_consent(context, contact_id, payload, "revoke")


# --- Templates ----------------------------------------------------------------------------


@router.get(PREFIX + "/templates", response_model=TemplateListOut)
def list_whatsapp_templates(
    context: TenantContextDep,
    account_id: UUID | None = None,
    template_status: Annotated[str | None, Query(max_length=20)] = None,
) -> TemplateListOut:
    statement = (
        select(WhatsappTemplate, MetaChannelAccount.id)
        .join(
            MetaChannelAccount,
            (MetaChannelAccount.tenant_id == WhatsappTemplate.tenant_id)
            & (MetaChannelAccount.connection_id == WhatsappTemplate.connection_id),
        )
        .where(
            WhatsappTemplate.tenant_id == context.tenant_id,
            _in_scope(context, WhatsappTemplate.connection_id),
            MetaChannelAccount.platform == "whatsapp",
        )
    )
    if account_id is not None:
        account, _ = _account(context, account_id)
        statement = statement.where(WhatsappTemplate.connection_id == account.connection_id)
    if template_status:
        statement = statement.where(WhatsappTemplate.status == template_status)
    else:
        statement = statement.where(WhatsappTemplate.status != "deleted")
    rows = context.db.execute(
        statement.order_by(WhatsappTemplate.created_at.desc(), WhatsappTemplate.id)
    ).all()
    return TemplateListOut(items=[_template_out(row, acc_id) for row, acc_id in rows])


@router.post(PREFIX + "/templates", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
def create_whatsapp_template(
    payload: TemplateCreateIn, context: TenantContextDep, _csrf: CsrfOk
) -> TemplateOut:
    _limit(context, "template")
    account, _ = _account(context, payload.account_id)
    category = payload.category.lower()
    existing = context.db.scalar(
        select(WhatsappTemplate)
        .where(
            WhatsappTemplate.tenant_id == context.tenant_id,
            WhatsappTemplate.connection_id == account.connection_id,
            WhatsappTemplate.name == payload.name,
            WhatsappTemplate.language == payload.language,
        )
        .with_for_update()
    )
    try:
        if existing is not None and existing.status == "deleted":
            # A deleted name may be drafted again (Meta allows it after deletion).
            template_service.validate_template(
                payload.name, payload.language, category, payload.components
            )
            existing.category = category
            existing.components = payload.components
            existing.status = "draft"
            existing.meta_template_id = None
            existing.rejection_reason = None
            existing.quality_score = None
            template = existing
        elif existing is not None:
            raise _conflict("template_name_taken", "A template with this name exists.")
        else:
            template = template_service.create_draft(
                context.db,
                account=account,
                name=payload.name,
                language=payload.language,
                category=category,
                components=payload.components,
            )
    except template_service.TemplateValidationError as exc:
        context.db.rollback()
        raise _invalid(str(exc)) from None
    except IntegrityError:
        context.db.rollback()
        raise _conflict("template_name_taken", "A template with this name exists.") from None
    context.db.flush()
    _audit(context, "template_created", "whatsapp_template", template.id, name=template.name)
    context.db.commit()
    context.db.refresh(template)
    return _template_out(template, account.id)


@router.get(PREFIX + "/templates/{template_id}", response_model=TemplateOut)
def get_whatsapp_template(template_id: UUID, context: TenantContextDep) -> TemplateOut:
    template = _template(context, template_id)
    account, _ = _account_for_connection(context, template.connection_id)
    return _template_out(template, account.id)


@router.patch(PREFIX + "/templates/{template_id}", response_model=TemplateOut)
def update_whatsapp_template(
    template_id: UUID, payload: TemplatePatchIn, context: TenantContextDep, _csrf: CsrfOk
) -> TemplateOut:
    _limit(context, "template")
    template = _template(context, template_id, lock=True)
    account, _ = _account_for_connection(context, template.connection_id)
    if template.status not in template_service.EDITABLE_STATUSES:
        raise _conflict("template_not_editable")
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    name = changes.get("name", template.name)
    language = changes.get("language", template.language)
    category = str(changes.get("category", template.category)).lower()
    components = changes.get("components", template.components)
    try:
        template_service.validate_template(name, language, category, components)
    except template_service.TemplateValidationError as exc:
        raise _invalid(str(exc)) from None
    template.name, template.language, template.category = name, language, category
    template.components = components
    template.status = "draft"
    try:
        context.db.flush()
    except IntegrityError:
        context.db.rollback()
        raise _conflict("template_name_taken", "A template with this name exists.") from None
    _audit(context, "template_updated", "whatsapp_template", template.id, fields=sorted(changes))
    context.db.commit()
    context.db.refresh(template)
    return _template_out(template, account.id)


@router.delete(PREFIX + "/templates/{template_id}", response_model=DeletedOut)
def delete_whatsapp_template(
    template_id: UUID, context: TenantContextDep, _csrf: CsrfOk, settings: CurrentSettings
) -> DeletedOut:
    _limit(context, "template")
    template = _template(context, template_id, lock=True)
    account, _ = _account_for_connection(context, template.connection_id)
    if template.status == "deleted":
        return DeletedOut(id=template.id)
    if template_service.template_in_use(context.db, template):
        raise _conflict("template_in_use_by_active_campaign")
    if template.status in template_service.EDITABLE_STATUSES and template.meta_template_id is None:
        template.status = "deleted"
    else:
        token = _token(context, settings, account)
        config = graph_client.graph_config(settings)
        try:
            with graph_client.graph_transport(config) as transport:
                result = template_service.delete_template_by_name(
                    context.db,
                    account=account,
                    template=template,
                    access_token=token,
                    client=WhatsappManagementClient(transport),
                )
        except template_service.TemplateInUseError as exc:
            raise _conflict(str(exc)) from None
        if not result.success:
            context.db.rollback()
            raise _meta_failed("Meta could not delete the template.")
    _audit(context, "template_deleted", "whatsapp_template", template.id, name=template.name)
    context.db.commit()
    return DeletedOut(id=template.id)


@router.post(PREFIX + "/templates/{template_id}/submit", response_model=TemplateOut)
def submit_whatsapp_template(
    template_id: UUID, context: TenantContextDep, _csrf: CsrfOk, settings: CurrentSettings
) -> TemplateOut:
    _limit(context, "template")
    template = _template(context, template_id, lock=True)
    account, _ = _account_for_connection(context, template.connection_id)
    if template.status not in template_service.EDITABLE_STATUSES:
        raise _conflict("template_not_submittable")
    token = _token(context, settings, account)
    config = graph_client.graph_config(settings)
    try:
        with graph_client.graph_transport(config) as transport:
            result = template_service.submit(
                context.db,
                template=template,
                account=account,
                access_token=token,
                client=WhatsappManagementClient(transport),
            )
    except template_service.TemplateValidationError as exc:
        raise _invalid(str(exc)) from None
    if not result.success:
        context.db.rollback()
        raise _meta_failed("Meta did not accept the template.")
    _audit(context, "template_submitted", "whatsapp_template", template.id, name=template.name)
    context.db.commit()
    context.db.refresh(template)
    return _template_out(template, account.id)


@router.post(
    PREFIX + "/accounts/{account_id}/templates/sync",
    response_model=SyncOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def sync_whatsapp_templates(
    account_id: UUID, context: TenantContextDep, _csrf: CsrfOk, settings: CurrentSettings
) -> SyncOut:
    _limit(context, "template_sync")
    account, _ = _account(context, account_id, lock=True)
    token = _token(context, settings, account)
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        result = template_service.sync_templates(
            context.db,
            account=account,
            access_token=token,
            client=WhatsappManagementClient(transport),
        )
    if not result.success:
        context.db.rollback()
        raise _meta_failed("Templates could not be loaded from Meta.")
    _audit(
        context,
        "templates_synced",
        "meta_channel_account",
        account.id,
        created=result.created,
        updated=result.updated,
    )
    context.db.commit()
    return SyncOut(created=result.created, updated=result.updated)


@router.post(PREFIX + "/templates/{template_id}/preview", response_model=PreviewOut)
def preview_whatsapp_template(
    template_id: UUID, payload: VariablesIn, context: TenantContextDep, _csrf: CsrfOk
) -> PreviewOut:
    template = _template(context, template_id)
    try:
        components = template_service.render_template_components(template, payload.variables)
    except template_service.TemplateValidationError as exc:
        raise _invalid(str(exc)) from None
    return PreviewOut(components=components)


@router.post(PREFIX + "/templates/{template_id}/test-send", response_model=TestSendOut)
def test_send_whatsapp_template(
    template_id: UUID,
    payload: TestSendIn,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> TestSendOut:
    """One template to one contact with a manual, proven grant. Capped per organization
    per day (counted before any check, so refused attempts count too)."""
    today = datetime.now(UTC).date().isoformat()
    count, _ = rate_limit(
        context.db,
        key=f"meta-whatsapp:test-send:{context.tenant_id}:{today}",
        limit=TEST_SEND_DAILY_LIMIT,
        window_seconds=86_400,
    )
    context.db.commit()
    if count > TEST_SEND_DAILY_LIMIT:
        raise ApiError(429, "TEST_SEND_DAILY_LIMIT", "The daily test-send limit is reached.")
    template = _template(context, template_id)
    row, _ = _contact(context, payload.contact_id)
    account, connection = _account_for_connection(context, template.connection_id)
    if not template_send.has_manual_proof(context.db, row):
        raise _conflict(
            "manual_consent_proof_required",
            "Test sends need a manual grant with a proof note for this contact.",
        )
    decision = template_send.evaluate_send(row, template, account, connection)
    if not decision.allowed:
        raise _conflict(decision.reason_code or "send_refused")
    try:
        components = template_service.render_template_components(template, payload.variables)
    except template_service.TemplateValidationError as exc:
        raise _invalid(str(exc)) from None
    token = _token(context, settings, account)
    result = template_send.send_test_template(
        settings,
        account=account,
        access_token=token,
        row=row,
        template=template,
        components=components,
    )
    _audit(
        context,
        "template_test_sent" if result.accepted else "template_test_failed",
        "whatsapp_template",
        template.id,
        wa_id=mask_wa_id(row.wa_id),
        reason_code=result.reason_code,
    )
    context.db.commit()
    return TestSendOut(
        accepted=result.accepted,
        reason_code=result.reason_code,
        provider_message_id=result.provider_message_id,
    )


# --- QR codes -----------------------------------------------------------------------------


def _qr(context: TenantContext, account: MetaChannelAccount, qr_id: UUID) -> WhatsappQrCode:
    row = context.db.scalar(
        select(WhatsappQrCode).where(
            WhatsappQrCode.tenant_id == context.tenant_id,
            WhatsappQrCode.connection_id == account.connection_id,
            WhatsappQrCode.id == qr_id,
            WhatsappQrCode.deleted_at.is_(None),
        )
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", NOT_FOUND)
    return row


@router.get(PREFIX + "/accounts/{account_id}/qr-codes", response_model=QrListOut)
def list_whatsapp_qr_codes(account_id: UUID, context: TenantContextDep) -> QrListOut:
    account, _ = _account(context, account_id)
    rows = context.db.scalars(
        select(WhatsappQrCode)
        .where(
            WhatsappQrCode.tenant_id == context.tenant_id,
            WhatsappQrCode.connection_id == account.connection_id,
            WhatsappQrCode.deleted_at.is_(None),
        )
        .order_by(WhatsappQrCode.created_at.desc(), WhatsappQrCode.id)
    ).all()
    return QrListOut(items=[_qr_out(row) for row in rows])


@router.post(
    PREFIX + "/accounts/{account_id}/qr-codes",
    response_model=QrOut,
    status_code=status.HTTP_201_CREATED,
)
def create_whatsapp_qr_code(
    account_id: UUID,
    payload: QrCreateIn,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> QrOut:
    _limit(context, "qr")
    account, _ = _account(context, account_id, lock=True)
    token = _token(context, settings, account)
    config = graph_client.graph_config(settings)
    try:
        with graph_client.graph_transport(config) as transport:
            row, result = qr_service.create_qr_code(
                context.db,
                account=account,
                access_token=token,
                label=payload.label,
                keyword=payload.keyword,
                tag=payload.tag,
                actor_id=context.user.id,
                client=WhatsappManagementClient(transport),
            )
    except qr_service.QrValidationError as exc:
        raise _invalid(str(exc)) from None
    except qr_service.QrConflict as exc:
        raise _conflict(str(exc)) from None
    if row is None:
        context.db.rollback()
        raise _meta_failed("Meta could not create the QR code.")
    _audit(context, "qr_code_created", "whatsapp_qr_code", row.id, tag=row.tag)
    context.db.commit()
    context.db.refresh(row)
    return _qr_out(row)


@router.get(PREFIX + "/accounts/{account_id}/qr-codes/{qr_id}/image", response_model=QrImageOut)
def whatsapp_qr_code_image(
    account_id: UUID,
    qr_id: UUID,
    context: TenantContextDep,
    settings: CurrentSettings,
    format: Annotated[Literal["SVG", "PNG"], Query()] = "SVG",
) -> QrImageOut:
    """A Meta-hosted image link (JSON), never image bytes."""
    account, _ = _account(context, account_id)
    row = _qr(context, account, qr_id)
    token = _token(context, settings, account)
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        result = WhatsappManagementClient(transport).get_qr_code(
            token, account.external_id, row.code, image_format=format
        )
    if not result.success:
        raise _meta_failed("Meta could not return the QR image.")
    items = result.data.get("data") if isinstance(result.data, dict) else None
    first = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
    url = first.get("qr_image_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise _meta_failed("Meta returned no QR image.")
    return QrImageOut(format=format, qr_image_url=url)


@router.delete(PREFIX + "/accounts/{account_id}/qr-codes/{qr_id}", response_model=DeletedOut)
def delete_whatsapp_qr_code(
    account_id: UUID,
    qr_id: UUID,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
) -> DeletedOut:
    _limit(context, "qr")
    account, _ = _account(context, account_id)
    row = _qr(context, account, qr_id)
    token = _token(context, settings, account)
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        result = qr_service.delete_qr_code(
            context.db,
            row=row,
            account=account,
            access_token=token,
            client=WhatsappManagementClient(transport),
        )
    if not result.success:
        context.db.rollback()
        raise _meta_failed("Meta could not delete the QR code.")
    _audit(context, "qr_code_deleted", "whatsapp_qr_code", row.id)
    context.db.commit()
    return DeletedOut(id=row.id)


# --- Public opt-in link -------------------------------------------------------------------


@router.post(PREFIX + "/accounts/{account_id}/opt-in-link", response_model=OptInLinkOut)
def whatsapp_opt_in_link(
    account_id: UUID,
    context: TenantContextDep,
    _csrf: CsrfOk,
    settings: CurrentSettings,
    payload: OptInLinkIn | None = None,
) -> OptInLinkOut:
    rotate = bool(payload and payload.rotate)
    _limit(context, "opt_in_link")
    account, _ = _account(context, account_id, lock=True)
    current = dict(account.settings or {})
    if not qr_service.configured_opt_in_keywords(current):
        raise _conflict(
            "opt_in_keyword_required",
            "Configure at least one opt-in keyword before using the public opt-in link.",
        )
    updated = opt_in.ensure_salt(current, rotate=rotate)
    if updated is not current:
        account.settings = updated
        account.updated_at = datetime.now(UTC)
    try:
        token, expires_at = opt_in.issue(
            settings,
            tenant_id=context.tenant_id,
            account_id=account.id,
            salt=str(updated["opt_in_link_salt"]),
        )
    except opt_in.OptInLinkUnavailable:
        context.db.rollback()
        raise ApiError(
            503, "OPT_IN_LINK_UNAVAILABLE", "The opt-in link cannot be created right now."
        ) from None
    _audit(context, "opt_in_link_issued", "meta_channel_account", account.id, rotated=rotate)
    context.db.commit()
    return OptInLinkOut(
        url=f"{settings.public_base_url.rstrip('/')}/opt-in/{token}",
        expires_at=expires_at,
        rotated=rotate,
        older_links_revoked=rotate,
    )
