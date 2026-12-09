# Business Mind standalone: sign-up to use, then retire Many

Status: APPROVED by the owner on 2026-12-09 (plan and decisions below). Docs only; no code or server changed by this document.
**Revised 2026-12-09 by the owner (decisions D7 to D9, section 6 order): no new code on Many; step A1 is dropped; Phase D (port Many into Business Mind) comes first and the other phases build on it.**
Facts come from reading the code on `main` at `929263d` and from the staging walk on 2026-12-09. Items marked UNVERIFIED were not tested. Anyone starting work reads this file, `docs/STANDALONE-HANDOFF-PROMPT.md`, `CLAUDE.md`, `docs/MERGE-PLAN.md` and `docs/MERGE-PROGRESS.md` first.

## 1. Goal (owner)
Business Mind is the only product. A person signs up, gets their own organization, connects channels, uploads documents, runs bots, sees contacts, automations and dashboards, and meets an onboarding checklist. The platform owner manages everything from the Business Mind admin area (`/platform`), including the dashboards that exist today only in Many. Many is not relied on for anything and is switched off once Business Mind is mature.

## 2. What exists when this is finished (the end state)
**A user (a business owner)**
1. Opens `business-mind.theosirislabs.com`, signs up with email and password. (Email confirmation through Gmail is DEFERRED, see D4; until then no verification email is sent.)
2. Lands in their own organization as its **Owner**, with an onboarding checklist that shows true state.
3. Connects WhatsApp, Facebook or Instagram with Meta's login inside Business Mind; adds documents, a bot, contacts.
4. Sees the AI agent answer, an inbox, automations and dashboards.
5. Never sees Many and never logs in anywhere else.

**The platform owner**
- In `/platform`: every organization, plan label, usage; the Many-only dashboards (overview, leads, logs, messages, campaigns); act on behalf of any organization; suspend or override a plan; every action audited.

**Plans and payment (decision 2026-12-09)**
- Feature locking and payment are NOT switched on now. The structure is built and stays OFF (feature flag), so it can be activated later without redesign: entitlement keys per plan, tenant lifecycle states, "locked" and "payment needed" UI states, a billing page shell, provider-neutral webhook plumbing. Until activation every organization gets the full feature set allowed by its plan limits.

**Behind the scenes**
- Many runs hidden until Phase D finishes; then its code and data live in Business Mind and Many is switched off.

## 3. Facts today
| Area | Today | Evidence |
|---|---|---|
| Self sign-up | Works behind `SELF_SERVE_SIGNUP` (ON at staging since 2026-12-09). Creates user, organization (plan `free`), one bot "Assistant", membership. A4 (branch `claude/a4-owner-signup-2026-12-09`, merged into the Phase D chain) makes the creator Owner by default; the `/register` page and sign-up rate limits already exist (checked 2026-12-09). | `docs/W1-ONBOARDING-DESIGN.md` rows 30-34; `core/config.py`, `provisioning/service.py`, `tenants/router.py`, `web/app/register/page.tsx`, `tests/test_signup_guards.py`, `tests/test_signup_owner.py` |
| Many link | `tenants.many_workspace_id` is never set by sign-up; set by hand with `scripts/identity_migrate.py map-apply`. Without it the checklist locks "channels" as `workspace_pending`, and the staff-only `connect-delegation` route returns 409 `TENANT_NOT_MAPPED` (the client connect path is not yet traced). | `onboarding/service.py:83`, `channels/router.py:636` |
| Many cannot create workspaces | Many has no API to create a workspace; only the admin script creates the default one. Many trusts a SaaS-signed Ed25519 token (`/auth/sso/exchange`) that opens a session in an existing workspace only. | `backend/app/scripts/create_admin.py`, `backend/app/api/routes_sso.py`, `backend/app/services/sso_assertion.py`, `modules/saas/apps/api/app/identity/sso.py` |
| Client channel screens | Pages exist under `/app/[tenant]` (channels, whatsapp, facebook, automations, contacts, inbox, settings). Checklist flags `CLIENT_CHANNELS_AVAILABLE` and `CLIENT_KNOWLEDGE_AVAILABLE` are `False` (UNVERIFIED whether the screens work). | `onboarding/service.py:30-31` |
| Channel engine | All Meta work lives in Many's backend: 121 route handlers in 20 files, 37 model files, token storage, webhooks, sending, templates, campaigns, leads, Celery workers. The SaaS API has staff-only channel connections and a read-only client list. | `backend/app/api/routes_*.py`, `backend/app/models`, `channels/router.py` |
| Staff-only Many pages | Instagram, leads, logs, messages, Many overview and WhatsApp/Facebook campaigns call Many through a server-side proxy. | `web/lib/many.ts`, `web/app/platform/*` |
| Plans | Four plans with PLACEHOLDER limits (free, starter, pro, business). Staff set `plan_label`. No payment provider; ADR-008 is OPEN. Entitlement enforcement beyond quotas UNVERIFIED. | `quotas/plans.py`, `DECISIONS.md` ADR-008 |
| Email | Mailer backend is `console` on staging (sends nothing), so verification, reset and invitation mail cannot work for real users. Production startup refuses sign-up with required verification and console mail. | `.env.unified` MAILER_BACKEND |

