# Phase D plan: port Many into Business Mind, then switch Many off

Status: DRAFT for owner approval (2026-12-09). Basis: `docs/BUSINESS-MIND-STANDALONE-PLAN.md` (D7 to D9), `docs/D0-INVENTORY.md` (approved with its five recommendations), ADR-028 (Postgres-only jobs). Nothing here is built yet.

## 1. What approval of this plan covers, and what still stops for the owner
Approval of this plan = approval of the **code steps D1a to D5** below: I build them in order with helpers, one draft PR per step, without asking again for each small step (rule 4 of `CLAUDE.md`). At the end of each step I run its tests, show it in the browser where there is UI, write the report, update `docs/MERGE-PROGRESS.md`, and continue to the next step unless you say stop.

Owner decision 2026-12-10: the whole plan runs to the end without waiting for approvals, Instagram included. The items below are NOT done during the repo run (they are prepared on branches only and left for the owner); they never block the run:
1. **Instagram (D5a, D5b, D5c) is built without waiting** (replaces plan decision D5's per-step OK). Instagram goes under the same native Meta code as WhatsApp and Facebook: package `app/meta/instagram/`, the shared `MetaChannelAccount`, credentials, OAuth state, webhook receiver, event router, scheduler, sender registry and inbox/bot pipeline, and the same Channels UI. The five frozen files are never edited (`CLAUDE.md` rule 3); their logic is carried into new files. If a step would truly need a frozen-file edit, it is not made: it is recorded in `docs/MERGE-PROGRESS.md` and the work continues around it.
2. **Any real Meta, OpenAI or mail call**, including the Phase A exit demo on the Meta test number. Every test uses a mock Graph transport.
3. **Any staging deploy, env file change or flag change on the server**, and **merging any PR**.
4. **D6 cutover** (changing Meta webhook and redirect URLs, per channel), **D7 live data migration**, **D8 switching Many off and deleting bridge code from main**.
5. Anything that fails: fix it within the step's scope, or record it with the exact error in `docs/MERGE-PROGRESS.md` and continue; never hide it or work around a security control.

## 2. Target architecture
- **API:** new package `modules/saas/apps/api/app/meta/`: `graph/` (Graph clients ported from `backend/app/integrations/meta/`, one transport that tests replace with a mock), `oauth.py`, `webhooks/` (receiver, signature, parsers, event router), `whatsapp/`, `facebook/`, `instagram/`, `automations/`, `compliance.py`, `credentials.py`, `scheduling.py`. Routes under `/api/v1/tenants/{tenant_id}/meta/...` (client, tenant-scoped, Business Mind roles) and `/api/v1/platform/meta/...` (staff). Webhooks and Meta callbacks under `/api/meta/...` on the API host.
- **Conversations:** inbound Meta messages land in the existing `contacts`, `contact_identities`, `conversations`, `messages` and inbox; the Business Mind bot answers (D0 decision 4) through the existing chat pipeline; replies leave through the native Meta sender instead of Many.
- **Jobs:** ADR-028 (nullable `bot_id`, `scheduled_tasks`, advisory locks, OAuth state table, batch sends).
- **Secrets:** `channel_credentials` encrypted with a new `META_TOKEN_ENCRYPTION_KEYS` MultiFernet list (D0 decision 2).
- **Switch per connection:** a connection is `delegated` (today: Many does the Meta work) or `native` (Business Mind does it). Global flag `META_NATIVE_ENABLED` (default off) plus the per-connection mode let channels move one by one and roll back by switching the mode back. With the flag off, behaviour equals today.
- **Web:** new `web/lib/meta/*` API client; existing screens re-pointed from `lib/many*` to it step by step, following plan section 5b (one design system, all states, screenshots, Playwright smoke). The old Many-backed code for a feature is removed in the step that replaces it.

## 3. How the work runs (helpers, branches, tests)
- **Branches:** each step on `claude/d<step>-<topic>-2026-12-..`, stacked on the previous step it needs, one draft PR each, base = the branch it stacks on. Nothing is pushed to main.
- **Helpers:** each lane is a helper in its own git worktree with a written brief (files it owns, interfaces it must keep, tests to port). Two helpers never own the same file. I own: shared interfaces, migrations numbering, integration, review of every helper diff, test runs, browser demos, reports.
- **Migrations:** one Alembic chain. I allocate the revision and its `down_revision` per step in merge order (starting at `0041`); a lane that needs a table gets its number from me. Every migration has an up/down/up test.
- **Tests (targeted only, per your instruction: no full suites, no reruns of passed tests):** for each step, (a) the Many tests for that feature ported and adapted (listed per step), (b) tenant A/B isolation tests for every new route, (c) flag-off-equals-today tests, (d) migration up/down/up, (e) Playwright smoke for new or re-pointed screens with a mocked API, (f) `test_app_import.py` and `python scripts/check_instagram_frozen.py`. Database: a throwaway Docker container `pgvector/pgvector:pg17` on a local port, database name ending in `_test`, `APP_ENV=test`, `TEST_DATABASE_URL` set explicitly, host and name printed before every run. No network: Graph and AI calls go to mocks.
- **Demo:** on the local Docker stack in the browser (not staging), with mocked Meta, until you approve real calls.

## 4. Steps
Lanes in the same wave run in parallel. "Ports" = Many code and tests carried over.

### Wave 1
**D1a Foundations** (me + 1 helper)
- Scope: ADR-028 build: migration `0041` (`jobs.bot_id` nullable with per-type check, `scheduled_tasks`, `oauth_states`), scheduler loop in the worker; `meta_channel_accounts` and `channel_credentials` (migration `0042`) with `META_TOKEN_ENCRYPTION_KEYS`; `channel_connections.mode` (`delegated` / `native`); Graph clients and errors ported with a mock transport; the inbound event-router interface that D1b, D2 and D3 plug into; settings and startup checks; flag `META_NATIVE_ENABLED`.
- Ports: `integrations/meta/client.py`, `errors.py`, `whatsapp_client.py`, `whatsapp_management_client.py`, `facebook_client.py`, `messaging.py` (non-Instagram parts), `whatsapp_ids.py`; tests `test_meta_errors.py`, `test_meta_graph_version.py`, `test_whatsapp_cloud_client.py`, `test_whatsapp_management_client.py`, `test_whatsapp_ids.py`.
- New tests: scheduler runs a schedule once across two workers; lease expiry; job without bot allowed only for channel types; credential encrypt/decrypt and key rotation, a Many-format ciphertext decrypts with its key in the list; tenant A cannot read B's credentials; flag off: no new route answers.
- You will see: nothing in the UI (backend only); test output in the report.

### Wave 2 (three lanes, after D1a)
**D1b Webhooks** (helper A)
- Scope: `GET/POST /api/meta/webhook`: verify token, `X-Hub-Signature-256` over every configured app secret, store and dedupe into `channel_events`, enqueue a processing job, IP rate limit; recovery schedule (every 5 min) and alerting on failed events; retention of payloads; edge rules in `nginx/unified.conf` (public on the API host, never on other hosts) and `e2e/phase2/check_nginx.py` checks.
- Ports (logic only, frozen file not edited): `routes_webhooks.py`, `integrations/meta/webhooks.py`, `whatsapp_webhooks.py`, `facebook_webhooks.py`, `services/webhook_event_service.py`, `processed_event_service.py`, `workers/webhook_recovery_tasks.py`; tests `test_meta_webhook_signatures.py`, `test_meta_webhooks.py`, `test_webhook_persistence.py`, `test_webhook_processing.py`, `test_webhook_recovery.py`, `test_webhook_retention.py`, `test_webhook_secrets.py`, `test_webhook_object_dispatch.py`, parsers.
- You will see: a signed mock webhook posted to the local API is stored once (a second identical post is a duplicate), an unsigned one is refused.

**D2a WhatsApp connect and messaging** (helper B)
- Scope: Embedded Signup connect (start, callback with code exchange, WABA grant, subscribe app), accounts list/get/AI settings/disconnect/hard delete; inbound messages and statuses into contacts, conversations, inbox; the bot answers; outbound replies and inbox agent replies sent natively with the 24-hour window and consent gate; message status updates; opt-in welcome.
- Ports: `routes_whatsapp.py`, `integrations/meta/whatsapp_oauth.py`, `services/whatsapp_token_service.py`, `whatsapp_webhook_service.py`, `whatsapp_window_service.py`, WhatsApp parts of `workers/tasks.py` (`_process_whatsapp_message_events`, `_dispatch_whatsapp_ai_turn`, `send_whatsapp_opt_in_welcome`) adapted to the Business Mind bot; tests `test_connect_whatsapp_test_number.py`, `test_whatsapp_message_dispatch.py`, `test_whatsapp_webhook_handlers.py`, `test_whatsapp_webhook_parser.py`, `test_whatsapp_opt_in_welcome.py`, `test_saas_whatsapp_replies.py` (as the native reply path).
- Web: `/app/[t]/channels` WhatsApp connect and account card on native endpoints.
- You will see: in the local app, connect a WhatsApp number (mocked Meta), send a mock inbound message, it appears in Conversations and the bot's answer is "sent" (to the mock); an agent takes over and replies.

**D-web Shell** (helper C)
- Scope: `web/lib/meta/*` client and types, shared channel components (connect button, account card, health badge, delivery status), mock API fixtures for Playwright, the menu changes of `docs/D0-INVENTORY.md` section 5 behind the flag.
- You will see: with the flag on, the client sidebar and channel pages use the new components (still empty without data).

### Wave 3 (after D1b and D2a; three lanes)
**D2b WhatsApp outreach** (helper A): contacts and consent (import, grant, revoke, ledger), public opt-in link and page (re-pointed away from Many), templates (draft, submit, sync, delete, preview, test-send with daily cap), QR codes. Ports `routes_whatsapp_outreach.py` (these parts), `whatsapp_consent_service.py`, `whatsapp_template_service.py`, `whatsapp_qr_service.py`; tests `test_whatsapp_consent_template_services.py`, `test_whatsapp_qr_codes.py`, `test_whatsapp_template_send_invariant.py`, `test_templates.py`. Web: `/app/[t]/whatsapp/contacts|templates|qr-codes` re-pointed. You will see: the WhatsApp tabs working on Business Mind endpoints.

**D2c WhatsApp campaigns and health** (helper B): campaigns (create, dry run, start, pause, resume, cancel, stats) as batch jobs with the per-account token bucket and defer gates, breaker, stale-send reaper, roll-up, watchdog; account health poll every 15 min and template sync hourly as scheduled tasks; outreach settings. Ports `whatsapp_tasks.py`, `outreach_service.py`, rest of `routes_whatsapp_outreach.py`; tests `test_whatsapp_tasks.py`, `test_whatsapp_outreach_services.py`, `test_whatsapp_outreach_invariants.py`, `test_whatsapp_phase5.py`. Web: `/app/[t]/whatsapp/campaigns|health` re-pointed. You will see: a campaign to 3 mock contacts runs in batches and the stats page fills in. **After D2c: the WhatsApp proxy routes and `lib/many*` WhatsApp code are removed, and the Phase A exit can be demonstrated (mock first; the real test number only with your OK).**

**D3a Facebook connect and Messenger** (helper C): Facebook Login connect (Pages, subscribe app), pages list/get/AI settings/disconnect/hard delete, Messenger inbound (PSID identity) into the inbox, bot answers, outbound and agent replies natively. Ports `routes_facebook.py` (pages), `facebook_oauth.py`, `facebook_token_service.py`, `facebook_lead_service.py`, `facebook_message_service.py`, Messenger parts of `tasks.py` (`_process_facebook_message_events`, `_record_facebook_psid`, `_dispatch_facebook_ai_turn`); tests `test_facebook_message_dispatch.py`, `test_facebook_psid_identity.py`, `test_facebook_send_recipient.py`, `test_facebook_token_verification.py`, `test_facebook_webhook_parser.py`, `test_facebook_ai_conversation_turn.py`. Web: Facebook connect in Channels and `/app/[t]/facebook/pages`. You will see: a mock Messenger message answered in Conversations.

### Wave 4 (after D3a; two lanes)
**D4a Comment-to-DM automations, Facebook and unified** (helper A): unified `comment_campaigns`, keywords, `channel_comments`, cooldowns; Facebook comment pipeline (match keyword, private reply, lead), retries; one automations API for all platforms (list, create, edit, activate, pause, log, conflicts, clone, simulate); the assistant's automation tools re-pointed. Ports `routes_facebook.py` (campaigns), `routes_org_automations.py` (logic), `facebook_campaign_matcher.py`, `facebook_comment_service.py`, `facebook_cooldown_service.py`, `campaign_matcher.py`, `send_facebook_private_reply`, `_process_facebook_comment_events`; tests `test_facebook_comment_dispatch.py`, `test_campaigns.py`, `test_campaign_routes.py`. Web: `/app/[t]/automations` with a detail page (stats, keywords, test); `/app/[t]/facebook/campaigns` folded into it. You will see: a mock comment with a keyword triggers a private reply and a lead.

**D4b Leads, overview, logs, messages, compliance** (helper B): leads become contacts (CSV export for clients), client activity card and KPIs on the Overview, `/platform` staff pages (overview renamed "Channels overview", leads, messages with retry, logs) on native data, Meta deauthorize and data-deletion callbacks with status page, contact erasure through the Business Mind erasure flow. Ports `routes_dashboard.py`, `routes_messages.py`, `routes_meta_compliance.py`, `meta_compliance.py`, `meta_grant_identity.py`, `contact_erasure.py`, `account_erasure.py`, `scoped_account_deletion.py`; tests `test_meta_compliance.py`. You will see: client Contacts with channel leads and export; staff pages without the Many proxy.

### Wave 5: Instagram (native, under `app/meta/instagram/`; no per-step wait)
- **D5a Instagram connect and accounts:** Instagram Unified Login and legacy OAuth, accounts list/get/AI settings/disconnect/hard delete, media picker, token refresh as a daily scheduled task. Logic carried from `routes_meta.py`, `oauth.py`, `oauth_unified.py`, `accounts.py`, `token_service.py`, and the frozen `routes_instagram.py`, `instagram_account.py`, `instagram_token_tasks.py` (read, not edited). Tests `test_instagram_unified_login.py`, `test_instagram_token_refresh.py`, `test_instagram_routes.py`, `test_instagram_hard_delete.py`.
- **D5b Instagram messaging and comment-to-DM:** DMs into the inbox and bot, comment pipeline, follow-prompt card and follow gate, private reply, final delivery, retries, unsupported messages. Logic from `tasks.py` (Instagram parts), `campaign_service.py`, `comment_service.py`, `cooldown_service.py`, `lead_service.py`, `template_service.py`, `unsupported_messages.py`; tests `test_saas_unsupported_instagram.py` and the IG campaign tests.
- **D5c Instagram UI:** Instagram in the client sidebar and Channels, automations detail for Instagram; `/platform/instagram/*` replaced by staff views of the same pages.

### D6 to D8 (built and tested on branches during the run; executing them on staging or live needs the owner)
- **D6 Cutover tooling and runbook:** per-connection switch `delegated` to `native` (and back), a pre-switch checklist (backup, health, token present in Business Mind), the Meta app changes for each channel (webhook URL, OAuth redirect), watch metrics and rollback. Order: WhatsApp, Facebook, Instagram last. Rehearsed on staging with the test app first.
- **D7 Data migration tool:** reads Many (Postgres 15) and writes Business Mind (Postgres 17): accounts, tokens (re-encryption not needed, D0 decision 2), contacts and identities, conversations and messages, campaigns, consent ledger, templates, QR codes, audit. Dry run, idempotent re-run, row-count and checksum comparison report; rehearsed on a restored copy, never on live data without your OK. Tests on two throwaway databases.
- **D8 Switch-off:** remove bridge code on both sides (list in `docs/D0-INVENTORY.md` section 6), remove Many services from compose, keep Many idle 2 to 4 weeks, then archive and rotate secrets.

## 5. Order and parallelism at a glance
| Wave | Steps (parallel lanes) | Needs |
|---|---|---|
| 1 | D1a | approval of this plan |
| 2 | D1b, D2a, D-web | D1a |
| 3 | D2b, D2c, D3a | D1b, D2a (D3a needs D1b only) |
| 4 | D4a, D4b | D3a |
| 5 | D5a, then D5b, then D5c | D4a |
| 6 | D6, D7, D8 (tooling on branches) | D5c; running them for real needs the owner |
Beside it (SaaS only, independent): A4, A6, Phase B structure, non-channel Phase E items; each posted as its own scope.

## 6. Risks
- `workers/tasks.py` (3,290 lines) holds the core flows; each lane reads its part first and reports anything surprising before porting.
- Postgres queue throughput for broadcasts is unmeasured until the Phase E load check; no real broadcast before it.
- Stacked branches mean later PRs change when earlier ones are revised; I update a later branch by merging the earlier one into it (no rebase, no force-push).
- Mock-only tests cannot prove Meta's real behaviour; the first real calls (test number, test page, test Instagram account) need your approval and happen on staging.
- Two systems run side by side until D8: a connection is either `delegated` or `native`, never both; tests cover the switch.
