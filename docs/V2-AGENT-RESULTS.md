# Business Mind v2 agent: what was built (phases 1-6)

Branch `claude/bold-davinci-skll6l`, draft PR #128. Design: `docs/V2-AGENT-DESIGN.md` (approved by the owner 2026-12-20, together with "use the recommended defaults" for every open decision).
Everything is behind `AGENT_ENABLED` (default off). Off = today's behaviour everywhere and every agent route answers 404.
No real Meta, OpenAI, Shopify or mail call was made. No staging or production server was touched. The five frozen Instagram files are unchanged (`scripts/check_instagram_frozen.py`: OK).

## 1. What exists now

| Phase | Built | Where |
|---|---|---|
| 1 Core, shadow | Bounded planner loop (one JSON step per model call, at most 4 tool steps and 6 model calls, one repair), deterministic policy engine, tool registry, refs (O1/P1/T1/R1 per conversation), signed tokens and 4-digit confirm codes, data sanitizer (`<data>` wrapper that cannot be closed or spoofed), reply filter (foreign links, emails, phones, markup), action ledger table, turn log. Shadow hook in `run_ai_turn`: the customer gets today's answer and the agent's draft is stored for staff only, inside a savepoint. | `app/agent/{loop,policy,steps,prompts,refs,signing,sanitize,reply_filter,hook,context}.py`, migration `0054_agent_core` |
| 2 Store and reads | Shopify Admin GraphQL connector and a signed custom-store connector (HMAC, SSRF guard that pins the checked IP, no redirects, 5 s, 256 KB), credentials encrypted with `AGENT_STORE_ENCRYPTION_KEYS`, store settings API with a test button. Verification levels: WhatsApp sender number, order number plus the order's own email/phone, one-time codes only to contact details on file, lockouts, level-1 carry-over. Tools `search_products`, `get_product`, `find_my_orders`, `get_order`, `verify_customer`, `send_verification_code`, `check_verification_code`. Contract for custom systems. | `app/agent/connectors/*`, `store.py`, `store_router.py`, `verification.py`, `tools/{products,orders,identity}.py`, migrations `0055_agent_store`, `0057_agent_verification`, `docs/V2-CUSTOM-STORE-CONTRACT.md` |
| 3 Tickets, live | Tickets with per-tenant numbers, notes, staff API. Tools `create_ticket`, `get_ticket`, `add_ticket_note`. Live mode (supervised and autonomous): the agent answers and the Q&A brain becomes its knowledge tool; an agent handover always reaches the human queue; agent replies keep store links on channels. | `app/agent/tickets/*`, `tools/tickets.py`, `hook.live_reply`, `chat/conversations.py`, `inbox/handoff.py`, migration `0056_agent_tickets` |
| 4 Orders | `place_order` (draft order and the store's own checkout link), `cancel_order` and `change_address` (level 2). Proposals with server-written summaries, `YES 1234` confirmation that never passes through the model, exactly-once execution with the ledger key, unknown-outcome re-read, business limits (value, items, orders per day, cancel window), supervised staff approve/reject. | `ledger.py`, `messages.py`, `tools/changes.py`, `router.py` |
| 5 Refund requests | `request_refund`: re-reads the order for the verified customer, only paid orders, one open request per order, creates a refund request and a ticket, hands over. Staff decision records approve/reject only. No money moves anywhere. | `tools/refunds.py`, `tickets/service.py`, `tickets/router.py` |
| 6 Hardening | Erasure cascades (tickets, notes, refund requests, verifications, refs, turns, actions go with the contact or conversation), per-conversation turn limit, production needs store keys, stats endpoint, injection cases against the write tools. | `test_agent_hardening.py` |
| UI | Staff pages: see section 4 (built by a helper, merged separately). | `modules/saas/apps/web/app/app/[tenant]/agent/` |

## 2. Tests (throwaway local Postgres, `APP_ENV=test`, base `TEST_DATABASE_URL=postgresql://bm:…@127.0.0.1:5432/v2agent`)

`pytest -q tests/test_agent_*.py` → 243 passed before phase 6; the phase 6 file and the files touched by it were then run: `test_agent_live.py test_agent_tickets.py test_agent_hardening.py` → 57 passed. Collected per file: core 39, injection 40, orders 26, live 29, tickets 16, refunds 11, shopify 25, custom store 42, store API 15, hardening 12 (255 in all).
Existing suites run once because `run_ai_turn` changed: `test_channel_turn.py` (with the phase 1 hook) → passed, inside a 49-passed run. The full suite was not run (owner instruction).
ruff and strict mypy clean on `app/agent`, the touched models, migrations and the new tests.
Known failure that predates this work: `tests/test_identity_migrations.py::test_single_head_chains_on_previous_head` expects head `0040_onboarding_state` (it does on `main` at `c4eb361` too; head there is `0053`).

## 3. Changes from the design, decided during the build

1. All phases are on one branch and one draft PR (#128), not one branch per phase: the session may only push to its assigned branch.
2. `place_order` needs no verification (design said L1). A draft order plus the store's checkout moves no money and the checkout collects payment and identity; it is linked to the store customer when one is verified. Abuse is bounded by orders per contact per day (default 3), max items (20) and max value.
3. `request_refund` records the request at once and hands over (no confirm code): it changes nothing in the store.
4. Confirmation is the text `YES 1234` on every channel (buttons were not built; widget buttons are a later UI item).
5. Refund decisions use the `org.settings` permission for now (owner decision, see section 5).
6. Tickets are deleted with their contact or conversation (privacy first) instead of keeping an anonymous ticket.
7. Shopify `orderCancel` is always sent with `refund: false`: cancelling never refunds.

## 4. Not verified

- No real model has run the agent (scripted fake models only). Prompt quality, language handling and how often a real model hands over are unknown until the owner-approved real-model eval run.
- Shopify GraphQL field names were written without a live store. A free development store must be used to check them before any tenant connects Shopify.
- The custom-store contract has not been implemented by any real client system.
- Level 2 codes have no sender (mailer is `console`; decision S2), so cancel and address change always hand over in practice.
- Widget streaming path: live mode was tested through the channel turn and directly; the website streaming endpoint shares `run_ai_turn` but was not exercised with the agent on.
- Phones, real staging walk, load test of the turn deadline.

## 5. Owner tasks before any tenant turns it on

1. Choose the production model and its cost limits (S3); run the real-model eval on staging with the fake store (owner present).
2. Create a Shopify development store and check the connector against it (S1).
3. Decide the mail/SMS sender for codes (S2) or accept that L2 changes go to a person.
4. Decide who may approve refund requests (today: owners and admins).
5. Set `AGENT_SIGNING_KEY` (≥ 32 chars) and `AGENT_STORE_ENCRYPTION_KEYS` (Fernet keys) on staging, typed by the owner.
6. Roll out per tenant: shadow → supervised → autonomous (`docs/V2-AGENT-RUNBOOK.md`).
