# D0: Many inventory, Business Mind homes, UI map, jobs ADR

Status: APPROVED by the owner on 2026-12-09 with the five recommendations in section 7 (ADR-028 option A recorded in `modules/saas/DECISIONS.md`). Full step plan: `docs/PHASE-D-PLAN.md`. Read-only work: no code, no test, no server, no external call. Part of Phase D in `docs/BUSINESS-MIND-STANDALONE-PLAN.md` (decisions D7 to D9).
Method: three read-only helper reads (routes and services; models and data; workers and UI), then key facts re-checked by hand (route count, global unique columns, beat schedules, `tasks.py` size, `jobs.bot_id` NOT NULL). Paths: Many = `backend/app/...`, Business Mind API = `modules/saas/apps/api/app/...` (written `api/...`), web = `modules/saas/apps/web/...` (written `web/...`). UNVERIFIED = not read.

## 1. Size of the job
| Item | Many today | Evidence |
|---|---|---|
| HTTP handlers | 131: 122 decorated routes in 20 `routes_*.py` files plus 9 built by the delegation factory | `grep` of route decorators; `routes_saas_delegation.py:117-160` |
| Tables | 37 (32 Alembic revisions, head `0033_sso_link`) | `backend/app/models/`, `backend/alembic/versions/` |
| Celery tasks | 21, of which 10 on beat schedules | `backend/app/workers/` |
| Core pipeline | `workers/tasks.py`, 3,290 lines: webhook routing, comment-to-DM, follow gate, AI turns for IG/FB/WA | `wc -l` |
| Meta clients | 16 modules in `integrations/meta/` | helper read |
| Redis uses | Celery broker, OAuth state, rate limits, WhatsApp token bucket and locks, SSO jti, webhook-recovery markers | section 4 |
| Frozen files (never edited) | `routes_instagram.py`, `routes_webhooks.py`, `models/instagram_account.py`, `workers/instagram_token_tasks.py`, `workers/instagram_token_beat_schedule.py` | `scripts/check_instagram_frozen.py` |

Port rule (D8): copy working logic and its tests into new Business Mind modules and adapt them; the frozen files are read and their logic carried into new files with the owner's OK per Instagram step.

## 2. HTTP surface by domain and its Business Mind home
| Domain | Many handlers | Business Mind today | Home after the port |
|---|---|---|---|
| Auth, users, workspaces | 4 | replaces it (`api/auth`, `api/identity`, `api/tenants`) | nothing to port |
| Meta login / OAuth (IG, FB, WA Embedded Signup, reconnect) | 10 | nothing | new `api/meta/oauth.py`; state in Postgres, not Redis |
| Webhooks: verify + receive + `X-Hub-Signature-256` (FROZEN file) | 2 | nothing (SaaS receives only Many-signed events, `channels/events.py:315`) | new `api/meta/webhooks.py`: verify, signature over every app secret, store + dedupe, enqueue processing |
| WhatsApp accounts | 5 | partial (`channel_connections`, no Meta ids or tokens) | `api/meta/whatsapp/accounts` |
| WhatsApp outreach: contacts and consent, opt-in, templates, QR, campaigns, health | 33 | proxy only (`identity/many_routes.py:73-106`) | `api/meta/whatsapp/*`, consent joined to Business Mind contacts |
| Facebook pages and comment-to-DM campaigns | 12 | proxy only | `api/meta/facebook/*` |
| Instagram accounts (frozen + org-scoped copies) | 13 | proxy only | `api/meta/instagram/*` (D5, owner OK each step) |
| Comment-to-DM campaigns (IG) + unified automations | 14 + 8 | proxy only; assistant toggles via Many (`assistant/many.py`) | one `api/automations/*` for all platforms |
| Conversations, messages (take-over, resume, retry) | 4 + 3 | strong overlap: `api/inbox`, `api/conversations`, `channels/inbound.py`, `channels/outbound.py` | Business Mind inbox only; Many's versions not ported |
| Leads | 2 | overlap: `api/contacts` (CRUD, CSV export, merge) | Business Mind contacts |
| Logs, stats, overview | 2 | overlap: `api/analytics`, `linking/overview.py`, `core/audit.py` | analytics + audit |
| Privacy: contact erasure, Meta deauthorize / data-deletion callbacks | 6 | partial (`channels/erasure.py`, `linking/erasure.py`); callbacks nothing | erasure in Business Mind; new `api/meta/compliance.py` |
| Health | 2 | partial (`api/health.py`, `channels/health.py`) | Business Mind health + per-connection Meta health |
| Bridge: delegation, signed SaaS contract, SSO | 12 | the other half of the bridge | deleted (section 7) |

