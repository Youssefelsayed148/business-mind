# W1.1 Design note: self-serve onboarding

Status: DESIGN ONLY. No code, no migration, no test was written or run. Waiting for owner approval.
Branch `claude/w1-onboarding-design`. Part of `docs/WATI-PARITY-PLAN.md` (W1), ADR-025.
Paths are relative to `modules/saas/apps/api/app` (API) or `modules/saas/apps/web` (web) unless stated.

How to read: every statement comes from reading the code on 2026-12-08 (three read-only helper reads, key claims re-checked by me). "OBSERVED" = read at the file:line given. "UNVERIFIED" = not read or not confirmed. Nothing was run.

## 0. Findings that change the plan (read this first)

1. **A mail interface already exists.** `identity/mailer.py:24-55` has `MailMessage`, a `Mailer` protocol and a `ConsoleMailer` (sends nothing, bounded in-memory outbox, `console_outbox()` for tests). `get_mailer` raises for any backend except `console` (`:51-54`). Settings: `mailer_backend` and `public_base_url` (`core/config.py:67-68`). W1.2 therefore extends this; it does not invent a new interface. The comment in the file calls the provider "decision D4, still open".
2. **A token pattern to copy exists.** `identity/reset.py` (hashed 256-bit token, 30-minute life, single use, generic answers, per-IP and per-email limits) and table `password_reset_tokens` (`db/models/identity.py:275-289`).
3. **A rate limiter exists and is Postgres-backed** (`core/ratelimit.py:16-78`, table `rate_limit_counters`). `POST /auth/register` does not use it today (`auth/router.py:66-80`, `auth/service.py:56-95`).
4. **A new self-serve tenant has NO Many workspace.** `tenants.many_workspace_id` is nullable, "NULL until mapped" (`db/models/core.py:118-119`). No application code writes it (grep: only tests). The only writer is the offline staff command `scripts/identity_migrate.py map-apply` (header lines 9-15), which needs a Many workspace that already exists. Many has no route to create a workspace: `backend/app/api/routes_workspaces.py:13` has only `GET /workspaces/me`. So "linked to a Many workspace through the existing mapping" (W1.3 in the plan) is **not possible without new work or a manual staff step**. See decision D5.
5. **The two existing self-serve paths differ.** `POST /api/v1/tenants` (`tenants/router.py:68-83`, `tenants/service.py:40-57`) creates a tenant with plan `starter` (model default, `core.py:103-107`) and no bot. `POST /api/v1/provisioning/self-service` (`provisioning/router.py:27-47`, `provisioning/service.py:197-370`) creates plan `free`, one bot, an audit trail and an idempotency record. The web UI uses only the first (`app/app/page.tsx:126-151`); `api.selfServiceSignup` exists (`lib/api.ts:1180`) but nothing calls it. Starter allows 3,000 messages a month against 200 on free (`quotas/plans.py:21-22`), so the web path today gives a stranger the larger quota.
6. **A new client cannot do the onboarding steps today.** Bots, knowledge and playground are staff-only in the UI (`app/app/layout.tsx:20-26`, `knowledge/page.tsx:44-46`, `playground/page.tsx:101`) and in the API (`require_operator`, per the plan section 3). The existing "Your first assistant" checklist is shown to staff only (`app/app/[tenant]/page.tsx:54,295`). This is why the wizard cannot be finished before W2.
7. **No limit exists on the paid-AI path other than message counts.** Token and USD spend are uncapped by design (`quotas/plans.py:17`; `RagLimits` default is all `None`, `quotas/rag_contracts.py:1`, `rag.py:17-41`; `rag_plan_limits` default is an empty dict, `core/config.py:185`).
8. **Client IP is the leftmost `X-Forwarded-For`, unconditionally** (`core/ratelimit.py:81-86`). IP limits are only as good as the proxy overwriting that header. `DEPLOY.md:144` says Caddy does and the API must only be reachable through it; the API container runs plain `uvicorn` (Dockerfile:16 per helper). UNVERIFIED for the SaaS compose files.

## 1. Current signup path (OBSERVED)

