"""Customer verification (design 7.1). The level lives here, on the server, never in the model.

* L1 by WhatsApp: the sender's WhatsApp id (Meta-verified number, from ``contact_identities``,
  not the editable contact phone) equals a store customer's phone, exact E.164 digits.
* L1 by order match: an order number plus the email or phone ON THAT ORDER, exact match.
  Failures answer one generic "no match" (never whether the order exists).
* L2 by one-time code: 6 digits sent only to the email/phone on the store record, 10 minutes,
  5 tries, valid for 30 minutes in this conversation only. Without a real sender (mailer is
  console today, decision S2) L2 is unavailable and L2 tools hand over.
* Lockout: 5 failed attempts per conversation per hour, 20 per contact per day.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.agent.connectors.base import Customer
from app.agent.context import L0, L1, L2, AgentContext, Verification
from app.db.models import (
    AgentCode,
    AgentVerification,
    AgentVerificationAttempt,
    ContactIdentity,
)

L1_LIFETIME = timedelta(days=30)
L2_LIFETIME = timedelta(minutes=30)
NEGATIVE_CACHE = timedelta(hours=1)
CODE_LIFETIME = timedelta(minutes=10)
CODE_TRIES = 5
FAILS_PER_CONVERSATION_HOUR = 5
FAILS_PER_CONTACT_DAY = 20


def normalize_phone(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    digits = re.sub(r"\D", "", text)
    if text.startswith("00"):
        digits = digits[2:]
    if len(digits) < 8 or len(digits) > 15:
        return None
    return "+" + digits


def normalize_email(value: str | None) -> str | None:
    if not value or "@" not in value:
        return None
    return value.strip().casefold()


# --- sender seam (decision S2) ------------------------------------------------------------

# (ctx, channel, destination, code) -> sent? Default: nothing can be sent (console mailer).
CodeSender = Callable[[AgentContext, str, str, str], bool]


def _no_sender(ctx: AgentContext, channel: str, destination: str, code: str) -> bool:
    return False


code_sender: CodeSender = _no_sender


def sender_available(ctx: AgentContext) -> bool:
    return code_sender is not _no_sender


# --- current level ------------------------------------------------------------------------


def _row(ctx: AgentContext) -> AgentVerification | None:
    return ctx.db.scalar(
        select(AgentVerification).where(
            AgentVerification.tenant_id == ctx.tenant_id,
            AgentVerification.conversation_id == ctx.conversation.id,
        )
    )


def _to_verification(ctx: AgentContext, row: AgentVerification) -> Verification:
    level = row.level
    if level == L2 and (row.l2_until is None or row.l2_until <= ctx.now):
        level = L1
    if level >= L1 and row.expires_at <= ctx.now:
        return Verification()
    out = Verification(level=level, customer_id=row.store_customer_id if level else None)
    if level and ctx.connector is not None and row.store_customer_id:
        # Email/phone on file feed the reply filter only; they are never sent to the model.
        customer = _customer_cached(ctx, row.store_customer_id)
        if customer is not None:
            out.email, out.phone = customer.email, customer.phone
    return out


def _customer_cached(ctx: AgentContext, customer_id: str) -> Customer | None:
    # The interface has no get-by-id; contact details come from the latest order instead.
    assert ctx.connector is not None
    orders = ctx.connector.list_orders(customer_id, limit=1)
    if not orders:
        return None
    return Customer(customer_id, orders[0].email, orders[0].phone)


def _save(
    ctx: AgentContext, *, level: int, method: str, customer_id: str | None, lifetime: timedelta
) -> AgentVerification:
    row = _row(ctx)
    if row is None:
        row = AgentVerification(tenant_id=ctx.tenant_id, conversation_id=ctx.conversation.id)
        ctx.db.add(row)
    row.contact_id = ctx.contact_id
    row.store_customer_id = customer_id
    row.level = level
    row.method = method
    row.verified_at = ctx.now
    row.expires_at = ctx.now + lifetime
    row.l2_until = ctx.now + L2_LIFETIME if level == L2 else None
    ctx.db.flush()
    return row


def _whatsapp_id(ctx: AgentContext) -> str | None:
    if ctx.conversation.channel != "whatsapp" or ctx.contact_id is None:
        return None
    external = ctx.db.scalar(
        select(ContactIdentity.external_id).where(
            ContactIdentity.tenant_id == ctx.tenant_id,
            ContactIdentity.contact_id == ctx.contact_id,
            ContactIdentity.channel == "whatsapp",
        )
    )
    return normalize_phone(external) if external else None


def current(ctx: AgentContext) -> Verification:
    row = _row(ctx)
    if row is not None and row.expires_at > ctx.now:
        return _to_verification(ctx, row) if row.level else Verification()
    # Carry level 1 from the same contact's recent conversation (never level 2).
    if ctx.contact_id is not None:
        previous = ctx.db.scalar(
            select(AgentVerification)
            .where(
                AgentVerification.tenant_id == ctx.tenant_id,
                AgentVerification.contact_id == ctx.contact_id,
                AgentVerification.level >= L1,
                AgentVerification.expires_at > ctx.now,
            )
            .order_by(AgentVerification.verified_at.desc())
        )
        if previous is not None:
            saved = _save(
                ctx,
                level=L1,
                method="carried",
                customer_id=previous.store_customer_id,
                lifetime=previous.expires_at - ctx.now,
            )
            return _to_verification(ctx, saved)
    if ctx.connector is not None:
        phone = _whatsapp_id(ctx)
        if phone is not None:
            customer = ctx.connector.find_customer(phone=phone)
            if customer is not None and normalize_phone(customer.phone) == phone:
                saved = _save(
                    ctx,
                    level=L1,
                    method="whatsapp_phone",
                    customer_id=customer.id,
                    lifetime=L1_LIFETIME,
                )
                return _to_verification(ctx, saved)
            _save(
                ctx, level=L0, method="whatsapp_no_match", customer_id=None, lifetime=NEGATIVE_CACHE
            )
    return Verification()


# --- lockout --------------------------------------------------------------------------------


def locked_out(ctx: AgentContext) -> bool:
    hour = ctx.db.scalar(
        select(func.count())
        .select_from(AgentVerificationAttempt)
        .where(
            AgentVerificationAttempt.conversation_id == ctx.conversation.id,
            AgentVerificationAttempt.success.is_(False),
            AgentVerificationAttempt.created_at > ctx.now - timedelta(hours=1),
        )
    )
    if int(hour or 0) >= FAILS_PER_CONVERSATION_HOUR:
        return True
    if ctx.contact_id is None:
        return False
    day = ctx.db.scalar(
        select(func.count())
        .select_from(AgentVerificationAttempt)
        .where(
            AgentVerificationAttempt.tenant_id == ctx.tenant_id,
            AgentVerificationAttempt.contact_id == ctx.contact_id,
            AgentVerificationAttempt.success.is_(False),
            AgentVerificationAttempt.created_at > ctx.now - timedelta(days=1),
        )
    )
    return int(day or 0) >= FAILS_PER_CONTACT_DAY


def _attempt(ctx: AgentContext, kind: str, success: bool) -> None:
    ctx.db.add(
        AgentVerificationAttempt(
            tenant_id=ctx.tenant_id,
            conversation_id=ctx.conversation.id,
            contact_id=ctx.contact_id,
            kind=kind,
            success=success,
            created_at=ctx.now,
        )
    )
    ctx.db.flush()


# --- order match (L1) -------------------------------------------------------------------------


def verify_by_order(
    ctx: AgentContext, *, order_number: str, email: str | None, phone: str | None
) -> bool:
    """True and level 1 when the order's own email or phone matches exactly."""
    assert ctx.connector is not None
    number = order_number.strip().lstrip("#")
    given_email, given_phone = normalize_email(email), normalize_phone(phone)
    order = (
        ctx.connector.find_order_by_number(number)
        if re.fullmatch(r"[A-Za-z0-9-]{1,30}", number) and (given_email or given_phone)
        else None
    )
    matched = (
        order is not None
        and order.customer_id is not None
        and (
            (given_email is not None and normalize_email(order.email) == given_email)
            or (given_phone is not None and normalize_phone(order.phone) == given_phone)
        )
    )
    _attempt(ctx, "order_match", bool(matched))
    if not matched or order is None or order.customer_id is None:
        return False
    keep_l2 = ctx.verification.level == L2 and ctx.verification.customer_id == order.customer_id
    _save(
        ctx,
        level=L2 if keep_l2 else L1,
        method="order_match",
        customer_id=order.customer_id,
        lifetime=L1_LIFETIME,
    )
    ctx.verification = current(ctx)
    return True