Risk: many Many routes ignore the workspace today (most of `routes_instagram.py`, `routes_campaigns.py` by id, `routes_conversations.py`, `routes_messages.py`, `/leads`, `/logs`, `/stats/overview`). The port adds tenant scoping to every one, with tenant A/B tests; nothing is copied unscoped.

## 3. Data: each Many table and its home
| Many table(s) | Home in Business Mind | Note |
|---|---|---|
| workspaces, users, user_workspace_memberships | `tenants`, `users`, `memberships` | already linked (`many_workspace_id`, `legacy_many_user_id`); roles mapped once in D7 |
| instagram_accounts (FROZEN model), facebook_pages, whatsapp_accounts | `channel_connections` + new tenant-scoped `meta_channel_accounts` (Meta ids, AI and outreach settings) | delegation columns dropped after cutover |
| meta_tokens, facebook_tokens, whatsapp_tokens | new `channel_credentials` (tenant, connection, kind, ciphertext, key version, expiry) | one encryption scheme (decision 2) |
| meta_authorizations, data_deletion_requests, whatsapp_consent_events | new tables (first two compliance, last a legal ledger) | data_deletion_requests is app-level, not tenant |
| leads, whatsapp_contacts | `contacts` + `contact_identities`, consent in a new `whatsapp_consent` table | |
| conversations, messages | `conversations`, `messages` (add nullable campaign/comment links) | each connection needs a bot (decision 4) |
| campaigns + facebook_campaigns (+ keywords), comments + facebook_comments, both cooldown tables | unified `comment_campaigns`, `comment_campaign_keywords`, `channel_comments`, `campaign_cooldowns` with a platform column | the IG and FB pairs are near-duplicates |
| whatsapp_templates, whatsapp_campaigns, whatsapp_campaign_recipients, whatsapp_qr_codes | new tenant-scoped tables | sends become jobs |
| automation_logs, audit_logs | tenant-scoped automation log, `audit_events` | |
| webhook_events, processed_webhook_events, webhook_health | `channel_events` (dedupe) + connection health columns | |
| account_erasure_jobs | `erasure_cases` / `channel_erasure_fences` | remote half disappears |
| saas_forward_events, saas_outbound_messages (+ Business Mind `customer_links`, `many_channel_claims`) | dropped | bridge only |

Not tenant-scoped in Many today (needs a tenant column or a decision): users, audit_logs, webhook_events, processed_webhook_events, webhook_health, data_deletion_requests, the bridge tables; and every child table scoped only through a parent (tokens, comments, keywords, cooldowns, messages, automation_logs, campaign recipients).
Global unique columns today: `whatsapp_accounts.phone_number_id` (`whatsapp_account.py:47`), `facebook_pages.page_id` (`facebook_page.py:27`), `instagram_accounts.ig_user_id` (`instagram_account.py:21`), comment ids. See decision 3.