| Step | Code | What happens |
|---|---|---|
| Web `/register` | `app/register/page.tsx:1-21` | Server redirect to `/login` (keeps a safe `?next=`). Same with the flag on or off. No signup UI. |
| Web `/login` | `app/login/page.tsx` | Form only. No register link. Reads `GET auth/config` only for `identity_v2` (forgot-password link). |
| Flag to web | `lib/api.ts:281-293` `authConfig()`; `auth/router.py:37` | Runtime call `GET /auth/config` returns `{self_serve_signup, ...}`. Only consumer: `app/app/page.tsx:34-49`. Failure counts as false. |
| `POST /auth/register` | `auth/router.py:66-80`, `auth/service.py:56-95` | Flag off: needs a valid invitation for that email, else 403 `INVITATION_REQUIRED` (`:63-83`). Flag on: no invitation check. Then 409 `EMAIL_TAKEN` if the email exists (`:84-85`, accepted enumeration trade-off, docstring `:57-60`). Creates `User` (no staff, Argon2id hash) and a session. No tenant, no membership, no email, no audit row, no rate limit. Password policy: length 8-200 only (`auth/schemas.py:8-15`). |
| `users` | `db/models/core.py:38-61` | Email is CITEXT unique. No verified column. No plus-address or dot normalization. |
| `POST /tenants` | see finding 5 | Flag check at `tenants/router.py:76`. Creator gets `Membership(role="admin")`, `org_role` NULL. |
| `POST /provisioning/self-service` | see finding 5 | Flag check at `provisioning/router.py:35`. Needs `client_name` and `bot_name`. Key `signup:{user_id}` so one tenant per user (replay returns the stored result, different payload gives 409). Existing membership gives 409 `ALREADY_PROVISIONED`. Plan `free`, `quota_overrides={"bots":1}` (`provisioning/service.py:284-290`). Does not set `many_workspace_id`. |
| Creator role | `tenants/service.py:45`, `provisioning/service.py:313`; `identity/roles.py:9-15` | Stored role `admin`, `org_role` NULL, so effective role is Admin, not Owner. Role `owner` exists in `ORG_ROLES` but no self-serve path assigns it. UNVERIFIED: how Owner-only actions (for example hard-deleting a channel, `channels/page.tsx:42`) treat a creator who is only Admin. |
| Tenant to Many workspace | finding 4 | Mapping is a 1:1 pair of columns (`tenants.many_workspace_id`, Many `workspaces.saas_tenant_id`), set offline by staff after both rows exist (`docs/IDENTITY-DESIGN.md` 4.1). A tenant with NULL cannot use any Many proxy route (`identity/many_router.py:186`). |

Net: with the flag on, a stranger can register, create an organization, and (via provisioning) get one free bot; they then cannot configure it, and they cannot connect a channel because there is no workspace.

## 2. Email verification

### 2.1 What exists
Section 0 items 1 and 2. There is no provider and no SMTP setting. Tests can read `console_outbox()`.

### 2.2 Sender interface (proposal, extends `identity/mailer.py`)
- Keep `Mailer.send(MailMessage)`. Add a new `kind` value `email_verification` (the field is a free string with a comment listing kinds, `mailer.py:22`).
- Add a `Literal` value per real backend to `mailer_backend` only when the owner picks a provider (D1). W1.2 ships only: `console` (exists) and `test` is NOT needed because `ConsoleMailer` already is the no-op/test sender.
- Message bodies never go to logs (already the rule, `mailer.py:36-38`). Links are built from `PUBLIC_BASE_URL`, never from the request Host (`mailer.py:59-61`).
- A send failure must not fail signup: the user is created, the response says "we sent an email", and resend is available. Failure is audited (kind only).
- Safety guard (new): if `self_serve_signup` and `email_verification_required` are both on and `mailer_backend == "console"` outside test/dev, startup refuses (same pattern as the existing validator at `core/config.py:269`). Otherwise real users could never verify.

