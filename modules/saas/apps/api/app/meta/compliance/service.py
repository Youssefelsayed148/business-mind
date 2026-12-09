"""Meta deauthorize / data-deletion handling (D4c, ported from Many `meta_compliance.py`,
`meta_grant_identity.py`).

The only link between a callback and Business Mind data is the provider-verified grant identity
each channel lane saves at connect time (`save_grant`). A callback never infers ownership from a
Page, WABA or Instagram id that happens to equal its subject, and it only acts on grants in the
`app_user` namespace (the namespace a `signed_request.user_id` lives in).

Deauthorize: matching connections lose their tokens and their Meta account turns `disconnected`.
Data deletion: the same revocation at once, then a `meta_compliance_delete` job per tenant removes
the grant (encrypted subject) and the Meta account rows; the request completes when no grant that
existed at callback time is left. Grants re-verified after a callback are a new consent and are
never touched by that old callback (or its replay).
"""

import hashlib
import json
import secrets
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as OrmSession

from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.db.models import ChannelConnection, ChannelCredential, Job, MetaChannelAccount
from app.meta.compliance.models import (
    SUBJECT_NAMESPACES,
    MetaComplianceRequest,
    MetaGrant,
)
from app.meta.compliance.signed_request import (
    PROVIDER_ID,
    InvalidSignedRequest,
    app_secrets,
    verify_signed_request,
)
from app.meta.credentials import encrypt_token
from app.meta.jobs import enqueue_meta_job, register_job

DELETE_JOB = "meta_compliance_delete"
CallbackKind = Literal["deauthorize", "deletion"]
SubjectNamespace = Literal["app_user", "business_system_user", "unresolved"]
_PLATFORM_CHANNEL = {"whatsapp": "whatsapp", "facebook": "messenger", "instagram": "instagram"}
# Only allowlisted provider ids are kept, never raw responses (tokens, profile data).
PROVIDER_CONTEXT_KEYS = frozenset(
    {"waba_id", "phone_id", "profile_id", "user_id", "business_id", "page_id"}
)

__all__ = [
    "DELETE_JOB",
    "InvalidSignedRequest",
    "receive_callback",
    "run_delete_job",
    "save_grant",
    "subject_digest",
]


def _now() -> datetime:
    return datetime.now(UTC)


def _sha256(*parts: str) -> str:
    data = json.dumps(list(parts), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def subject_digest(app_id: str, subject: str) -> str:
    """Domain-separated digest of an app-scoped Meta user id (same scheme as
    `app.channels.erasure.identity_digest`). The raw id is never a lookup key."""
    return _sha256("business-mind-meta-subject-v1", app_id, subject)


def save_grant(
    db: OrmSession,
    *,
    tenant_id: UUID,
    connection_id: UUID,
    platform: str,
    subject: str,
    provider_context: Mapping[str, str] | None = None,
    subject_namespace: SubjectNamespace = "app_user",
    settings: Settings | None = None,
) -> MetaGrant:
    """Record (or replace) the provider-verified identity that granted one connection.

    Channel lanes call this on connect, only with ids taken from Meta's own responses (debug_token
    / OAuth exchange), never from the browser. Use `subject_namespace="app_user"` only when the
    subject is the app-scoped user id Meta will put in `signed_request.user_id`. Caller commits.
    """
    settings = settings or get_settings()
    if platform not in _PLATFORM_CHANNEL:
        raise ValueError("Unsupported Meta platform.")
    if subject_namespace not in SUBJECT_NAMESPACES:
        raise ValueError("Unsupported subject namespace.")
    if not isinstance(subject, str) or not PROVIDER_ID.fullmatch(subject):
        raise ValueError("Invalid provider identity.")
    context = dict(provider_context or {})
    for key, value in context.items():
        if key not in PROVIDER_CONTEXT_KEYS:
            raise ValueError("Unsupported provider context.")
        if not isinstance(value, str) or not PROVIDER_ID.fullmatch(value):
            raise ValueError("Invalid provider context value.")
    connection = db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == tenant_id, ChannelConnection.id == connection_id
        )
    )
    if connection is None:
        raise ValueError("Connection not found in this tenant.")
    if connection.channel != _PLATFORM_CHANNEL[platform]:
        raise ValueError("Connection channel does not match the platform.")
    keys = settings.meta_token_encryption_keys
    app_id = settings.meta_app_id
    now = _now()
    values = {
        "tenant_id": tenant_id,
        "connection_id": connection_id,
        "platform": platform,
        "app_id": app_id,
        "subject_digest": subject_digest(app_id, subject),
        "subject_namespace": subject_namespace,
        "subject_ciphertext": encrypt_token(subject, keys),
        "provider_context_ciphertext": (
            encrypt_token(json.dumps(context, sort_keys=True, separators=(",", ":")), keys)
            if context
            else None
        ),
        "verified_at": now,
    }
    statement = insert(MetaGrant).values(created_at=now, **values)
    db.execute(
        statement.on_conflict_do_update(
            index_elements=["connection_id"],
            set_={key: getattr(statement.excluded, key) for key in values},
            # The connection id is unique across tenants; never move a grant between tenants.
            where=MetaGrant.tenant_id == tenant_id,
        )
    )
    grant = db.scalar(
        select(MetaGrant)
        .where(MetaGrant.tenant_id == tenant_id, MetaGrant.connection_id == connection_id)
        .execution_options(populate_existing=True)
    )
    if grant is None:
        raise ValueError("Connection not found in this tenant.")
    record_audit(
        db,
        action="meta.grant.saved",
        tenant_id=tenant_id,
        actor_user_id=None,
        target_type="channel_connection",
        target_id=str(connection_id),
        metadata={"platform": platform, "subject_namespace": subject_namespace},
    )
    return grant


