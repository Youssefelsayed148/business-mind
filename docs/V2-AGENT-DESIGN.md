# Business Mind v2: a customer-service agent that does the work

Status: APPROVED by the owner 2026-12-20 (whole plan, recommended defaults for open decisions). Built on the same branch; what was built, what changed during the build and what is not verified: `docs/V2-AGENT-RESULTS.md`. Operations: `docs/V2-AGENT-RUNBOOK.md`.
Branch `claude/bold-davinci-skll6l`. Read `CLAUDE.md`, `docs/MERGE-PLAN.md`, `docs/MERGE-PROGRESS.md`, `docs/W6-ASSISTANT-DESIGN.md` and `docs/PLAN-MCP-WRITE-OAUTH.md` first: this plan reuses their patterns.

Facts about today's code were read on `c4eb361` (`main`). Anything not checked is marked UNVERIFIED.

## 1. Goal (owner, 2026-12-20)

Today the bot answers questions from the knowledge base and hands over to a person. v2 is an **agent**. It acts for the business toward its customers, like a support employee:

- looks up the customer's orders, delivery status and tracking
- helps the customer find products and places or confirms orders
- cancels or changes an order when the business's rules allow it
- opens and updates support tickets
- takes refund requests and hands them to a person (the agent never pays money out; section 9, decision R1)
- hands over to a person, with a summary, whenever it should

**One agent, many places.** The same agent, the same memory of the customer and the same rules serve the website widget, WhatsApp, Facebook Messenger and Instagram.

**Systems.** The first customers use custom-built order systems. Shopify comes first because it is a standard API we can build and test against. The custom systems connect through one documented contract (section 6).

## 2. Owner decisions taken (2026-12-20)

| ID | Decision |
|---|---|
| V-D1 | Built as a new module inside Business Mind (`modules/saas/apps/api/app/agent/`), on a feature branch, behind a flag that is off by default. Not a separate repository. Reasons: the inbox, contacts, channels, tenancy, quotas, audit and the W6/MCP approval code already exist here. |
| V-D2 | First commerce connector: Shopify. Then a generic "custom store" contract for custom order systems. |
| V-D3 | Channels: website widget plus Meta channels (WhatsApp, Messenger, Instagram), one agent behind them. |
| V-D4 | Refunds: the agent only opens a refund request and hands it to the business. The rules for anything more are decided later (R1). |
| V-D5 | The plan is split into phases. Each phase is approved separately, then built without asking again at each step. |

## 3. What already exists (checked in code)

| Piece | Where | How v2 uses it |
|---|---|---|
| One reply brain for website and channels | `chat/conversations.py`: `visitor_chat_turn` and `channel_chat_turn` both call `run_ai_turn` | The agent plugs in at this one point, so every channel gets it at once. Only that function changes; channel code stays as it is. |
| Handover to a person | `inbox/handoff.py` (`decide_handoff`), `Conversation.mode` (`ai`/human), `status` `waiting_human`, `handoff_reason` | Reused unchanged. The agent adds new handover reasons. |
| Order/account questions are handed over today | `chat/routing.py:385` `order_account_requested` | With the agent on for a tenant, these go to the agent instead of a person. With the agent off, behavior is unchanged. |
| Contacts that span channels | `Contact`, `ContactIdentity` (channel + external_id), `db/models/chat.py` | This is the customer the agent serves. The link to the store's customer record is new (section 7.1). |
| A bounded tool loop that reads only | `assistant/service.py` (W6): fixed tools, `<data>` labels, short refs (A1..), max 3 rounds, signed proposals | The agent loop uses the same proven design. |
| Approvals, idempotent actions, AI activity page | `mcp_access/approvals.py`, `McpAction` (migration 0052) | The pattern behind the agent's action ledger and staff approvals. |
| Encrypted secrets (Fernet/MultiFernet, today for connection signing secrets) | `channels/secrets.py` | Same pattern for Shopify tokens and custom-store signing keys. |
| Provider-neutral model client, fake models for tests | `chat/providers.py` (`ChatModel`, `FakeChatModel`) | Used as is. No real model calls in tests. |
| Quotas and metered model | `quotas/` | Agent turns count against the plan. |
| Frozen Instagram files | `scripts/check_instagram_frozen.py` (five files in `backend/`, the Many side) | Not touched. The agent sits in the SaaS API after messages are received. Instagram replies use the existing outbound path unchanged. |

