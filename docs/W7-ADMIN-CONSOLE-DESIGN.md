# W7: trim the staff console, and make the assistant a guide (BUILT 2026-12-09)

Status: BUILT on branch `claude/w7-admin-console` after the owner approved it with all four decisions at their recommended values (support view = staff act as themselves plus a banner; Create client only under Shortcuts; Signups page now; no page retired). The owner also widened the assistant: it must guide people, answer questions about the app and any feature, give advice, and help new organizations get connected. What was built and what differs from the plan is in the section "What was built" at the end. The text below is the original design note. Plan source: `docs/WATI-PARITY-PLAN.md` section W7 ("Staff console keeps: support, plans and quotas, audit, abuse controls, platform health. Create-client and bot-management screens become optional shortcuts.").

## Why
After W1 (self-signup), W2 (clients own bots), W3 to W5 (clients run their channels and automations) and W6 (assistant), staff no longer run daily operations for clients. The console should lead with supervision and support, and stop presenting "create a client" and "manage this bot" as the main work.

## What exists today (read from the code, not run)
- Sidebar (`lib/app-header.tsx`, platform mode), in this order: Members, Bots, Organizations, Change requests, Channels, Operations, then the Many and channels group (Many overview, Leads, Messages, Logs, Instagram), then "Organization workspaces".
- Pages under `app/platform/`: audit, bots, change-requests, channels, clients/[id], instagram (7), leads, logs, many, members (2), messages, operations; root `page.tsx` = Organizations (create client, plan, quota overrides).
- Staff API `app/platform/router.py`: `/me`, `/quotas`, `/tenants` (list, create, patch, plan, quota-overrides, bot create/delete), `/bots/{id}/pause`, `/operations/jobs` (+retry/cancel), `/analytics`, `/audit`, `/onboarding` (+csv).
- Support access: **no impersonation exists** (`platform/staff.py`: staff act as themselves, no membership needed). "View as" is today "open the organization's workspace as staff".

## Proposed navigation (labels only change; no route is removed)
| Group | Items | Notes |
|---|---|---|
| Supervise | Organizations (health and plan at a glance), Audit, Operations (jobs, platform health) | landing page = health summary, not a create form |
| Plans and limits | Plans and quotas (per-organization plan, overrides, usage vs limit) | reuses `/quotas`, `/tenants/{id}/plan`, `/quota-overrides` |
| Abuse and support | Signups review (W1 queue, disposable-domain hits, rate-limit trips), Pause bot, Open workspace (support view) | reuses `/onboarding`, `/bots/{id}/pause` |
| Shortcuts (collapsed) | Create client, Bots (staff list), Members, Change requests, Many and Instagram staff pages | still work; hidden by default behind a "Shortcuts" section |

Decisions for the owner are at the end.

## Support access (the one real design question)
- Keep: staff open a client workspace as themselves (current behaviour). Every action is already attributed to the staff user in the audit log.
- Do NOT build impersonation ("act as the client"). It would mix identities in the audit trail and the Many token exchange. If the owner wants a "view as" later, it must be a separate, read-only, time-boxed, audited mode with its own security review.
- Add a visible banner in the workspace when a staff user is inside a client organization they do not belong to ("Support view: actions are logged as you"). Small web change; no API change.

## Plans and quotas page
- One table: organization, plan label, bot count and message use vs limit, overrides, assistant questions (counted as messages, W6), last activity. Edit plan and overrides inline using the existing endpoints. The numbers in `app/quotas/plans.py` stay placeholders until billing (ADR-008) is decided.

## Abuse controls
- Read-only list of recent signup blocks (disposable email, rate limit, unverified) from existing W1 data and audit events; actions limited to existing ones (pause bot, suspend organization via `PATCH /tenants/{id}`).
- No new automatic banning. Anything new that blocks people needs its own note.

## Platform health
- Show job queue state (`/operations/jobs`), failed jobs, and the "Many unavailable" signal the proxy already raises (`MANY_UNAVAILABLE`). No new monitoring stack.