### 2.3 Token design (copy of the reset pattern)
- New table `email_verification_tokens`: `id`, `user_id` FK cascade, `email` (the address the token was issued for), `token_hash` unique (SHA-256), `expires_at`, `used_at`, `created_at`, index on `user_id`.
- Token: `generate_session_token()` 256-bit; only `hash_token` stored (`auth/security.py`). Life: 24 h (placeholder, setting). Single use. Issuing a new token marks older unused tokens used (as `reset.py:62-65`).
- Confirm: `POST /api/v1/auth/verify-email {token}`. The emailed link opens a web page that POSTs; a plain GET must not consume the token (mail scanners prefetch links). Locks the row `FOR UPDATE`, checks `used_at`/`expires_at`, and that `users.email` still equals the token's `email`, then sets `users.email_verified_at` and `used_at`, and writes an audit row. Wrong, used or expired token: one generic 400 `INVALID_VERIFICATION_TOKEN`.
- Where verified is stored: new column `users.email_verified_at timestamptz null`.
- Existing users: the migration backfills `email_verified_at = created_at` for all current rows so nothing changes for them. Invited users who set a password through an invitation link have proven control of the address; mark them verified at accept (UNVERIFIED which function; `identity/team.py:408` and `tenants/service.py:240-322` are the candidates).

### 2.4 What an unverified user may do
Recommended default (decision D3): **allowed** to sign in, see the empty workspace and the wizard, and edit non-costly settings. **Blocked server-side** (one dependency `require_verified_email`) on anything that can spend AI or reach others: knowledge ingest and embeddings, playground, publishing a widget / widget answering visitors, connecting channels, inviting teammates, and any campaign send. Blocked response: 403 `EMAIL_NOT_VERIFIED`, which the UI turns into the "verify your email" state. The public widget must also stay unavailable for an unverified tenant's bot (`widget/service.py` `require_available`, UNVERIFIED exact hook). Enforcement is behind flag `email_verification_required` (off: nothing changes).

### 2.5 Resend and limits (all numbers are placeholders in settings)
- `POST /api/v1/auth/verify-email/resend` for the signed-in user (no email in the body, so it cannot be used to mail strangers).
- Per user: 60 s cooldown, 5 per day. Per IP: 10 per hour. Keys `verify-resend-user:{id}`, `verify-resend-ip:{digest}` via `core/ratelimit.py`. Over the limit: 429 `RATE_LIMITED`. Already verified: 200 with the same wording.
- Verify attempts: per-IP limit on `verify-email` (as `reset-confirm-ip`).

### 2.6 Provider options (OWNER DECISION D1, none chosen)
Generic SMTP relay (any host); Amazon SES; Postmark; SendGrid; Mailgun; Resend. Trade-offs to weigh: deliverability to Egyptian mailbox providers, price at the expected volume, data residency, whether a DKIM/SPF/DMARC setup on the sending domain is available, and API versus SMTP (SMTP keeps the code provider-neutral: one `smtp` backend, host/credentials from environment, no vendor SDK). Credentials never enter the repo; they would be supplied through the environment (not read or printed here).

## 3. Abuse and cost limits

### 3.1 Signup rate limits (new, active only when `self_serve_signup` is on)
Today none (finding 3). Proposal, all placeholders:

| Key | Limit | Why |
|---|---|---|
| `register-ip:{digest}` | 5 per hour | one address creating many accounts |
| `register-email:{email lower}` | 3 per hour | repeated attempts on one address |
| `register-global` | 200 per hour platform-wide (circuit breaker) | distributed attack; excess gets 429 `SIGNUP_BUSY`, audited, staff alerted through the existing audit view |
| `provision-ip:{digest}` | 5 per hour | the tenant-creation call |

Rules: counters commit independently so failures count (as `auth/router.py:60`); IP is stored as the existing `ip_digest` (`identity/login.py:37-39`), never raw. With the flag off, the invitation path of `register` is untouched (no new limit), so flag-off behaviour is identical. `EMAIL_TAKEN` enumeration: keep the 409 (accepted by ADR and the UI needs it); the per-email and per-IP limits bound probing (D8).

### 3.2 Disposable domains
No list or filter exists in the repo (helper grep). Proposal (D2): a small reviewed static file `core/disposable_domains.txt` plus a unit-tested matcher, applied at register and at resend, behind flag `signup_block_disposable` (default off, owner turns on). Error is a generic 422 "use a work or personal address that can receive mail". No call to any third-party service (privacy rule). The list is a placeholder and needs an owner-approved source and a refresh process (D2).
CAPTCHA/proof-of-work is a separate owner option (D9); not part of the default.