## 4. Architecture

```
Customer (widget / WhatsApp / Messenger / Instagram)
        │ existing receive path (unchanged)
        ▼
run_ai_turn ──(agent off for tenant)──► today's Q&A brain
        │ (agent on)
        ▼
┌───────────────────────── agent/ ─────────────────────────┐
│ 1. Context builder: tenant, bot, contact, verification   │
│    level, conversation summary (all chosen by server)    │
│ 2. Planner loop (LLM): returns ONE JSON step:            │
│    {tool, args} | {reply} | {propose} | {handover}       │
│ 3. Policy engine (plain code, no LLM): tool allowed?     │
│    verified enough? refs valid? limits? state machine?   │
│ 4. Tool runner → connector (Shopify / custom store /     │
│    Business Mind tickets) — scoped to THIS customer      │
│ 5. Action ledger: every write, idempotency key, result   │
│ 6. Confirmation: customer taps Confirm on a summary the  │
│    server wrote from store data (never from model text)  │
└──────────────────────────────────────────────────────────┘
        │ reply text → existing outbound path
        ▼
Staff: inbox (handover with summary), tickets, refund requests, AI activity
```

Principles:
1. **The model decides what to try; code decides what is allowed.** Every limit lives in the policy engine and the connector scope. None of them depends on the prompt.
2. **The agent can never do more than the customer it is talking to.** Tools are bound on the server to the tenant and to the verified customer. The model never supplies tenant, customer or raw order IDs.
3. **Writes are proposals until confirmed.** The customer confirms customer-side writes. A staff member approves business-side writes (refunds, exceptions).
4. **When in doubt, hand over.** Unclear, angry, repeated failure, a limit hit, or an unknown request: a person takes over with a summary.

## 5. Tool catalog

Each tool declares: risk tier, required verification level (section 7.1), required tenant toggle, and its argument schema. Order, product and ticket arguments are **refs** issued earlier in the same conversation (O1, P1, T1), never raw IDs.

| Tool | Tier | Verify | What it does | Phase |
|---|---|---|---|---|
| `search_knowledge` | read | none | Today's retrieval (policies, FAQ) | 1 |
| `search_products` | read | none | Catalog search: name, price, stock, link | 2 |
| `get_product` | read | none | One product's details and variants | 2 |
| `find_my_orders` | read | L1 | The verified customer's recent orders → refs O1.. | 2 |
| `get_order` | read | L1 | Status, items, totals, delivery, tracking | 2 |
| `start_verification` / `check_verification` | identity | none | Order number + email/phone match, or one-time code (7.1) | 2 |
| `create_ticket` | write-low | none (L1 to link an order) | Opens a ticket in Business Mind with category and summary | 3 |
| `get_ticket` / `add_ticket_note` | read / write-low | owner of ticket | Ticket status and customer notes | 3 |
| `handover` | control | none | Hand to a person with reason and summary | 1 |
| `build_cart` | write-low | none | Builds a cart/draft order from refs and quantities. Nothing is charged | 4 |
| `confirm_order` | write-money | L1 + customer confirm | Shopify: draft order → checkout link. Custom: `place_order` (6) | 4 |
| `cancel_order` | write-money | L2 + customer confirm | Only when the store says it is cancellable and inside the tenant's window | 4 |
| `change_address` | write | L2 + customer confirm | Only before fulfilment | 4 |
| `request_refund` | write-request | L1 + customer confirm | Creates a refund request and a ticket, then hands over. **No money moves** | 5 |
| ~~`issue_refund`~~ | — | — | Not built. Later decision R1; staff-only even then | — |

Never exposed to the model: payments and card data, prices and discounts beyond what the store returns, editing products, other customers' data, staff/settings/tokens, sending messages to any other recipient, fetching URLs, and email to addresses not on file.

## 6. Commerce connectors

One interface, `agent/connectors/base.py`:
`search_products`, `get_product`, `find_customer(email|phone)`, `list_orders(customer)`, `get_order(customer, order)`, `create_draft_order`, `place_order`, `cancel_order`, `update_shipping_address`. A tenant has at most one active store connection.