## 4. Background work and Redis
Beat schedules (Many): webhook recovery every 5 min; WhatsApp health poll every 15 min, template sync hourly, stale-send reaper and campaign roll-up every 5 min; Instagram token refresh daily 03:30 (FROZEN); four bridge sweeps (forward every minute, send and health every 2 min, retention daily 03:30) that disappear with the bridge.
Event-driven tasks: `process_webhook_event` (the router of everything inbound), IG private reply, follow-prompt card, follow check, final delivery, FB private reply, AI turns for IG/WA/FB, WhatsApp opt-in welcome, WhatsApp campaign start / resume / dispatch (self-rescheduling batches) / single send.
Redis replacements needed: OAuth state (600 s), rate limits (per user, per IP, webhook IP, opt-in, test-send daily cap), WhatsApp token bucket and defer gates, health-refresh and watchdog locks, recovery markers. SSO jti disappears with the bridge.

Business Mind today (ADR-011, `api/jobs/queue.py`, `api/worker/__main__.py`): Postgres `jobs` table, claim with `FOR UPDATE SKIP LOCKED`, lease, exponential backoff, `SendRetry(delay)`, cooperative cancel; one job at a time per process, scale by processes. Gaps: `tenant_id` and `bot_id` NOT NULL with a composite FK to bots (`db/models/knowledge.py:62-63`); every new job type needs a migration on `ck_jobs_type`; no wall-clock schedule (only per-process interval timers in the worker loop, which run in every replica); no Postgres equivalent yet of the token bucket or locks (rate limits exist as `rate_limit_counters`).

### ADR-028 (ACCEPTED 2026-12-09, option A): background jobs for the ported channel engine
Decision proposed: **stay on Postgres, no Celery and no Redis in Business Mind** (keeps ADR-011).
1. `jobs.bot_id` becomes nullable, with a per-type check that requires it only for bot work (ingest, embeddings). New job types per channel task.
2. New `scheduled_tasks` table (name, cron or interval, `next_run_at`, lease): claimed with `SKIP LOCKED`, so a schedule runs once across all worker replicas. Replaces Celery beat (health poll, template sync, reaper, roll-up, webhook recovery, token refresh).
3. Locks: Postgres advisory locks (Many already uses one per ordering key). OAuth state: a small table with expiry, single use. Rate limits: existing `rate_limit_counters`.
4. WhatsApp throughput: one job per batch of recipients (not per recipient), token bucket as one row per account updated atomically; measured in a load check before any real broadcast (Phase E).
5. Webhook ingest: the receiver only verifies, stores and enqueues; processing is a job, so a slow AI turn never blocks Meta's webhook answer.
Alternatives: (B) run Celery and Redis inside Business Mind: fastest to port (tasks copy almost unchanged) but reverses ADR-011 and keeps a second queue system to operate; (C) Postgres jobs plus Redis only for the token bucket and locks: smaller change, still two systems. Recommendation: A. Risk: Postgres queue throughput for large broadcasts is UNVERIFIED until the load check.

## 5. UI map (D9, section 5b of the plan)
Today almost every Many feature already has a Business Mind screen that reaches Many through the proxy (`web/lib/many.ts`, allowlist `api/identity/many_routes.py:60-184`). The port re-points each screen to native endpoints and fills the gaps.
| Many feature | Business Mind screen | Menu | Today | Gap to close |
|---|---|---|---|---|
| Connect IG / FB / WA, AI settings | `/app/[t]/channels` | client: Channels | exists via proxy | native OAuth; one connect flow per channel |
| Comment-to-DM (IG, FB) and WA automations | `/app/[t]/automations` (+ per-automation detail with stats, keywords, test) | client: Automations | list and toggles via proxy; IG stats, keywords, simulate staff only | client detail page |
| Facebook campaigns, pages | `/app/[t]/facebook/*` | client: Facebook | exists via proxy | re-point |
| WhatsApp contacts, templates, campaigns, QR, health | `/app/[t]/whatsapp/*` | client: WhatsApp (admin) | exists via proxy | re-point |
| Leads + CSV | `/app/[t]/contacts` (merged) | client: Contacts | staff-only `/platform/leads` | client view through contacts |
| Conversations, take-over, resume | `/app/[t]/inbox` | client: Conversations | inbox native; IG take-over staff only | one handoff control for every channel |
| Messages + retry | delivery state in the inbox; `/platform/messages` for staff | staff shortcut | staff only | per-message status in the inbox |
| Logs, overview KPIs | `/platform/logs`, `/platform/many` → renamed "Channels overview"; client KPIs on `/app/[t]` | staff shortcuts, client Overview | staff only | client activity card |
| Public WhatsApp opt-in | `/opt-in/[token]` | public | exists but posts to Many | re-point |
| Instagram staff pages | `/platform/instagram/*` | staff | exists via proxy | folded into the client pages in D5 |
Menu after the port: client sidebar keeps Overview, Conversations, Contacts, Insights, Channels, WhatsApp, Facebook, Instagram (when D5 lands), Automations; staff groups "Many (staff)" and "Instagram (staff)" are renamed and moved into `/platform` sections. Many's own dashboard (`dashboard/`) is not ported; it stops with Many.

