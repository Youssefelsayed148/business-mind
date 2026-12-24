"""Overview analytics (P4-05, docs/14 §9, docs/10 Overview tab).

Measured data only: usage_events (widget_open/message/lead/feedback_*) and
the REAL conversations/messages rows. Playground threads never count
(source='playground'). Date range via `from`/`to` (inclusive, ISO dates).
Every query is tenant+bot scoped; no invented numbers.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session as OrmSession

from app.identity.locations import (
    conversation_location_sql,
    conversation_ref_location_sql,
)


def _range_window(from_iso: str | None, to_iso: str | None) -> tuple[datetime, datetime]:
    """Inclusive date window (UTC); defaults to the last 30 days."""
    now = datetime.now(UTC)
    try:
        start = (
            datetime.fromisoformat(from_iso).replace(tzinfo=UTC, hour=0, minute=0, second=0)
            if from_iso
            else (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        )
        end = (
            datetime.fromisoformat(to_iso).replace(tzinfo=UTC, hour=23, minute=59, second=59)
            if to_iso
            else now
        )
    except ValueError as exc:
        raise ValueError("Dates must be ISO format YYYY-MM-DD.") from exc
    if end < start:
        raise ValueError("The end date must not precede the start date.")
    return start, end


def summary(
    db: OrmSession,
    *,
    tenant_id: UUID,
    bot_id: UUID,
    start: datetime,
    end: datetime,
    location_ids: frozenset[UUID] | None = None,
) -> dict[str, Any]:
    """Summary metrics per docs/14 §9 (all measured)."""
    conv_c, params = conversation_location_sql("conversations", location_ids)
    conv_cc, _ = conversation_location_sql("c", location_ids)
    ev_c, _ = conversation_ref_location_sql("usage_events", "conversation_id", location_ids)
    row = (
        db.execute(
            text(
                """
        WITH ev AS (
            SELECT kind, count(*) AS n FROM usage_events
            WHERE tenant_id = CAST(:t AS uuid) AND bot_id = CAST(:b AS uuid)
              AND COALESCE(payload->>'source', '') <> 'playground'
              AND created_at >= :start AND created_at <= :end<<EV>>
            GROUP BY kind
        ),
        convs AS (
            SELECT count(*) AS threads,
                   count(*) FILTER (WHERE mode = 'human' OR status = 'waiting_human') AS handoffs
            FROM conversations
            WHERE tenant_id = CAST(:t AS uuid) AND bot_id = CAST(:b AS uuid)
              AND source <> 'playground' AND NOT automation_only
              AND created_at >= :start AND created_at <= :end<<CONV>>
        ),
        msgs AS (
            SELECT
                count(*) FILTER (WHERE sender_type = 'visitor') AS visitor_turns,
                count(*) FILTER (WHERE sender_type = 'ai') AS ai_turns,
                count(*) FILTER (WHERE sender_type = 'ai' AND needs_human IS TRUE) AS needs_human,
                count(*) FILTER (WHERE sender_type = 'ai' AND can_answer IS FALSE) AS cannot_answer,
                COALESCE(avg(response_ms) FILTER (WHERE sender_type = 'ai'), 0) AS avg_response_ms
            FROM messages
            WHERE tenant_id = CAST(:t AS uuid) AND bot_id = CAST(:b AS uuid)
              AND conversation_id IN (
                  SELECT id FROM conversations
                  WHERE tenant_id = CAST(:t AS uuid) AND bot_id = CAST(:b AS uuid)
                    AND source <> 'playground'<<CONV>>)
              AND created_at >= :start AND created_at <= :end
        )
        SELECT
            msgs.visitor_turns AS messages,
            convs.threads AS conversations,
            (SELECT n FROM ev WHERE kind = 'message') AS counted_messages,
            (SELECT n FROM ev WHERE kind = 'widget_open') AS widget_opens,
            (SELECT n FROM ev WHERE kind = 'lead') AS leads,
            (SELECT n FROM ev WHERE kind = 'feedback_up') AS thumbs_up,
            (SELECT n FROM ev WHERE kind = 'feedback_down') AS thumbs_down,
            msgs.needs_human,
            msgs.cannot_answer,
            msgs.ai_turns,
            convs.handoffs,
            msgs.avg_response_ms
        FROM msgs CROSS JOIN convs
        """.replace("<<EV>>", ev_c).replace("<<CONV>>", conv_c)
            ),
            {"t": str(tenant_id), "b": str(bot_id), "start": start, "end": end, **params},
        )
        .mappings()
        .one()
    )
    messages = int(row["messages"] or 0)
    conversations = int(row["conversations"] or 0)
    widget_opens = int(row["widget_opens"] or 0)
    counted_messages = int(row["counted_messages"] or 0)
    cannot_answer = int(row["cannot_answer"] or 0)
    engagement = round(widget_opens / conversations, 4) if conversations else 0.0
    per_conversation = round(messages / conversations, 2) if conversations else 0.0
    # Distribution buckets of messages per conversation (1,2-3,4-6,7+).
    distribution = {
        "1": 0,
        "2-3": 0,
        "4-6": 0,
        "7+": 0,
    }
    bucket_rows = db.execute(
        text(
            """
            SELECT visitor_count, count(*) FROM (
                SELECT c.id, count(m.id) FILTER (WHERE m.sender_type = 'visitor') AS visitor_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.tenant_id = CAST(:t AS uuid) AND c.bot_id = CAST(:b AS uuid)
                  AND c.source <> 'playground' AND NOT c.automation_only
                  AND c.created_at >= :start AND c.created_at <= :end<<CC>>
                GROUP BY c.id
            ) buckets GROUP BY visitor_count ORDER BY visitor_count
        """.replace("<<CC>>", conv_cc)
        ),
        {"t": str(tenant_id), "b": str(bot_id), "start": start, "end": end, **params},
    ).fetchall()
    for visitor_count, count in bucket_rows:
        visitor_count = int(visitor_count or 0)
        if visitor_count <= 1:
            distribution["1"] += int(count)
        elif visitor_count <= 3:
            distribution["2-3"] += int(count)
        elif visitor_count <= 6:
            distribution["4-6"] += int(count)
        else:
            distribution["7+"] += int(count)
    fallback_rate = (
        round(cannot_answer / int(row["ai_turns"] or 0 or 1), 4) if row["ai_turns"] else 0.0
    )
    return {
        "messages": messages,
        "counted_messages": counted_messages,
        "conversations": conversations,
        "widget_opens": widget_opens,
        "engagement_rate": engagement,
        "avg_messages_per_conversation": per_conversation,
        "message_distribution": distribution,
        "fallback_rate": fallback_rate,
        "cannot_answer": cannot_answer,
        "needs_human": int(row["needs_human"] or 0),
        "handoffs": int(row["handoffs"] or 0),
        "avg_response_ms": int(row["avg_response_ms"] or 0),
        "leads": int(row["leads"] or 0),
        "thumbs_up": int(row["thumbs_up"] or 0),
        "thumbs_down": int(row["thumbs_down"] or 0),
    }


def volume_per_day(
    db: OrmSession,
    *,
    tenant_id: UUID,
    bot_id: UUID,
    start: datetime,
    end: datetime,
    location_ids: frozenset[UUID] | None = None,
) -> list[dict[str, Any]]:
    conv_c, params = conversation_location_sql("conversations", location_ids)
    rows = db.execute(
        text(
            """
        SELECT date_trunc('day', m.created_at)::date AS day,
               count(*) FILTER (WHERE m.sender_type = 'visitor') AS visitor,
               count(*) FILTER (WHERE m.sender_type = 'ai') AS assistant
        FROM messages m
        WHERE m.tenant_id = CAST(:t AS uuid) AND m.bot_id = CAST(:b AS uuid)
          AND m.created_at >= :start AND m.created_at <= :end
          AND m.conversation_id IN (
              SELECT id FROM conversations
              WHERE tenant_id = CAST(:t AS uuid) AND bot_id = CAST(:b AS uuid)
                AND source <> 'playground'<<CONV>>)
        GROUP BY 1 ORDER BY 1
        """.replace("<<CONV>>", conv_c)
        ),
        {"t": str(tenant_id), "b": str(bot_id), "start": start, "end": end, **params},
    ).fetchall()
    return [
        {
            "day": day.isoformat(),
            "visitor": int(visitor),
            "assistant": int(assistant),
        }
        for day, visitor, assistant in rows
    ]


_ARABIC_DIACRITICS = dict.fromkeys(
    [*range(0x064B, 0x0653), 0x0670, 0x0640], None
)  # harakat, dagger alef, tatweel
_ARABIC_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"})
_TRAILING_PUNCTUATION = " \t\r\n?\u061f!\uff01\uff1f.\u3002,\u060c;\u061b:\u2026"
GROUPING_FETCH_LIMIT = 5000


def question_key(value: str) -> str:
    """Grouping key only (never displayed): case, spacing, Arabic variants, trailing marks."""
    folded = value.translate(_ARABIC_DIACRITICS).translate(_ARABIC_LETTERS).casefold()
    return " ".join(folded.split()).rstrip(_TRAILING_PUNCTUATION)


def _grouped(rows: list[tuple[str, int, datetime]]) -> list[dict[str, Any]]:
    """Merge near-duplicates: summed count, newest original text, newest timestamp."""
    groups: dict[str, dict[str, Any]] = {}
    for question, asked, last in rows:
        key = question_key(question) or question.strip()
        group = groups.get(key)
        if group is None:
            groups[key] = {"question": question, "asked": asked, "last": last}
            continue
        group["asked"] += asked
        if last > group["last"]:
            group["question"], group["last"] = question, last
    return list(groups.values())


def top_questions(
    db: OrmSession,
    *,
    tenant_id: UUID,
    bot_id: UUID,
    start: datetime,
    end: datetime,
    limit: int = 10,
    location_ids: frozenset[UUID] | None = None,
) -> list[dict[str, Any]]:
    conv_c, params = conversation_location_sql("conversations", location_ids)
    rows = db.execute(
        text(
            """
        SELECT left(m.text, 120) AS question, count(*) AS asked, max(m.created_at) AS last
        FROM messages m
        WHERE m.tenant_id = CAST(:t AS uuid) AND m.bot_id = CAST(:b AS uuid)
          AND m.sender_type = 'visitor'
          AND m.created_at >= :start AND m.created_at <= :end
          AND m.conversation_id IN (
              SELECT id FROM conversations
              WHERE tenant_id = CAST(:t AS uuid) AND bot_id = CAST(:b AS uuid)
                AND source <> 'playground'<<CONV>>)
        GROUP BY 1 ORDER BY asked DESC, 1 LIMIT :fetch
        """.replace("<<CONV>>", conv_c)
        ),
        {
            "t": str(tenant_id),
            "b": str(bot_id),
            "start": start,
            "end": end,
            "fetch": GROUPING_FETCH_LIMIT,
            **params,
        },
    ).fetchall()
    merged = _grouped([(str(question), int(asked), last) for question, asked, last in rows])
    merged.sort(key=lambda item: (-item["asked"], item["question"]))
    return [{"question": item["question"], "asked": item["asked"]} for item in merged[:limit]]


def unanswered_questions(
    db: OrmSession,
    *,
    tenant_id: UUID,
    bot_id: UUID,
    start: datetime,
    end: datetime,
    limit: int = 50,
    location_ids: frozenset[UUID] | None = None,
) -> list[dict[str, Any]]:
    """Visitor questions the bot could not confirm (can_answer=false AI replies)."""
    ref_c, params = conversation_ref_location_sql("q", "conversation_id", location_ids)
    rows = db.execute(
        text(
            """
        SELECT left(q.text, 160) AS question, count(*) AS asked, max(q.created_at) AS last
        FROM messages q
        JOIN messages a ON a.conversation_id = q.conversation_id
            AND a.sender_type = 'ai'
            AND a.created_at >= q.created_at
            AND a.created_at < q.created_at + INTERVAL '1 minute'
        LEFT JOIN messages c ON c.conversation_id = q.conversation_id
            AND c.created_at > q.created_at
            AND c.created_at <= a.created_at
            AND c.sender_type = 'visitor'
        WHERE q.tenant_id = CAST(:t AS uuid) AND q.bot_id = CAST(:b AS uuid)
          AND q.sender_type = 'visitor'
          AND c.text IS NULL
          AND a.can_answer IS FALSE
          AND q.created_at >= :start AND q.created_at <= :end<<REF>>
        GROUP BY 1 ORDER BY last DESC LIMIT :fetch
        """.replace("<<REF>>", ref_c)
        ),
        {
            "t": str(tenant_id),
            "b": str(bot_id),
            "start": start,
            "end": end,
            "fetch": GROUPING_FETCH_LIMIT,
            **params,
        },
    ).fetchall()
    merged = _grouped([(str(question), int(asked), last) for question, asked, last in rows])
    merged.sort(key=lambda item: item["last"], reverse=True)
    return [
        {"question": item["question"], "asked": item["asked"], "last": item["last"].isoformat()}
        for item in merged[:limit]
    ]


def leads_trend(
    db: OrmSession,
    *,
    tenant_id: UUID,
    bot_id: UUID,
    start: datetime,
    end: datetime,
    location_ids: frozenset[UUID] | None = None,
) -> list[dict[str, Any]]:
    ref_c, params = conversation_ref_location_sql("u", "conversation_id", location_ids)
    rows = db.execute(
        text(
            """
        SELECT date_trunc('day', u.created_at)::date AS day, count(*) AS leads
        FROM usage_events u
        WHERE u.tenant_id = CAST(:t AS uuid) AND u.bot_id = CAST(:b AS uuid)
          AND u.kind = 'lead'
          AND u.created_at >= :start AND u.created_at <= :end<<REF>>
        GROUP BY 1 ORDER BY 1
        """.replace("<<REF>>", ref_c)
        ),
        {"t": str(tenant_id), "b": str(bot_id), "start": start, "end": end, **params},
    ).fetchall()
    return [{"day": day.isoformat(), "leads": int(leads)} for day, leads in rows]


def lead_contacts(
    db: OrmSession,
    *,
    tenant_id: UUID,
    bot_id: UUID,
    start: datetime,
    end: datetime,
    location_ids: frozenset[UUID] | None = None,
) -> list[dict[str, Any]]:
    """Contacts captured as leads inside the window (for the leads tab/CSV)."""
    ref_c, params = conversation_ref_location_sql("u", "conversation_id", location_ids)
    contact_c = "" if location_ids is None else " AND c.location_id = ANY(CAST(:loc_ids AS uuid[]))"
    if location_ids is not None and not location_ids:
        contact_c = " AND false"
    rows = db.execute(
        text(
            """
        SELECT DISTINCT c.id, c.display_name, c.email, c.phone, c.stage, c.created_at,
               (SELECT count(*) FROM conversations cv
                 WHERE cv.tenant_id = CAST(:t AS uuid) AND cv.contact_id = c.id) AS conversations
        FROM contacts c
        JOIN usage_events u ON u.external_key LIKE 'lead:%'
            AND u.tenant_id = CAST(:t AS uuid) AND u.bot_id = CAST(:b AS uuid)
            AND u.created_at >= :start AND u.created_at <= :end<<REF>>
        WHERE c.tenant_id = CAST(:t AS uuid)<<CONTACT>>
        ORDER BY c.created_at DESC
        LIMIT 200
        """.replace("<<REF>>", ref_c).replace("<<CONTACT>>", contact_c)
        ),
        {
            "t": str(tenant_id),
            "b": str(bot_id),
            "start": start,
            "end": end,
            **params,
            **({"loc_ids": sorted(str(i) for i in location_ids)} if location_ids else {}),
        },
    ).fetchall()
    return [
        {
            "contact_id": str(row[0]),
            "display_name": row[1] or "",
            "email": row[2],
            "phone": row[3],
            "stage": row[4],
            "created_at": row[5].isoformat(),
            "conversations": int(row[6]),
        }
        for row in rows
    ]


def conversations_csv(
    db: OrmSession,
    *,
    tenant_id: UUID,
    bot_id: UUID,
    start: datetime,
    end: datetime,
    location_ids: frozenset[UUID] | None = None,
) -> list[dict[str, Any]]:
    """Operator-facing conversation export (docs/14 §9 CSV)."""
    conv_c, params = conversation_location_sql("cv", location_ids)
    rows = db.execute(
        text(
            """
        SELECT cv.id::text, cv.created_at, cv.last_message_at, cv.status, cv.mode,
               cv.channel, COALESCE(c.display_name, ''), (
                   SELECT count(*) FROM messages m WHERE m.conversation_id = cv.id
               ) AS message_count
        FROM conversations cv
        LEFT JOIN contacts c ON c.id = cv.contact_id
        WHERE cv.tenant_id = CAST(:t AS uuid) AND cv.bot_id = CAST(:b AS uuid)
          AND cv.source <> 'playground'
          AND cv.created_at >= :start AND cv.created_at <= :end<<CONV>>
        ORDER BY cv.created_at DESC
        """.replace("<<CONV>>", conv_c)
        ),
        {"t": str(tenant_id), "b": str(bot_id), "start": start, "end": end, **params},
    ).fetchall()
    return [
        {
            "conversation_id": str(row[0]),
            "created_at": row[1].isoformat(),
            "last_message_at": (row[2] or row[1]).isoformat(),
            "status": str(row[3]),
            "mode": str(row[4]),
            "channel": str(row[5]),
            "contact_name": str(row[6]),
            "message_count": int(row[7]),
        }
        for row in rows
    ]
