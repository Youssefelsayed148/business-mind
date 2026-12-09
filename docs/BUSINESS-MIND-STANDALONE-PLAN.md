# Business Mind standalone: sign-up to paid use, then retire Many

Status: PROPOSED, awaiting owner review (2026-12-09). Docs only; no code or server changed.
Findings come from reading the code on `main` at `929263d` and from the staging walk on 2026-12-09. Items marked UNVERIFIED were not tested.

## 1. Goal (owner, 2026-12-09)
Business Mind is the only product. A person signs up, gets their own organization, connects channels, uploads documents, runs bots, sees contacts, automations and dashboards, and meets an onboarding checklist. Access to features depends on plan and payment. The platform owner manages everything, including the dashboards that exist today only in Many, from the Business Mind admin area (`/platform`). Many is not relied on for anything and is switched off once Business Mind is mature.

## 2. Where we are (facts)
| Area | Today | Evidence |
|---|---|---|
| Self sign-up | Works behind `SELF_SERVE_SIGNUP` (on at staging). Creates user, organization (plan `free`), one bot "Assistant", admin membership. Creator is Admin, not Owner. | `docs/W1-ONBOARDING-DESIGN.md` rows 30-34 |
| Many link | `tenants.many_workspace_id` is never set by sign-up; set by hand with `scripts/identity_migrate.py map-apply`. Without it the checklist locks "channels" as `workspace_pending` and connect returns 409 `TENANT_NOT_MAPPED`. | `onboarding/service.py:83`, `channels/router.py:636` |
| Client channel screens | Pages exist under `/app/[tenant]` (channels, whatsapp, facebook, automations, contacts, inbox, settings). Checklist flags `CLIENT_CHANNELS_AVAILABLE` and `CLIENT_KNOWLEDGE_AVAILABLE` are `False` (UNVERIFIED whether the screens work). | `onboarding/service.py:30-31` |
| Channel engine | All Meta work lives in Many's backend: 121 route handlers in 20 files, 37 model files, token storage, webhooks, sending, templates, campaigns, leads, Celery workers. The SaaS API has staff-only channel connections and a read-only client list. | `backend/app/api/routes_*.py`, `backend/app/models`, `channels/router.py` |
| Staff-only Many pages | Instagram, leads, logs, messages, Many overview and WhatsApp/Facebook campaigns call Many through a server-side proxy. | `web/lib/many.ts`, `web/app/platform/*` |
| Plans | Four plans with PLACEHOLDER limits (free, starter, pro, business). Staff set `plan_label`. No payment provider; ADR-008 is OPEN. Entitlement enforcement beyond quotas is UNVERIFIED. | `quotas/plans.py`, `DECISIONS.md` ADR-008 |
| Email | Mailer backend is `console` on staging (sends nothing), so email verification, reset and invitation mails cannot work for real users. | `.env.unified` MAILER_BACKEND |

## 3. Decisions the owner must make (nothing below starts without them)
| ID | Decision | Needed by | Recommendation |
|---|---|---|---|
| D1 | Payment provider and currencies (ADR-008) | Phase B | Pick one provider that supports your target markets; start with manual staff activation (invoice, then staff sets the plan) to launch earlier. |
| D2 | What the free plan can do and what "payment needed" locks | Phase B | Free = 1 bot, 1 channel, 200 messages (existing placeholder); everything else shows "upgrade". |
| D3 | Creator role at sign-up: Owner instead of Admin | Phase A | Owner. |
| D4 | Real mail provider for verification, reset, invitations | Phase A | Required before any public sign-up. |
| D5 | Instagram handling during the port | Phase D | Last channel; code stays frozen; owner OK per change. |
| D6 | One Meta app for production, webhook and redirect URLs on the Business Mind API host | Phase D | Yes. |

## 4. Phases
Rules for every phase: feature branch, draft PR, tests on a throwaway database, backup before any staging change, no push to main, no Instagram edits without OK, report with exact commands and results, wait for "continue".