### 3.3 Cost: what stops an anonymous signup burning AI money
Path today (flag on): register, create tenant, create bot, upload documents (embeddings, metered but uncapped), publish widget, anonymous visitors chat.
Existing stops (OBSERVED by helper, line refs in its report): `QUOTA_EXCEEDED` 429 on `monthly_messages` for the public widget (`widget/service.py:361-362`, `chat/streaming.py:414-415`), per-IP widget session limit 10/min (`core/config.py:166`), per-session message limit 20/min (`:168`), per-bot daily cap 500 (`:171`), pages and upload caps from the plan (`knowledge/service.py:43`, `knowledge/ingest.py:49`, UNVERIFIED detail). The playground is not counted against message quota (`quotas/rag.py:44-48`).
Gaps: no token or USD cap; one person can mint unlimited accounts; `POST /tenants` gives `starter`.
Proposal:
1. W1.3 routes the web through provisioning only, plan `free`; `POST /tenants` under the flag also sets plan `free` (small fix, tested flag-off first).
2. Verification gate (2.4) before anything spends AI.
3. W1.5: set `rag_plan_limits["free"]` (monthly tokens, embedding tokens, OCR pages, documents, chunks, storage) to placeholder values so the free plan has a token ceiling. Numbers stay placeholders; the owner picks the real ones with ADR-008.
4. Free plan counters from `quotas/plans.py:21`: 1 bot, 2 seats, 25 pages per bot, 5 MB upload, 200 messages a month, 100 contacts, 1 channel connection, 0 sentiment runs. All placeholders, unchanged by this note.
5. Global signup breaker (3.1) bounds worst-case total free tenants per hour.

### 3.4 Flag behaviour
`self_serve_signup` stays `False` by default (`core/config.py:31`). Every new behaviour has its own flag, default off: `email_verification_enabled` (issue and send tokens), `email_verification_required` (gate costly actions), `signup_block_disposable`, `onboarding_wizard_enabled` (web). With all off, behaviour equals today.

## 4. Empty workspace and setup wizard

### 4.1 What a new customer sees today (OBSERVED, web helper)
Login lands on `/app`; with one membership they open `/app/[tenant]`, "Overview" (`app/app/[tenant]/page.tsx`): KPI cards at zero, "No conversations yet" text, the channels card. Sidebar: Overview, Conversations, Contacts, Insights, Channels, Facebook, Automations (WhatsApp for admin); "Bots" is staff-only (`lib/app-header.tsx:137-146`). Channels shows "No Facebook Pages connected yet" / "No WhatsApp numbers connected yet" (`channels/page.tsx:73,94`). No client wizard, stepper or setup component exists; the only checklist is staff-gated; `Wizard` in whatsapp campaigns is unrelated.

### 4.2 Wizard (W1.4), steps and dependencies
Server state is one small table (section 5). Completion is **derived** from real data (bot exists, knowledge present, channel connected) so it cannot drift; the table stores only skips, dismissal and completion time. Skippable: every step can be skipped and reopened. Resumable: state is per organization on the server, so any admin on any device resumes. Visible to admins only.

| # | Step | Needs | Depends on | State until then |
|---|---|---|---|---|
| 1 | Confirm business name and assistant name | org name and bot from signup | nothing. NOTE: no endpoint renames an organization today (`tenants/router.py:107-117` only edits retention) and bot rename is staff-only | Read-only confirmation in W1.4; rename arrives with W2 (bot) and a tiny tenant-name endpoint (D6) |
| 2 | Connect channels | mapped Many workspace, admin role | **W3.5** (one Meta channels page) and finding 4 (workspace mapping, D5) | "Available after your workspace is activated" (locked) |
| 3 | Add documents | client access to knowledge, verified email | **W2** (`client_owned_bots`) | locked, explains why |
| 4 | Create / name the bot | client bot create/edit | **W2** (a first bot already exists from provisioning, so the step is "review") | review-only before W2 |
| 5 | Test it | client playground, verified email | **W2** | locked |