# --- one-time code (L2) -----------------------------------------------------------------------


def _hash(ctx: AgentContext, code_id: str, code: str) -> str:
    return hmac.new(
        ctx.signing_key.encode(), f"agent-otp.v1.{code_id}.{code}".encode(), hashlib.sha256
    ).hexdigest()


def send_code(ctx: AgentContext) -> str:
    """Returns 'sent:email'|'sent:sms'|'unavailable'|'no_contact'. Needs level 1 first."""
    assert ctx.connector is not None and ctx.verification.customer_id is not None
    if not sender_available(ctx):
        return "unavailable"
    customer = _customer_cached(ctx, ctx.verification.customer_id)
    if customer is None:
        return "no_contact"
    channel, destination = (
        ("email", customer.email) if customer.email else ("sms", customer.phone or "")
    )
    if not destination:
        return "no_contact"
    code = f"{secrets.randbelow(1_000_000):06d}"
    row = AgentCode(
        tenant_id=ctx.tenant_id,
        conversation_id=ctx.conversation.id,
        store_customer_id=ctx.verification.customer_id,
        code_hash="pending",
        channel=channel,
        expires_at=ctx.now + CODE_LIFETIME,
        created_at=ctx.now,
    )
    ctx.db.add(row)
    ctx.db.flush()
    row.code_hash = _hash(ctx, str(row.id), code)
    ctx.db.flush()
    if not code_sender(ctx, channel, destination, code):
        row.used_at = ctx.now  # never usable
        ctx.db.flush()
        return "unavailable"
    return f"sent:{channel}"


def check_code(ctx: AgentContext, code: str) -> bool:
    row = ctx.db.scalar(
        select(AgentCode)
        .where(
            AgentCode.tenant_id == ctx.tenant_id,
            AgentCode.conversation_id == ctx.conversation.id,
            AgentCode.used_at.is_(None),
            AgentCode.expires_at > ctx.now,
        )
        .order_by(AgentCode.created_at.desc())
        .with_for_update()
    )
    ok = (
        row is not None
        and row.attempts < CODE_TRIES
        and row.store_customer_id == ctx.verification.customer_id
        and re.fullmatch(r"\d{6}", code.strip()) is not None
        and hmac.compare_digest(row.code_hash, _hash(ctx, str(row.id), code.strip()))
    )
    if row is not None:
        row.attempts += 1
        if ok:
            row.used_at = ctx.now
    _attempt(ctx, "code", bool(ok))
    if not ok or row is None:
        return False
    _save(ctx, level=L2, method="code", customer_id=row.store_customer_id, lifetime=L1_LIFETIME)
    ctx.verification = current(ctx)
    return True


def at_least(ctx: AgentContext, level: int) -> bool:
    return ctx.verification.level >= level


def now_utc(ctx: AgentContext) -> datetime:
    return ctx.now