def _grants_at(
    db: OrmSession, request: MetaComplianceRequest, tenant_id: UUID | None = None
) -> list[MetaGrant]:
    """`app_user` grants for this subject that existed when the callback arrived."""
    query = select(MetaGrant).where(
        MetaGrant.app_id == request.app_id,
        MetaGrant.subject_namespace == "app_user",
        MetaGrant.subject_digest == request.subject_digest,
        MetaGrant.verified_at <= request.created_at,
    )
    if tenant_id is not None:
        query = query.where(MetaGrant.tenant_id == tenant_id)
    return list(db.scalars(query.order_by(MetaGrant.tenant_id, MetaGrant.connection_id)))


def _revoke(db: OrmSession, grant: MetaGrant, kind: str) -> None:
    """Drop the connection's tokens and mark its Meta account disconnected (same tenant only)."""
    accounts = db.scalars(
        select(MetaChannelAccount)
        .where(
            MetaChannelAccount.tenant_id == grant.tenant_id,
            MetaChannelAccount.connection_id == grant.connection_id,
        )
        .with_for_update()
    )
    now = _now()
    for account in accounts:
        if account.status != "disconnected":
            account.status = "disconnected"
            account.updated_at = now
    result = db.execute(
        delete(ChannelCredential).where(
            ChannelCredential.tenant_id == grant.tenant_id,
            ChannelCredential.connection_id == grant.connection_id,
        )
    )
    removed = int(getattr(result, "rowcount", 0) or 0)
    record_audit(
        db,
        action="meta.compliance.revoked",
        tenant_id=grant.tenant_id,
        actor_user_id=None,
        target_type="channel_connection",
        target_id=str(grant.connection_id),
        metadata={"kind": kind, "platform": grant.platform, "credentials_removed": removed},
    )


def receive_callback(
    db: OrmSession, settings: Settings, *, kind: CallbackKind, signed_request: str
) -> MetaComplianceRequest:
    """Verify, record once, revoke known grants and (deletion) queue the per-tenant jobs.

    Raises `InvalidSignedRequest` before any write. A replay of the same signed request returns
    the same row and confirmation code. Caller commits.
    """
    if kind not in ("deauthorize", "deletion"):
        raise ValueError("Unsupported callback kind.")
    subject = verify_signed_request(signed_request, app_secrets(settings.meta_app_secrets))
    app_id = settings.meta_app_id
    digest = subject_digest(app_id, subject)
    # One signed request is one request, whichever endpoint it is replayed to.
    request_digest = _sha256("business-mind-meta-request-v1", app_id, signed_request)
    statement = (
        insert(MetaComplianceRequest)
        .values(
            request_digest=request_digest,
            app_id=app_id,
            subject_digest=digest,
            kind=kind,
            confirmation_code=secrets.token_urlsafe(32),
            status="received",
            created_at=_now(),
        )
        .on_conflict_do_nothing(index_elements=["request_digest"])
        .returning(MetaComplianceRequest.id)
    )
    inserted = db.execute(statement).scalar_one_or_none()
    request = db.scalar(
        select(MetaComplianceRequest)
        .where(MetaComplianceRequest.request_digest == request_digest)
        .with_for_update()
    )
    if request is None:  # pragma: no cover - the insert above guarantees the row
        raise RuntimeError("Compliance request was not recorded.")
    if inserted is None:
        return request
    record_audit(
        db,
        action="meta.compliance.received",
        tenant_id=None,
        actor_user_id=None,
        target_type="meta_compliance_request",
        target_id=str(request.id),
        metadata={"kind": kind},
    )
    grants = _grants_at(db, request)
    for grant in grants:
        _revoke(db, grant, kind)
    if kind == "deletion" and grants:
        for tenant_id in sorted({grant.tenant_id for grant in grants}, key=str):
            enqueue_meta_job(
                db,
                tenant_id=tenant_id,
                job_type=DELETE_JOB,
                payload={"compliance_request_id": str(request.id)},
                settings=settings,
            )
    else:
        # Deauthorize is complete once revoked; a deletion with no grant holds no data here.
        request.status = "completed"
        request.completed_at = _now()
    db.flush()
    return request


def run_delete_job(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Remove this tenant's data for the subject: credentials, Meta accounts, the grant."""
    try:
        request_id = UUID(str((job.payload or {}).get("compliance_request_id")))
    except ValueError:
        return "Invalid compliance job payload."
    request = db.scalar(
        select(MetaComplianceRequest)
        .where(MetaComplianceRequest.id == request_id)
        .with_for_update()
    )
    if request is None or request.kind != "deletion" or request.status == "completed":
        return None
    grants = _grants_at(db, request, job.tenant_id)
    accounts_removed = 0
    for grant in grants:
        _revoke(db, grant, "deletion")
        result = db.execute(
            delete(MetaChannelAccount).where(
                MetaChannelAccount.tenant_id == grant.tenant_id,
                MetaChannelAccount.connection_id == grant.connection_id,
            )
        )
        accounts_removed += int(getattr(result, "rowcount", 0) or 0)
        db.delete(grant)
    db.flush()
    record_audit(
        db,
        action="meta.compliance.deleted",
        tenant_id=job.tenant_id,
        actor_user_id=None,
        target_type="meta_compliance_request",
        target_id=str(request.id),
        metadata={"grants_removed": len(grants), "accounts_removed": accounts_removed},
    )
    if not _grants_at(db, request):
        request.status = "completed"
        request.completed_at = _now()
    db.flush()
    return None


register_job(DELETE_JOB, run_delete_job)