## 4. Decisions
| ID | Decision | Status |
|---|---|---|
| D1 | Payment provider and currencies (ADR-008) | DEFERRED. Structure built, provider chosen at activation. |
| D2 | Free plan contents and what "payment needed" locks | DEFERRED. Structure built, rules set at activation. |
| D3 | Creator becomes Owner at sign-up | DECIDED 2026-12-09: yes. |
| D4 | Mail through Gmail | DEFERRED by the owner on 2026-12-09: skip sending emails for now (owner unsure about the mailbox). Staging stays on `MAILER_BACKEND=console` with email verification off; invitations and password resets work only through staff-shown links. Revisit before inviting real customers (public launch needs a real mailer). Earlier note: DECIDED to use Gmail. Use a Google Workspace address on the owner's domain (for example `no-reply@theosirislabs.com`) with an app password the owner types; SMTP limits apply (about 2,000 a day on Workspace, about 500 on free Gmail) and deliverability from a Gmail address is weaker. Move to a transactional sender before volume grows. Sender address: `no-reply@theosirislabs.com` (owner, 2026-12-09). That mailbox is NOT configured yet (Workspace mailbox or alias, app password, SPF/DKIM/DMARC DNS records are owner tasks). Until it exists the SMTP backend is built and tested against a local fake SMTP server, and staging keeps `MAILER_BACKEND=console` with email verification off. |
| D5 | Instagram handling | Frozen; last channel; owner OK for every change. |
| D6 | One Meta app in production, webhook and redirect URLs on the Business Mind API host | Yes (applies in Phase D). |
| D7 | Where new work is built | DECIDED 2026-12-09: in Business Mind only. Many gets no new code (no bridge endpoints, no workspace creation API). Many keeps running unchanged until Business Mind replaces each part, then it is switched off. Step A1 (auto-create a Many workspace) is dropped. |
| D8 | Phase order | DECIDED 2026-12-09: Phase D first. Everything Many does (channel connections and Meta login, token storage, webhooks and signature checks, sending, templates, 24-hour window, consent, automations including comment-to-DM, campaigns, leads, staff dashboards, background workers) is ported into Business Mind and adapted: workspace becomes tenant, incoming messages go straight into Business Mind's inbox, bots and AI, users and roles come only from Business Mind. A port of working code and its tests, not a rewrite. Phases A (exit), C and the channel parts of E build on it. |
| D9 | One app, professional UI | DECIDED 2026-12-09: at the end every user (sign-up users, organization Owners and Admins, platform staff) uses Business Mind only. Every ported feature gets a reviewed place in the Business Mind UI (see section 5b). |

## 5. Rules for every phase (binding)
- Read `CLAUDE.md` first. Never open, print or commit .env files, tokens, keys or "popeye access token.txt"; check variables by NAME or set/unset only. The owner types secrets and passwords.
- Plan first: before changing files, post the plan and the exact changes, wait for OK, then act. Once a phase scope is approved, do not re-ask per step.
- Feature branch, draft PR, no push to main, no force-push, no tags, no merge without the owner's OK.
- Tests only on a throwaway database with `APP_ENV=test` and `TEST_DATABASE_URL` set explicitly; print host and database name first.
- The five frozen Instagram files stay untouched; run `scripts/check_instagram_frozen.py`.
- Staging only. Back up before changing anything existing. No `rm -rf`, no `docker system prune`, no `--volumes`.
- No real Meta, OpenAI or mail calls except the owner-approved ones named in a phase.
- Every claim comes with the command that produced it. Never invent results. If something fails: show the error and stop.
- Each phase starts with a written scope plus a "what you will see" list, and ends with a browser demonstration to the owner and a report (changes, files, commands and results, risks, what was not run). Update `docs/MERGE-PROGRESS.md` at the end of every session.
- A "go test it" request to the owner only after the code path exists and was exercised by the agent.