### Phase A: Self-serve works end to end (Many stays as a hidden engine)
Why first: without it a new user cannot connect a channel, so nothing after it can be tested.
- A1 Auto-create the Many workspace at sign-up through the existing server-to-server link; set both mapping columns in one transaction; idempotent on retry; compensate and mark `workspace_pending` when Many is unreachable; backfill command for tenants created before.
- A2 Walk each client screen as a new Owner in a browser; list works / empty / broken; fix only what the walk proves broken.
- A3 Make the checklist reflect real state; flip the two availability flags only after A2 passes.
- A4 Owner role at sign-up (D3) with tests of Owner-only actions.
- A5 Real mailer and email verification (D4); keep the production startup refusal for console mail.
- A6 Sign-up hardening review: rate limits, disposable email list, global breaker, abuse path.
- Tests: tenant A/B isolation, double sign-up, Many down, flag off unchanged.
- Exit: in a private window a stranger signs up, lands in the shell, sees a true checklist, connects the Meta test WhatsApp number, receives and answers a message inside Business Mind. No Many login involved.

### Phase B: Plans, entitlements, payment
- B1 Separate subscription state from entitlements (feature keys per plan, server-side checks on every gated route).
- B2 Tenant lifecycle states: trial, payment_required, active, past_due, suspended; staff override with audit.
- B3 Payment integration (D1): hosted checkout, signed webhook, idempotent event handling, refunds by staff. If D1 is "manual first": staff-activated plan plus invoice records, provider later.
- B4 "Payment needed" screens and locked-feature states in the shell; upgrade path; owner-only billing page.
- B5 Usage and quota display, grace behaviour on non-payment (read-only, never data loss).
- Tests: every gated route denies when locked; webhook replay; tenant isolation.
- Exit: sign up, see "payment needed" on locked features, pay (or staff activates), features unlock, cancel returns to free.
- Can run in parallel with A after D1, if they touch different files.

### Phase C: Client product parity
Close the gaps A2 finds so a client has: channels, bots, documents/knowledge, contacts, inbox, automations, dashboards/analytics, AI agent chat, onboarding. This phase is a list of small PRs driven by the A2 walk plus a trace of contacts, automations and dashboards (not yet traced).
- Exit: every item in the owner's list has a working client page, with Playwright smoke tests.

### Phase D: Port the channel engine into Business Mind, then retire Many (required to deactivate Many)
This is a port of working code, not a rewrite. Many's channel code already runs and is already in this repo (121 route handlers, 37 model files, the service modules and Celery task files). Nothing in the Meta connection is dropped: webhooks, OAuth and tokens, sending, templates, consent, campaigns, leads and Instagram all move over. D is required to deactivate Many (owner goal). It does not block launch, because after Phase A Many runs hidden behind Business Mind and users never see it; D is scheduled after A to C and scoped from real usage.
Real work in a port (everything else is moving code):
1. Workspace becomes tenant: tables and queries point at tenants.
2. Background jobs: Many uses Celery and Redis; Business Mind chose a Postgres jobs table without Redis (ADR-011). Decide: move Many's workers onto the jobs table, or keep Redis. This is the main design choice and gets its own ADR.
3. Meta webhook and OAuth redirect URLs move from the Many host to the Business Mind API host (Meta dashboard change plus a short announced switch, one channel at a time).
4. Merge the two databases (Postgres 15 and 17), rehearsed on a restored copy with row-count comparison.
5. Instagram stays frozen until the owner approves each change.
Steps: D0 inventory and the ADR for item 2 (no code); D1 webhook receiver and token store in the SaaS API; D2 WhatsApp; D3 Facebook; D4 campaigns, leads and the staff dashboards as native `/platform` pages; D5 Instagram last; D6 per channel cutover with backup and rollback (WhatsApp, Facebook, Instagram); D7 data migration; D8 remove the proxy, SSO bridge and mapping, keep Many idle 2-4 weeks, then archive and rotate secrets.
Exit: Many stopped; every channel runs on Business Mind through the watch period.

### Phase E: Hardening before public launch
Backup restore drill on a clean machine, alerting, security review, load check, one-week soak with test traffic, offsite backups, NTP on the server. Written test report. Can overlap with C and D.

## 5. Order and dependencies
A (needs D3, D4) then C. B needs D1 and runs beside A or C. D needs A and is required to retire Many; it is sequenced after A to C and does not block launch. E overlaps C and D. Public launch needs A, B, C, E. Retiring Many needs D.

## 6. Not yet traced (to be done at the start of the phase that needs it)
Contacts, automations and analytics pages (Phase C); entitlement enforcement outside quotas (B1); the Many Celery schedules and exact table list (D0); whether the two availability flags are stale (A2).
