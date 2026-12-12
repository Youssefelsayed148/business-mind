# Plan: connect channels without a bot

Status: deferred by the owner, 2026-12-12 (test with bots first). Nothing here is built.

## Goal

An organization can connect its Page, Instagram account and WhatsApp number, run
automations and reply from the inbox, without creating a bot.

## Why it fails today

- `channel_connections.bot_id` is `NOT NULL`, and so are `bot_id` on
  `conversations` and `messages`. Channel jobs require it too (`ck_jobs_bot_required`).
- The three native connect callbacks call `_choose_bot`, which returns
  `409 BOT_REQUIRED` when the organization has no bot.
- The inbound job ignores an event whose connection has no bot (`app/channels/inbound.py`).

## Approach (recommended): a hidden placeholder bot

When a channel is connected and no bot exists, create one row in `bots` marked as a
placeholder, and save the connection with `ai_enabled = false`.

With AI off, an incoming message is stored and the conversation is set to
`waiting_human`; nothing is generated or sent (`app/chat/conversations.py`,
`channel_chat_turn`). Comment automations do not depend on the bot's answer.

When the owner later creates a bot, the placeholder is **promoted** to that bot: same
row, so connections, conversations and history need no data moves. AI stays off until
the owner switches it on.

### Steps

1. **Migration 0050** (additive): `bots.kind text NOT NULL DEFAULT 'assistant'`,
   check `kind IN ('assistant', 'placeholder')`, and one live placeholder per tenant
   (partial unique index).
2. **One helper** in `app/bots/service.py`, `ensure_channel_bot(tenant)`: returns the
   chosen bot, or the placeholder, creating it under the tenant lock.
3. **Connect paths**: use the helper in `app/meta/{facebook,instagram,whatsapp}/router.py`
   and set `ai_enabled=false` when it returned the placeholder.
4. **AI switch**: turning AI on for a channel whose bot is a placeholder returns
   `409 BOT_REQUIRED` (the three native routers and `app/channels/router.py`).
5. **Hide the placeholder** wherever bots are counted or listed: `app/quotas/service.py`
   (it must not use the Free plan's one bot), `app/bots/service.py` (list, get),
   `app/assistant/router.py`, `app/platform/router.py`, `app/provisioning/service.py`.
6. **Promote**: creating a bot while a placeholder exists updates that row
   (name, settings, `kind='assistant'`) after the normal quota check.
7. **Web**: on channel screens, show the AI switch as off with "Create a bot to turn on
   automatic replies". The Bots tab keeps its empty "create a bot" state.

### Tests (related only, on a throwaway database)

- Connect each platform with no bot: succeeds, AI off, no visible bot, bot usage 0.
- Inbound message with a placeholder: stored, `waiting_human`, no outbound job, no model call.
- A comment automation runs.
- An agent's reply from the inbox is queued for sending.
- Turning AI on is refused; creating a bot promotes the row and keeps the conversations.
- Tenant A cannot see, choose or promote tenant B's placeholder.

### Frozen Instagram code

No change to receive, dispatch or send. `app/meta/instagram/router.py` changes only in
the connect callback and the settings update. Approval of this plan covers those two
edits and nothing else in Instagram.

### Rollback

Redeploy the previous images. The extra column is harmless to old code; old code would
show a placeholder as an ordinary draft bot.

## Rejected: make `bot_id` optional everywhere

It changes four tables and their composite foreign keys, plus the bot filters in the
inbound, outbound, inbox, health and job code. That reaches the frozen Instagram send
path, and gains nothing the placeholder does not give.

## Related finding: a draft bot can already answer on channels

Channel replies check the connection's AI switch, not the bot's status; only archived
bots are excluded. A draft bot with published knowledge therefore answers incoming
messages. This plan does not change that. If drafts should stay silent, it is a small
separate check in `channel_chat_turn`.