## 5b. UI rules for everything ported or built (D9, binding)
- D0 delivers a UI map first: every Many page and feature, its place in Business Mind (client app `/app/[tenant]/...` or `/platform/...`), its menu position and name. The owner reviews it before any UI code.
- One design system only: `lib/ui.tsx` components, `app/tokens.css` (light and dark), `lib/menu.ts` and the existing sidebar, logical CSS (`scripts/check-logical-css.mjs`). No copied Many look, no second style.
- Pages are adapted to Business Mind's structure (one Automations page, channel tabs, staff tools in `/platform`), not copied page for page.
- Every screen has loading, empty, error and forbidden states, a phone layout and full keyboard use.
- Every UI PR carries screenshots and a Playwright smoke test for its screens, and ends with a browser demonstration to the owner.
- When a feature moves, its old proxy route, Many-backed page and duplicate are removed in the same step, so nothing stays half on Many.

## 6. Phases
**Order (revised 2026-12-09, D7 and D8):**
1. Docs and decisions (this revision).
2. Beside everything, SaaS only and independent of channels: A4 (Owner at sign-up; a `signup_creator_owner` setting already exists, default off), A6 (sign-up hardening; rate limits partly exist), Phase B (structure, flag OFF), Phase E items that are not about channels.
3. Phase D in order D0 to D8 (D0 inventory, UI map and jobs ADR first, no code).
4. The Phase A exit, A2 and A3 run once D2 (WhatsApp in Business Mind) works; Phase C closes the remaining client gaps on top of the ported screens.
Public launch needs the Phase A exit, B (structure only), C, E and the deferred mailer (A5); with D7 the Phase A exit now depends on D1 and D2.

(Original order, superseded: A, then C, with B beside them; E overlaps C and D. D was required to retire Many and did not block launch.)

### Phase A: sign-up works end to end (Many stays a hidden engine)
Why first: without it a new user cannot connect a channel, so nothing after it can be tested.
- **A1 Auto-create the Many workspace at sign-up. DROPPED 2026-12-09 (D7): no new code on Many; channels are connected natively in Business Mind after D1 and D2. Original design kept for the record only:**
  Design: new narrow Many endpoint (service to service, not a user route, not Instagram code) that accepts a SaaS-signed request, creates the workspace with `saas_tenant_id` set, returns its id, idempotent on tenant id. Signing reuses the existing Ed25519 key but uses its own audience/claim type so a provisioning token can never open a user session. Replay protection by single-use `jti`. Flag-gated (default off at first), edge-denied on the public Many host like the SSO exchange. SaaS side: after the tenant is created, call it, store `many_workspace_id`; if Many is down or errors the organization is still created and shows `workspace_pending`, and a durable retry job fills it in. Backfill command for tenants created before.
  Tests: tenant A/B isolation, double sign-up, retry, Many down, replay refused, flag off unchanged, wrong key refused.
- **A2 Walk every client screen as a new Owner** in a browser: channels, whatsapp, facebook, bots, knowledge, contacts, inbox, automations, analytics, settings, setup. Record works / empty / broken / missing per screen in a table. Fix only what the walk proves broken, one small PR each.
- **A3 Checklist shows true state**; flip `CLIENT_CHANNELS_AVAILABLE` and `CLIENT_KNOWLEDGE_AVAILABLE` (or replace by real checks) only when A2 proves the screens work.
- **A4 Owner at sign-up (D3):** provisioning assigns Owner; tests for Owner-only actions (for example hard-deleting a channel) and for the last-Owner rule.
- **A5 SMTP mailer for Gmail (D4): DEFERRED, skip in the first run of Phase A; do not build or enable now.** Design kept for later: today `mailer.py` has ONLY the console backend (`MAILER_BACKEND` is `Literal["console"]`; mail kinds there are invitation and password_reset; whether an email-verification mail exists is UNVERIFIED). Build an `smtp` backend (host, port 587 STARTTLS, username, password secret, from address, timeout; never log bodies or addresses; startup check that all are set; sends not blocking the request path) configured by env names only; Gmail is just configuration, so a transactional sender can replace it later without code change. Test against a local fake SMTP server, no real mail; verification, reset and invitation mail; email verification turned on at staging after a real send works; the production startup refusal for console mail stays. The owner types the app password into the server env file.
- **A6 Sign-up hardening review:** rate limits, disposable email list, global breaker, abuse path, what a stranger can reach.
- **Exit (demonstrated to the owner):** in a private window a stranger signs up (no email step while A5 is deferred), lands as Owner with a true checklist, connects the Meta test WhatsApp number, and receives and answers a message inside Business Mind. No Many login involved.