## What changes in code (estimate when approved)
- Web only, mostly: `lib/app-header.tsx` grouping and order, platform landing page, a Plans and quotas page (new view over existing endpoints), a Signups review page, the support-view banner. Page titles in `lib/page-title.tsx`.
- API: none required; optional read-only aggregate for the landing summary if the existing endpoints are too chatty.
- No migration. No Many change. No frozen Instagram file touched (the staff Instagram pages are only regrouped, not edited).
- Tests: Playwright with mocked API for the nav order, shortcuts section, banner, plans table; existing platform API tests unchanged; role check that a non-staff user never sees `/platform` (already covered, re-run).

## Risks
- Staff muscle memory: nothing is deleted, only regrouped, so links and bookmarks keep working.
- Hiding "Create client" must not block support cases where staff really need it: it stays one click away under Shortcuts.
- Plans page edits real quotas: every change goes through the existing audited endpoints.

## Open decisions for the owner
1. Support view: keep "staff act as themselves + banner" (recommended), or also design a read-only "view as" later?
2. Should "Create client" stay visible on the landing page, or only under Shortcuts (recommended, since signup is self-serve)?
3. Is the Signups review list wanted now, or only after live signup traffic exists?
4. Any staff page to retire completely (Bots list, Change requests)? Default: none removed.


## What was built (2026-12-09)
Staff console (web only, no API change, no migration):
- Sidebar groups: Supervise (Organizations, Operations, Audit), Plans and limits (Plans and quotas), Abuse and support (Signups, Open a workspace (support view)), Shortcuts (collapsed; Create an organization, Members, Bots, Change requests, Channels, and the Many and Instagram staff pages). Nothing was removed; the section opens by itself when you are on one of its pages.
- Landing page keeps the organization directory; the create form is a collapsed "New organization (shortcut)" block (opens with `/platform?new=1`).
- New `/platform/plans`: plan and usage against the placeholder limits for every organization; "Change plan" uses the existing audited `PATCH /tenants/{id}/plan` with a required reason; "Limits" opens the organization page that already edits quota overrides.
- New `/platform/signups`: newest organizations, read-only. **Deviation from the plan:** blocked signup attempts (disposable email, rate limit) are not recorded anywhere today, so they cannot be listed; the page says so. Recording them is a small separate change (an audit event in the signup guard) that was not made here because it touches the signup path.
- Support-view banner when platform staff are inside an organization they are not a member of ("Everything you do here is logged as you"). No impersonation was built.

Assistant as guide (API + web, same flag `ASSISTANT_ENABLED`, still off = 404):
- New fixed product guide (`app/assistant/guide.py`): the menu map, the setup steps in order, and advice rules. A test fails if the guide names a page the web menu no longer has.
- New read-only tool `setup_status` (reuses the W1.4 onboarding view, derived from real data): which steps are done, whether the channel workspace is ready, email verified. The assistant walks a person through the next undone step with the menu path.
- **Access changed on purpose:** any active member can now ask for guidance and setup help. Reading analytics and automations, proposing a change and confirming it still need org-wide access plus `analytics.read` / `campaigns.read` / the Many route permission, exactly as in W6; confirm stays org-wide only (404 otherwise). Location-limited members get guidance but no data tools (tested).
- The Assistant now has a sidebar entry that appears only when the API says it is on for that person; the page offers setup and how-to questions to everyone and data questions only to people with data access.
- Limits unchanged: it only reads, proposals are signed and confirmed, per-user hourly limit, metered as plan usage.
- Not built: setup help for an organization with no bot yet (the model call is metered per bot, so it still answers "create a bot first" and points to Setup); the assistant never connects a channel itself (connecting needs the person's own Meta login), it only guides.

Tests: SaaS `test_assistant.py` 14 passed (3 new: guidance and setup_status for any member, location-limited member gets no data and no confirm, guide page names exist in the menu); with platform, onboarding and role-matrix tests 100 passed; Playwright W7 8 passed (mocked API), W6 4 passed; web tsc, eslint, logical-css, unit tests clean; `check_instagram_frozen.py` OK. The existing live-API Playwright specs `organizations.spec.ts` and `platform.spec.ts` were edited (open the collapsed create form first) and were NOT run, because they need a running API and database.