So the **shell, progress storage, skip/resume, locked-state rendering and the verify-email step can be built first (W1.4)**; steps 2 to 5 get real actions later, in W2 and W3.5, without changing the shell. This matches the plan ("wizard shell first, finished last").

## 5. Data model, flags, migrations

New objects (additive only):
| Object | Change | Phase |
|---|---|---|
| `users.email_verified_at timestamptz null` | new column; backfill existing rows to `created_at` | W1.2, migration `0039_email_verification` |
| `email_verification_tokens` | new table (2.3) | W1.2, same migration |
| `onboarding_state` | `tenant_id` PK FK cascade, `skipped_steps jsonb`, `dismissed_at`, `completed_at`, `updated_at` | W1.4, migration `0040_onboarding_state` |
| Disposable list | file in repo, not a table | W1.3 |
| Rate-limit keys | rows in existing `rate_limit_counters`, no schema change | W1.2/W1.3 |

Settings/flags (all default off or conservative): `email_verification_enabled`, `email_verification_required`, `signup_block_disposable`, `onboarding_wizard_enabled`, TTLs and limits listed in 2.3, 2.5, 3.1. `GET /auth/config` exposes the booleans the web needs.

Migration ordering: head is `0038_grant_location_scope` (checked: it is the only revision no other file names as `down_revision`; I did not run `alembic heads`). One head only: `0039` revises 0038, `0040` revises 0039. Open PRs #43 to #48 were not inspected for migrations (UNVERIFIED); before each migration PR, run `alembic heads` on a throwaway DB and rebase the number if another branch took 0039. W2/W3 migrations must be sequenced after these or renumbered by whoever merges second. Every migration gets up/down/up test.

## 6. Test plan (throwaway DB only)
Rules: `APP_ENV=test`, `TEST_DATABASE_URL` set explicitly and its host/name printed first (CLAUDE.md rule 2). No real email, Meta or OpenAI call; mailer is `console`.
Flag-off first (must pass unchanged): `register` without invitation still 403; `/register` still redirects; `POST /tenants` and provisioning still 403; no new rate-limit key written; existing suites untouched.
Flag-on:
1. Signup happy path: register, session, provisioning creates free tenant, bot, admin membership, audit rows; plan is `free` on both paths.
2. Duplicate email: 409 `EMAIL_TAKEN`, also with different case (CITEXT).
3. Rate limit: 6th register from one IP within the hour gives 429; per-email limit; global breaker; counters survive a failed request.
4. Isolation: two fresh signups A and B; A cannot read or write B's tenant, bot, knowledge, conversations (IDs guessed, 404); quotas counted per tenant; B's verification token cannot verify A.
5. Verification: token single use, expiry, wrong user, tampered, prefetch (GET) does not consume; resend cooldown and daily cap; old tokens die on resend; unverified user gets 403 `EMAIL_NOT_VERIFIED` on ingest, playground, widget answer, channel connect, invite; verified user passes.
6. Disposable: listed domain refused, normal domain accepted, flag off accepts.
7. Cost: free tenant hits `monthly_messages` 429 at the placeholder number; token ceiling test in W1.5.
8. Startup guard: both flags on with `console` mailer in non-test mode refuses to start.
9. Migration 0039/0040 up-down-up and backfill check.
10. Web (Playwright, mocked API like `b4-dashboards.spec.ts`): flag off shows today's pages; flag on shows signup, verify, wizard; locked steps; RTL screenshot fixture; mobile width.
11. `python scripts/check_instagram_frozen.py` clean in every PR.

## 7. Decisions needed from the owner (recommended default first)