## 6. Bridge code removed as each channel moves (section 5b, last rule)
Many: delegation, SaaS-message and SSO routes; the `sso_access` branch and client-scope guard; the `saas_*` services, models and workers; `routes_org_channels.py` and `routes_org_automations.py` (their logic is ported, not the files).
Business Mind: `identity/many_proxy.py`, `many_router.py`, `many_routes.py`, `identity/sso.py`; the Many parts of `assistant/many.py`; `channels/events.py`, `channels/signing.py`, Many delivery in `channels/outbound.py`; `linking/fetch.py` and the many-channel-claims routes; `web/lib/many.ts` and the `phase4*` specs.
Kept and grown: `channels/inbound.py` storage, `contact_identities`, the inbox, customer erasure.

## 7. Decisions needed from the owner (recommendation first)
| # | Decision | Recommendation |
|---|---|---|
| 1 | Jobs (ADR-028) | Option A: Postgres only, as in section 4 |
| 2 | Meta token encryption | a dedicated `META_TOKEN_ENCRYPTION_KEYS` list on the existing MultiFernet helper; Many's current key is added to it so migrated tokens decrypt without re-encryption, then rotated |
| 3 | Uniqueness of Meta ids | keep phone number id, Page id and Instagram id globally unique (one Meta asset belongs to one organization; a second claim is refused with a clear message); comment ids unique per connection |
| 4 | Who writes the AI answer | Business Mind's bots, knowledge and AI answer every channel; Many's `ai_service` is not ported; Many's per-channel AI settings become bot settings. Each connected channel is linked to a bot (the sign-up bot by default) |
| 5 | Order inside D | D1 foundations, D2 WhatsApp, D3 Facebook, D4 campaigns, leads and staff pages, D5 Instagram, D6-D8 cutover, data, switch-off (as the plan) |

## 8. Proposed slices for D1 and D2 (each one draft PR, scope posted before code)
- **D1a Foundations:** ADR-028 build (nullable `bot_id`, `scheduled_tasks`, OAuth state table), `meta_channel_accounts`, `channel_credentials` with the token key list, Meta Graph client ported from `integrations/meta/` with a mock transport for tests. Flag `META_NATIVE_ENABLED` default off.
- **D1b Webhooks:** native receiver on the Business Mind API host (verify, signature, store, dedupe, enqueue), recovery schedule, edge rules. Tested with signed mock payloads only; no Meta URL changes until D6.
- **D2 WhatsApp:** Embedded Signup connect, inbound to inbox and bot, sending with the 24-hour window and consent, templates, QR, opt-in, campaigns with batches, health; screens re-pointed; proxy routes for WhatsApp removed. Ends with the Phase A exit demo on the Meta test number (owner approves that real call).

## 9. Not read (UNVERIFIED)
Bodies of `workers/tasks.py` between task headers (largest single item, read at the start of D2 and D3); the frozen token task internals; which API `/platform/channels` calls; whether Many's dashboard `/overview` calls `/stats/overview`; real broadcast volumes.
