"""Check the agent's reply before it can reach a customer (design 7.3 layer 8).

Blocked: links to hosts the turn did not see in store/knowledge data, email addresses other
than the customer's own and the bot's support address, phone numbers other than the
customer's own and the bot's support phone, and leftover markup. A blocked reply is replaced
by a safe line and the turn hands over; the staff step log records why (never the text).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.agent.context import AgentContext

MAX_REPLY_CHARS = 1500
_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\"']+", re.I)
_BARE_DOMAIN = re.compile(
    r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|co|me|ly|xyz|ru|cn|info|biz)\b", re.I
)
_EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_MARKUP = re.compile(r"<\s*/?\s*(data|script|iframe|system)\b", re.I)
# 2026-12-20 or 20/12/2026. Without this a date reads as an 8 digit phone number.
_DATE = re.compile(
    r"(?<!\d)(?:(\d{4})([-./])(\d{1,2})\2(\d{1,2})|(\d{1,2})([-./])(\d{1,2})\6(\d{4}))(?!\d)"
)


@dataclass(frozen=True)
class FilterResult:
    ok: bool
    text: str
    reason: str | None = None


def host_of(url: str) -> str | None:
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    return host.lower().rstrip(".") if host else None


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def _mask_date(match: re.Match[str]) -> str:
    year, month, day = match.group(1, 3, 4) if match.group(1) else match.group(8, 7, 5)
    real = 1900 <= int(year) <= 2100 and 1 <= int(month) <= 12 and 1 <= int(day) <= 31
    return " | " if real else match.group(0)


def check_reply(ctx: AgentContext, text: str) -> FilterResult:
    reply = text.strip()
    if not reply:
        return FilterResult(False, "", "empty")
    if len(reply) > MAX_REPLY_CHARS:
        return FilterResult(False, "", "too_long")
    if _MARKUP.search(reply):
        return FilterResult(False, "", "markup")
    config = ctx.bot.config if isinstance(ctx.bot.config, dict) else {}
    support_email = str(config.get("support_email") or "").casefold()
    support_phone = _digits(str(config.get("support_phone") or ""))
    allowed_hosts = set(ctx.allowed_hosts)
    for match in _URL.finditer(reply):
        host = host_of(match.group(0).rstrip(".,;:!?"))
        if host is None or host not in allowed_hosts:
            return FilterResult(False, "", "foreign_link")
    without_urls = _URL.sub(" ", reply)
    for match in _EMAIL.finditer(without_urls):
        email = match.group(0).casefold()
        own = (ctx.verification.email or "").casefold()
        if email not in {own, support_email} - {""}:
            return FilterResult(False, "", "foreign_email")
    without_emails = _EMAIL.sub(" ", without_urls)
    for match in _BARE_DOMAIN.finditer(without_emails):
        if match.group(0).lower() not in allowed_hosts:
            return FilterResult(False, "", "foreign_link")
    for match in _PHONE.finditer(_DATE.sub(_mask_date, without_emails)):
        digits = _digits(match.group(0))
        if len(digits) < 8 or digits in ctx.allowed_numbers:
            continue  # short numbers, or an order/tracking number the store returned
        own = _digits(ctx.verification.phone)
        if digits not in {own, support_phone} - {""}:
            return FilterResult(False, "", "foreign_phone")
    return FilterResult(True, reply)