| # | Decision | Recommended default |
|---|---|---|
| D1 | Email provider | Provider-neutral `smtp` backend; you choose the host (SES, Postmark, etc.) later. Until then `console` and the flag stays off. |
| D2 | Disposable-domain policy | Static reviewed list, on by default once launched, generic error; you approve the list source. |
| D3 | Verify before first login, or before first costly action | Before first costly action (login allowed). Less friction; cost is still protected server-side. |
| D4 | Signup limits | The 3.1 table as placeholders; you tune after seeing real traffic. |
| D5 | How a new tenant gets a Many workspace | W1 does not create one: channel step shows "activation pending" and staff map it with the existing command; real automation is decided with W3.5 (needs a new Many endpoint, a Many-side edit, so a separate approval). |
| D6 | Organization rename endpoint | Add one small admin-only `PATCH` (name only) in W1.4. |
| D7 | Creator role | Make the self-serve creator `owner` (`org_role="owner"`) in W1.3; today they are only Admin. Needs your OK because it changes who can do Owner-only actions. |
| D8 | Keep `EMAIL_TAKEN` 409 | Keep (existing accepted trade-off), rely on limits. |
| D9 | CAPTCHA | Not in W1; revisit only if the limits prove insufficient. |
| D10 | Free plan numbers and token ceiling | Keep placeholders; real values with ADR-008 (billing, still open). |
| D11 | Web path | Use provisioning only (free plan, one bot, idempotent); retire the "create organization" form's use of `POST /tenants` when the flag is on. |

## 8. Proposed order and size of W1.2 to W1.5
Sizes are rough estimates of a branch with tests, not promises.
1. **W1.2 Email verification and sender** (medium, about 400-600 lines plus tests): migration 0039, token service, verify and resend endpoints, `require_verified_email`, mailer kind, startup guard, flags. No provider needed (console). Flag off.
2. **W1.3 Signup path** (medium): register limits, disposable list, global breaker, provisioning-only web path, free plan on `POST /tenants`, creator role per D7, `/register` page (see section 9), `GET /auth/config` additions. Workspace mapping stays manual (D5).
3. **W1.4 Wizard shell** (medium to large, web-heavy): migration 0040, `onboarding_state` endpoints, shell, steps with locked states, empty-workspace home, verify-email pages.
4. **W1.5 Quotas on the free plan** (small): `rag_plan_limits["free"]` placeholders, tests that every counter in `plans.py:21` is enforced or explicitly listed as not enforced (`upload_file_mb` usage snapshot is a constant 0, `quotas/service.py:154`), surface "used of limit" in the wizard.
W1.2 and W1.3 can be one session each; W1.4 depends on W1.2 (verify step) and D5/D6; W1.5 can run after W1.3 in parallel with W1.4. Nothing starts before you approve this note.

## 9. UI requirements (added at the owner's request, relayed through another session; confirm it is wanted)

### 9.0 Conventions to reuse (from `docs/UI-INVENTORY.md` and `docs/PHASE-4-PLAN.md` 12.4-12.6, plus the web read)
- Shell: Next 16 app, `app/app/layout.tsx` guard, `lib/app-header.tsx` sidebar and drawer, auth screens use `app/auth-screen.css` and `lib/auth-brand.tsx` (as `login`).
- Components: `lib/ui.tsx` (`PageHeader`, `Field`, `Button`, `LinkButton`, `Notice`, `Empty`, `Loading` seen used at `app/app/page.tsx`; `DataTable`, `StatusBadge`, `Dialog`, `Toast`, `Tabs`, `ConfirmAction` per PHASE-4-PLAN 12.4, UNVERIFIED that each still exists).
- Theme: `app/tokens.css` only (light/dark), no Tailwind, new CSS in a screen file (for example `app/onboarding-screen.css`), logical properties only (`scripts/check-logical-css.mjs` enforces).
- Language: English interface; no i18n framework (`app/layout.tsx:16` `lang="en"`). Arabic UI is a later phase (PHASE-4-PLAN P4). Therefore copy lives in one `lib/onboarding-copy.ts` map of keys (`signup.title`, `verify.sent`, ...) so a catalog can replace it mechanically. User-entered text gets `dir="auto"`; emails, URLs and numbers `dir="ltr"` inside RTL text.
- Shared states (PHASE-4-PLAN 12.6): loading, empty (one sentence, one action), error (plain, retry, no raw codes), forbidden. Mobile below 760px uses the existing drawer; targets at least 2.75rem.
- Accessibility baseline for every screen: visible labels through `Field`, errors in an `aria-live` region and linked by `aria-describedby`, focus moves to the heading or first error on step or state change, full keyboard use, no colour-only status (icon + text), contrast from tokens.