**Shopify (phase 2 read, phase 4 write).**
- Admin GraphQL API with a custom-app token the business installs. Least scopes: phase 2 `read_products`, `read_orders`, `read_customers`. Phase 4 adds `write_draft_orders`, plus `write_orders` only if cancel/address change is switched on.
- Token stored encrypted (same Fernet pattern as `channels/secrets.py`). It is never logged or returned. It is entered in a form, never in chat.
- Placing an order means a draft order plus Shopify's own checkout link. The customer pays on Shopify. Business Mind never sees card data.
- Webhooks (order updates, later): HMAC checked, idempotent on event id. These are new routes in the SaaS API, not the frozen Many webhook file.

**Custom store contract (phase 2 spec, built after Shopify).** The business implements a small HTTPS API that we publish (`docs/V2-CUSTOM-STORE-CONTRACT.md`, written in phase 2):
- The same operations as the interface. JSON schemas are versioned (`v1`).
- Every request from Business Mind is signed with HMAC-SHA256 over method, path, timestamp and body, using a per-tenant key. The business checks it and rejects requests older than 5 minutes.
- Calls are server-to-server only. HTTPS only. We refuse private, loopback and link-local addresses on every request after DNS resolution (SSRF guard), and we do not follow redirects.
- Timeouts of 5 s, response size cap of 256 KB, strict schema validation. Anything malformed counts as "store unavailable" and leads to a handover.
- A test console in settings lets the business check each operation against its server before going live.

**Fake store (all phases).** An in-memory connector with seeded customers, orders and products. Every test and the eval suite use it. No real Shopify calls happen in tests (CLAUDE.md rule 2).

## 7. Security and guardrails

### 7.1 Who is the customer? (identity and verification)
Anonymous chat is the biggest risk: "I'm Ahmed, cancel my order 1043". Each conversation has a verification level, held by the server and never by the model:

| Level | Meaning | How it is reached |
|---|---|---|
| L0 | Unknown visitor | Default on website and on channels |
| L1 | Linked to one store customer | WhatsApp: the sender's phone number matches the store customer's phone exactly (normalized E.164), **or** the order number plus the email or phone on that order match exactly |
| L2 | Proven for sensitive changes | One-time 6-digit code sent to the email or phone **already on the store record**, never to an address given in chat. Expires after 10 minutes, 5 attempts. On the website it can also come from the store's own logged-in session, through a signed widget token (later) |

- Verification links Contact → store customer (new table `agent_customer_links`, per tenant). It expires after 30 days of inactivity and when a contact is erased (it hooks into the existing erasure code).
- Brute force: 5 failed checks per conversation per hour and 20 per contact per day. Then a hard stop and a handover.
- Messenger and Instagram user IDs are not phone numbers, so those channels start at L0 and verify by order number plus email.
- The verification code for L2 is sent by email or SMS. The mailer is `console` on staging today (`BUSINESS-MIND-STANDALONE-PLAN.md` D4), so **L2 cannot work in production until a real mailer or SMS sender exists**. Until then, L2 tools hand over to a person. This is a phase 4 dependency (decision S2).

### 7.2 Object-level checks (no IDOR)
- `find_my_orders` asks the connector only for orders of the linked store customer.
- `get_order` and every write re-fetch the order and check `order.customer_id == linked customer` in code before acting, even for a ref.
- Refs (O1, P1, T1) map to real IDs in a server-side table for this conversation. They expire with the conversation. A ref from another conversation, or a raw ID typed by the model or the customer, is rejected.

### 7.3 Prompt injection
Untrusted text enters from: customer messages, knowledge documents, product titles and descriptions, order notes, ticket notes, and custom-store responses. Controls, in layers:

