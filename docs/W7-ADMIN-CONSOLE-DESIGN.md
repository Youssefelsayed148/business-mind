# W7: trim the staff console (design note, not built)

Status: DESIGN ONLY, written 2026-12-09. Nothing is built; W7 needs the owner's approval of this note. Plan source: `docs/WATI-PARITY-PLAN.md` section W7 ("Staff console keeps: support, plans and quotas, audit, abuse controls, platform health. Create-client and bot-management screens become optional shortcuts.").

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