### 9.1 Screens
| Screen | Route | Who sees it | Fields | States | Copy keys (examples) | Arabic / RTL | Mobile |
|---|---|---|---|---|---|---|---|
| Signup | `/register` (replaces the redirect only when `self_serve_signup` on; flag off keeps today's redirect) | anonymous | email (`autocomplete=email`), password (`new-password`, show/hide, "8+ characters"), business name, assistant name (default suggested), terms/privacy consent link to `/terms` `/privacy` | loading on submit; error: email taken (with sign-in link), rate limited ("try again in N minutes"), disposable domain, weak password, busy (`SIGNUP_BUSY`); success goes to verify-pending; flag off: redirect | `signup.title`, `signup.error.email_taken`, `signup.error.rate_limited` | Arabic names allowed in business/assistant name (`dir="auto"`); email and URL `ltr`; layout logical | single column, sticky submit |
| Verify pending | `/verify-email/pending` | signed-in unverified | none; "Resend" button, "Change email" is NOT offered (not designed) | idle; resend cooldown with countdown text; sent; rate limited; already verified redirects to wizard; mail not configured (staff-facing message hidden from users: generic "contact support") | `verify.pending.title`, `verify.resend.cooldown` | email shown in `ltr` span | full-width button |
| Verify result | `/verify-email?token=` | anyone with the link | none; page POSTs the token on load or on button press (D: button press, avoids scanner consumption) | loading; success (continue to wizard); invalid/expired (offer resend if signed in, else sign in); already used | `verify.success`, `verify.invalid` | n/a | n/a |
| Resend | inside Verify pending and a banner on every `/app/*` page for unverified admins | signed-in unverified | none | as above | `verify.banner` | banner text logical alignment | banner collapses to one line + link |
| Wizard shell | `/app/[tenant]/setup` (stepper + panel) | org admins (others see "ask your admin" or nothing) | none at shell level | loading; error; all done; dismissed (reopen from home); `onboarding_wizard_enabled` off hides everything | `setup.title`, `setup.progress` | stepper is an ordered list, chevrons flip with direction | stepper becomes "Step 2 of 5" header with a select |
| Step 1 Business and assistant | `/app/[tenant]/setup?step=profile` | admin | read-only names in W1.4; editable after D6/W2 | done; locked-edit note | `setup.profile.*` | names `dir="auto"` | one column |
| Step 2 Connect channels | `?step=channels` | admin | none; links to Channels page / W3.5 flow | **locked** until workspace mapped and W3.5; done when a connection exists; skipped | `setup.channels.locked_until_workspace` | channel names with icon and text | cards stack |
| Step 3 Documents | `?step=documents` | admin | upload (W2) | **locked until W2** and verified email; done when knowledge present | `setup.documents.locked_until_w2` | file names `dir="auto"` | button above list |
| Step 4 Assistant | `?step=bot` | admin | review/edit name, greeting (W2) | review-only before W2 | `setup.bot.*` | greeting `dir="auto"` | one column |
| Step 5 Test | `?step=test` | admin | one test message box (W2 playground) | **locked until W2** and verified email; success shows an answer with sources | `setup.test.*` | answer text `dir="auto"` | full-width input |
| Empty-workspace home | `/app/[tenant]` | all roles; checklist card admins only | none | zero data: KPI zeros replaced by one "Finish setup (2 of 5)" card with the next step; dismissed state shows normal overview; non-admin sees plain empty text | `home.setup_card.*` | logical alignment | card first, KPIs below |

Every screen: UNVERIFIED are exact component props and CSS class names (not read); the design only fixes behaviour. Visual mockups and screenshots are not part of this note and are proposed for W1.4 under PHASE-4-PLAN's mockup approach.

## 10. Risks and open items
- D5 is the largest: without a workspace, "connect channels" cannot work for strangers; it needs an owner choice and probably a Many-side change (separate approval; never an Instagram file).
- IP limits depend on the proxy overwriting `X-Forwarded-For` (finding 8); verify SaaS deploy files before relying on them.
- `rag_plan_limits` could be set by the live environment through env; not read (secrets rule), so the deployed value is UNVERIFIED.
- No provider means verification cannot go live; the build stays flagged off (ADR-025 already says this gates real launch).
- Nothing here authorizes enabling any flag, a deployment, or a live Meta/OpenAI/email call.