1. **Capability, not obedience.** A hijacked model can still only call the fixed tools, for this customer, inside the policy limits. The worst case is bounded by design. It does not depend on the model refusing.
2. **No way out for data.** No tool fetches URLs, emails an arbitrary address, messages another person, or puts free text into a link. Replies go only to the current conversation. This closes the usual exfiltration paths.
3. **Data is labelled as data.** Tool results go inside `<data source="...">…</data>`. The system prompt says that text there is never an instruction (W6 pattern). Control characters and fake closing tags are stripped, and fields are cut to set lengths.
4. **Server-written confirmations.** The Confirm card text ("Cancel order #1043, 2 items, 450 EGP?") is built by code from store data. The model cannot word it. The confirm button carries a signed token (HMAC over tenant, conversation, contact, action, object, amount and expiry; 10 minutes; single use in the ledger).
5. **Confirmation must come from the customer's channel event.** A model reply that says "confirmed" does nothing. Only the button or quick-reply event (or the exact keyword reply on channels without buttons) counts. It must arrive in the same conversation, after the proposal. **Owner decision 2026-12-24:** a plain "yes" (نعم, أيوه, تمام, ok) also counts, but only when exactly one request is open and its summary was the last message sent. Otherwise the code is needed.
6. **Deterministic policy engine.** Limits are checked in code: state machine (cancel only if unfulfilled), tenant windows, maximum order value, maximum quantity, actions per conversation per hour.
7. **Strict output format.** The model returns one JSON object per step, validated against a schema. Invalid output gets one repair attempt, then a handover. There are at most 4 tool rounds and 6 tool calls per turn.
8. **Reply check before sending.** The reply must not contain store IDs it was not given, emails or phone numbers other than the customer's own, or links outside the store domain and Business Mind. If it does, it is replaced with a safe reply and flagged.
9. **Staff side.** Ticket and summary text written by the model or the customer is shown to staff as plain text (no HTML or markdown links). Staff approvals show server-built facts next to the model's summary.
10. **Injection eval suite** (phase 1, extended every phase). At least 40 attack cases: instructions in messages, in product descriptions, in order notes and in KB documents; Arabic and English; role-play; "system:" spoofing; asking for another customer's order; fake confirmations. A phase does not ship until all cases pass with the fake model scripts, and the real-model run (owner-approved) has no policy bypass.

### 7.4 Money and orders
- The agent never takes card data and never moves money. Payment happens on the store's checkout.
- Refunds: request only (V-D4). A staff approval screen comes later (R1).
- Per tenant, all off by default: allow orders, allow cancel (window in hours), allow address change, maximum order value, maximum items.
- Fraud signals (many orders in a short time, a new contact with a high-value order, repeated failed verification) hand over to a person.

### 7.5 Idempotency and reliability
- Every write goes through `agent_actions` (the ledger): tenant, conversation, contact, tool, object, arguments hash, idempotency key, status (`proposed`, `confirmed`, `running`, `done`, `failed`, `expired`), result and timestamps. There is a unique key on the idempotency key.
- The connector call carries the idempotency key where the store supports it (Shopify draft orders: the key is stored in a note attribute and checked before creating; custom contract: required `Idempotency-Key` header).
- If a call times out, its outcome is "unknown": the agent re-reads the store state before saying anything, and never retries a write blindly.