### Phase B: plans, entitlements, payment structure (built, switched OFF)
- B1 Entitlement keys per plan (what a plan unlocks), checked server-side by one helper, separate from subscription state (ADR-008 stays open for the provider).
- B2 Tenant lifecycle states (trial, payment_required, active, past_due, suspended) as data and transitions, with staff override and audit.
- B3 A single feature flag, default OFF, that turns enforcement on. With it off, behaviour is identical to today (proved by tests that run the whole gated-route list with the flag off).
- B4 UI states ready but hidden: locked badge, "payment needed" screen, upgrade page shell, Owner-only billing page shell.
- B5 Provider-neutral webhook and event tables (idempotent), no provider chosen, no real charges.
- Tests: flag off equals today; flag on in a test denies every gated route when locked; tenant isolation; staff override audited.
- Exit: demo with the flag on in a test organization (locked screens appear, staff unlocks), flag back off on staging.
- Activation later = pick provider (D1), set rules (D2), implement checkout and webhook mapping, flip the flag. Not part of this plan.

### Phase C: client product parity
Close the gaps A2 finds so a client has channels, bots, documents/knowledge, contacts, inbox, automations, dashboards/analytics, AI agent chat and onboarding. Start with a read-only trace of contacts, automations and analytics (not yet traced), then a list of small PRs.
- Exit: every item on the owner's list works as a client page, with Playwright smoke tests; screenshots in the PR.

### Phase D: port the channel engine into Business Mind, then retire Many (FIRST since 2026-12-09, D8)
D0 also delivers the UI map (section 5b). Adaptation rules: workspace becomes tenant in every table and query with tenant A/B isolation tests; inbound messages feed Business Mind's own inbox, bots and AI directly (the Many to SaaS delegation contract, the proxy and the SSO bridge are removed as each channel moves); users and roles come only from Business Mind. Instagram: the five frozen files are never edited; their logic is carried into new Business Mind files with the owner's OK at each Instagram step (D5).
A port of working code, not a rewrite. Nothing in the Meta connection is dropped: webhooks and signature checks, OAuth and token storage and refresh, sending, templates, the 24-hour window, consent, campaigns, leads and Instagram all move over. Required to deactivate Many; does not block launch.
Real work: (1) workspace becomes tenant in tables and queries; (2) background jobs: Many uses Celery and Redis, Business Mind chose a Postgres jobs table without Redis (ADR-011): decide in an ADR; (3) Meta webhook and OAuth redirect URLs move to the Business Mind API host, one channel at a time with a short announced switch; (4) merge the two databases (Postgres 15 and 17), rehearsed on a restored copy with row-count comparison; (5) Instagram stays frozen until the owner approves each change.
Steps: D0 inventory and the jobs ADR (no code); D1 webhook receiver and token store in the SaaS API; D2 WhatsApp; D3 Facebook; D4 campaigns, leads and the staff dashboards as native `/platform` pages; D5 Instagram last; D6 per channel cutover with backup and rollback; D7 data migration; D8 remove the proxy, SSO bridge and mapping, keep Many idle 2 to 4 weeks, then archive and rotate secrets.
- Exit: Many stopped; every channel runs on Business Mind through the watch period.

### Phase E: hardening before public launch
Backup restore drill on a clean machine, offsite backup copy, NTP on the staging VM, alerting, security review, load check, one-week soak with test traffic, written test report. Overlaps C and D.

## 7. Not covered
Mobile apps, a public marketing site, multi-language content, invoices and tax handling, a customer support desk, choosing a payment provider.

## 8. Not yet traced (check at the start of the phase that needs it)
Contacts, automations and analytics pages (C); entitlement enforcement outside quotas (B1); whether an SMTP mailer already exists (A5); the two availability flags (A2); Many Celery schedules and the exact table list (D0).