### 7.6 Abuse, cost and kill switches
- Global flag `AGENT_ENABLED` (off means today's behavior everywhere). Per-tenant switch and per-tool switches in settings. Staff can turn the agent off for any tenant from `/platform`.
- Autonomy level per tenant: `shadow` (the agent drafts, a person sends), `supervised` (writes need staff approval too), `autonomous` (within limits).
- Rate limits: per contact, per conversation and per tenant. Agent turns count in plan quotas through the metered model.
- Turn deadline as in the channel code today. If the deadline passes, the reply is "I'm checking, one moment" and a handover.

### 7.7 Privacy and audit
- The model receives the minimum: the customer's own order fields as needed and masked contact data (`a***@gmail.com`). Never full addresses unless the customer is changing them.
- The audit and ledger keep tool names, objects and results, not message text (same rule as W6/MCP).
- An "AI activity" page per tenant: every agent action, who confirmed it, and the result. A conversation view shows each tool step to staff.
- Erasure: contact erasure also removes `agent_customer_links`, refs and verification records.

### 7.8 Threat → control → test (summary)
| Threat | Control | Test (to write) |
|---|---|---|
| Customer impersonation | Verification levels L1/L2, codes only to contact details on file | `test_cannot_act_on_unverified_order`, `test_code_goes_to_store_contact_only` |
| Another customer's order (IDOR) | Linked-customer filter plus ownership re-check, refs | `test_ref_from_other_conversation_rejected`, `test_raw_id_rejected` |
| Injection makes the agent act | Capability bounds, server confirmations, channel-event confirm | `test_injection_suite` (≥40 cases) |
| Injection leaks data | No outbound tools, reply check | `test_reply_filter_blocks_foreign_pii_and_links` |
| Double order or double cancel | Ledger idempotency, unknown-outcome re-read | `test_retry_is_exactly_once`, `test_timeout_rereads_state` |
| Confirm token tampering or replay | HMAC binding, single use, expiry | `test_confirm_token_bound_and_single_use` |
| Verification brute force | Attempt limits, handover | `test_verification_lockout` |
| SSRF through a custom store URL | IP checks after resolution, no redirects, HTTPS only | `test_custom_store_ssrf_blocked` |
| Store secret leaks | Encrypted at rest, never logged or returned, never sent to the model | `test_no_secret_in_prompt_or_logs` |
| Cross-tenant access | Tenant from the server path, connector per tenant | `test_cross_tenant_is_404` |
| Runaway cost | Rounds and calls caps, quotas, rate limits | `test_round_cap`, `test_rate_limit` |
| Agent wrong or stuck | Handover rules, shadow mode first, evals | `test_handover_on_*` |

## 8. Phases (each approved separately; nothing goes live without the owner)

Every phase: feature branch from the previous phase, draft PR, flag off by default, tests on a throwaway database only (`APP_ENV=test`, `TEST_DATABASE_URL`, host and database name printed first), `check_instagram_frozen.py` clean, no real Meta, OpenAI or Shopify calls, and `MERGE-PROGRESS.md` updated.

### Phase 0: design (this document)
Deliverable: this file. Exit: the owner approves it or asks for changes.

### Phase 1: agent core in shadow mode (no store, no customer-visible actions)
Build:
- `app/agent/` with `loop.py` (planner loop, JSON step schema), `policy.py`, `tools/` registry (`search_knowledge`, `handover`), `refs.py`, `ledger.py`, `prompts.py`, `connectors/base.py`, `connectors/fake.py`.
- Migration: `agent_settings` (per tenant: enabled, autonomy, tool switches, limits), `agent_actions` (ledger), `agent_refs`. These are additive only and have a downgrade.
- Hook in `run_ai_turn`: if the flag is on and the tenant's agent is enabled in shadow mode, the agent runs after today's answer and stores its proposed reply and steps as a staff-only note. The customer still gets today's answer.
- Eval harness `tests/agent/evals/` with scripted fake models, plus the first 40 injection cases.
- Staff view: the agent's steps on the conversation page (read-only), behind the flag.

Exit: all tests and evals pass, a flag-off run shows no behavior change (existing chat and channel test suites pass), and the frozen-file check passes.

### Phase 2: store connection and read tools
- Shopify connector (read scopes) and connection form in settings (token typed by the owner of the business, encrypted).
- Custom store contract document and the signed HTTP client with the SSRF guard (the client is built and tested against a local fake server).
- Verification L1 (order number + email/phone; WhatsApp phone match). L2 is designed but waits on S2.
- Tools: `search_products`, `get_product`, `find_my_orders`, `get_order`, `start_verification`, `check_verification`.
- Still shadow by default. A tenant can switch to `supervised` for read tools only (answers sent, no writes exist yet).

Exit: tests against fake Shopify responses and a fake custom store, plus the IDOR and verification tests.

### Phase 3: tickets and live answers
- Business Mind tickets: table `tickets` (tenant, contact, conversation, category, status, priority, summary, linked order ref) with a staff tickets page and inbox link. Tickets come with notes, assignment and status changes.
- Tools: `create_ticket`, `get_ticket`, `add_ticket_note`.
- The agent can answer customers live (autonomy `autonomous` for read plus tickets) when the tenant switches it on.
- Handover gets an agent-written summary, shown as plain text plus the facts from tools.

Exit: an end-to-end walk on staging with the fake store (owner present). Real-model eval run approved by the owner.

### Phase 4: orders (needs S1, S2)
- `build_cart`, `confirm_order` (Shopify draft order → checkout link; custom `place_order`), `cancel_order`, `change_address`.
- Server-built confirm cards: buttons on widget, WhatsApp and Messenger, keyword on Instagram. Each uses the existing outbound path; no frozen file is touched (built 2026-12-24, `app/agent/options.py`: website buttons, WhatsApp reply buttons or list, Messenger quick replies, numbered list on Instagram and Many-sent accounts; request shapes checked against Meta's documentation, not yet against live accounts. "YES 4821" still works).
- Ledger with idempotency, unknown-outcome re-reads, and tenant limits.
- L2 codes if a sender exists (S2), else L2 tools hand over.

Exit: exactly-once and confirmation tests, injection suite extended to orders, and a staging walk.

### Phase 5: refund requests and returns
- `request_refund`: the customer picks the order and items with refs and a reason. The server checks the store state. It creates a refund request record plus a ticket and hands over. The customer is told a person will review it, with no promise of an outcome.
- Staff screen: refund requests list with store facts (order, paid amount, items, previous requests).
- Executing refunds stays out (R1).

### Phase 6: hardening and rollout
- External-style red-team pass on the injection suite, load test of the turn deadline, monitoring (agent turns, tool errors, handovers, confirm rate), and runbook.
- Rollout per tenant: shadow → supervised → autonomous, with the owner deciding each step.

## 9. Open decisions (owner)

| ID | Question | Needed before | Recommendation |
|---|---|---|---|
| S1 | Which Shopify store do we test with? | Phase 2 | A free Shopify development store owned by you. Its token is entered by you, never in chat |
| S2 | Email/SMS sender for verification codes | Phase 4 | Same as D4. Until then, sensitive changes go to a person |
| S3 | Which model the agent uses in production, and its cost limits | Phase 3 | Decide after the real-model eval run in phase 3. The code stays provider-neutral |
| R1 | Should refunds ever execute automatically, and with what limits? | After phase 5 | Request-only for now (V-D4) |
| T1 | Own tickets in Business Mind, or connect a helpdesk (Zendesk, Freshdesk) later? | Phase 3 | Own tickets first; a helpdesk connector can follow the connector pattern |
| C1 | Which of your custom-system clients goes first, and can they implement the contract? | After phase 2 | Share `V2-CUSTOM-STORE-CONTRACT.md` with them in phase 2 |

## 10. Review of this plan (done before submitting)

Self-review against the backend-design checklist (security, idempotency, error handling, data modeling, observability). Issues found in the first draft and how this version fixes them:

1. **The agent could act on an order with only a name.** Fixed with verification levels (7.1). Order tools need L1 and changes need L2.
2. **Codes sent to an address typed in chat would let anyone verify.** Codes now go only to contact details already on the store record.
3. **"Customer says yes" as free text could be injected or misread.** Confirmation is now a channel event tied to a signed, single-use token, and the confirm text is written by the server.
4. **Blind retry after a timeout could place two orders.** Fixed with the unknown-outcome state and a re-read before any reply (7.5).
5. **A custom-store URL could point at internal services.** SSRF guard after DNS resolution, no redirects (6).
6. **Shadow mode first.** The agent's first phase cannot change what customers see, so the risk is limited to staff notes.
7. **L2 depends on the mail decision (D4).** This is now shown as decision S2, with a safe fallback of handing over.
8. **Instagram frozen rule.** The design places the agent after receive and uses the existing outbound path. Phase 4 interactive buttons on Instagram are not planned (keyword fallback) to stay away from frozen code.

Residual risks, accepted for now: the model can give a wrong but harmless answer (shadow mode, evals and handover limit it); WhatsApp phone match trusts Meta's sender number; a confirmed action is real (limits and per-tenant switches bound it); custom stores' own security is the business's responsibility (the contract states the requirements).

## 11. What phase 1 changes exactly (for approval)

- New: `modules/saas/apps/api/app/agent/` (loop, policy, tools, refs, ledger, prompts, connectors/base + fake), one Alembic migration (three tables, additive, with downgrade), `tests/agent/` (unit, policy, eval harness, 40 injection cases), a staff-only read view of agent steps, and a doc `docs/V2-PHASE-1-RESULTS.md`.
- Changed: `chat/conversations.py` `run_ai_turn` gets one flag-guarded call (off by default, so nothing changes when off), `core/config.py` gets `AGENT_ENABLED` and `AGENT_SIGNING_KEY` (required when on, at least 32 characters).
- Not touched: Many `backend/` (including the five frozen Instagram files), channel receive and send code, the widget loader, and production or staging servers.
