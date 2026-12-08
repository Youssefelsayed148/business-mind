# Wati parity plan (self-serve platform)

Status: PLAN, approved by the owner in conversation on 2026-12-08 (decisions below). No application code written yet.
Phases are named W0 to W7 so they do not collide with merge Phases 0 to 9 in `docs/MERGE-PLAN.md`.
Decisions are recorded as ADR-025 to ADR-027 in `modules/saas/DECISIONS.md`.
Progress is tracked in `docs/MERGE-PROGRESS.md` (block "Wati parity").

## 1. Goal
Today the platform is staff-run: staff create accounts, bots and channels; clients operate the inbox.
Target (like Wati): a customer signs up alone, connects Instagram, Facebook and WhatsApp as one Meta organization, builds a bot from their own documents, runs automations, and asks an AI assistant about their data. Platform staff become supervisors (support, plans and quotas, audit, abuse).

## 2. Owner decisions (2026-12-08)
| # | Decision | Record |
|---|---|---|
| 1 | Reverse ADR-021: self-service signup becomes the model (flag `self_serve_signup`, default stays off until W1 is ready) | ADR-025 |
| 2 | Reverse the staff-only part of ADR-009: a client admin owns bots, knowledge and playground; `is_platform_staff` stays for supervision | ADR-026 |
| 3 | Instagram joins WhatsApp and Facebook under one organization (workspace) model, **Option A: add, do not edit** (new org-scoped endpoints in a new file; no frozen file changes) | ADR-027 |
| 4 | Automations: extend what exists (comment-to-DM and campaigns), do not rebuild. Extra automation features are decided later | this plan, W4 and section 7 |
| 5 | Free plan exists (placeholder `free` tier); AI assistant comes after automations | this plan |

Still open (owner): ADR-008 billing and payment provider; email provider for verification (ADR-004 says none); Meta test app and test number before W3 is tested.

## 3. Findings that shape the plan (read from the code on 2026-12-08, not run)
- The signup path exists but is gated: `auth/service.py:63`, `tenants/router.py:76`, `provisioning/router.py:35` all check `self_serve_signup`.
- Bot control is gated by `context.require_operator()` (`core/tenancy.py:94`, staff only). Call sites: `bots/router.py` 5, `chat/router.py` 4, `embeddings/router.py` 5, `knowledge/router.py` 1, `tenants/data.py` 2, `tenants/deletion.py` 1. `_client_bot_out` hides widget locator, config and tone rules from non-staff.
- Facebook and WhatsApp routes use `require_workspace_permission` and `X-Workspace-Id`. Instagram does not:
  - `GET /instagram/accounts` and `/accounts/{id}` have no workspace filter (`routes_instagram.py:113-135`);
  - `routes_campaigns.py:51-75` list and create use a hard-coded workspace with slug `default`;
  - `routes_meta.py:183` mock connect falls back to `default`.
  The data model is already close: `instagram_accounts.workspace_id`, `campaigns.workspace_id` exist.
- Frozen files (`scripts/check_instagram_frozen.py`): `routes_instagram.py`, `routes_webhooks.py`, `instagram_token_tasks.py`, `instagram_token_beat_schedule.py`, `instagram_account.py`. `routes_campaigns.py`, `routes_meta.py`, `campaign_matcher.py` are not on the list.
- Automations that already work: Instagram comment-to-DM (keywords, match type, target post, cooldown, follow-gate, public comment reply, AI continuation and handoff), Facebook comment-to-DM, WhatsApp template campaigns. The SaaS `/automations` page is read-only and shows no Instagram to clients.
- To verify in W3.1 (not yet checked): whether `backend/app/core/client_scope.py` stops client logins from reaching the unscoped Instagram routes. Until verified, treat them as a tenant-isolation risk.

## 4. Rules for every W phase
Same as `CLAUDE.md`: plan first and wait for OK; feature branch and draft PR; every new behaviour behind its own flag, OFF by default, and tested with the flag off first; throwaway DB only (`APP_ENV=test`, `TEST_DATABASE_URL` printed); no live Meta or OpenAI calls; no edit to a frozen Instagram file (run `scripts/check_instagram_frozen.py` in every PR); report with exact commands and results; update `MERGE-PROGRESS.md`; wait for "continue".
Scope note: `MERGE-PLAN.md` said new features wait until after Phase 8. The owner approved this plan anyway. W work is built and tested on branches behind flags and is not deployed or enabled before the owner decides the order against merge Phases 6 to 8.

## 5. Phases

### W0 Decisions and docs (this session)
Work: ADR-025 to ADR-027, this plan, progress block. Exit: owner has read them.

### W1 Self-serve onboarding
1. W1.1 Design note: signup flow, email verification, abuse limits (IP and email rate limit, disposable-domain list, per-plan cost caps), what an empty new workspace looks like.
2. W1.2 Email verification and an email sender behind an interface (provider is an owner decision; a no-op test sender for tests).
3. W1.3 Enable `self_serve_signup` path end to end: register, create workspace (creator = admin, linked to a Many workspace through the existing mapping), plan = free.
4. W1.4 Setup wizard in `modules/saas/apps/web`: name, connect channels, add documents, create bot, test it. Skippable and resumable.
5. W1.5 Quotas enforced on the free plan (`quotas/plans.py` values stay placeholders).
Tests: signup, duplicate email, rate limit, isolation between two new signups, flag-off behaviour unchanged.
Exit: a stranger can sign up on a test stack and reach a working empty workspace.

### W2 Client-owned bots and knowledge
1. W2.1 Table of every `require_operator()` call site with the new rule (client admin, client editor, staff only). Owner confirms the table.
2. W2.2 Add `require_org_admin()` (or similar) and a flag `client_owned_bots`; flag off keeps staff-only.
3. W2.3 Client bot view: show config and tone rules to client admins; remove `_client_bot_out` trimming for them. Confirm no secret lives in `config`.
4. W2.4 Web pages: create, edit, archive bot; knowledge upload; playground. Website import stays staff-run (ADR-006) until a guarded crawler is designed and reviewed.
5. W2.5 Staff-only stays for: organization deletion, data purge, and anything W2.1 leaves staff-only.
Tests: role matrix (admin, editor, viewer, staff, other tenant) for each changed route, allowed and forbidden.

### W3 One Meta organization (Instagram + Facebook + WhatsApp), Option A
1. W3.1 Verify the isolation findings in section 3 with a failing test written first (two workspaces, Instagram account of workspace A must not be visible to workspace B). Check `client_scope.py`.
2. W3.2 New file `backend/app/api/routes_meta_channels.py` (name proposed): org-scoped Instagram accounts list, detail, health, media, AI settings, disconnect and the connect start, all with `require_workspace_permission`. It reads the same tables; it does not import or edit frozen files.
3. W3.3 `routes_campaigns.py` (not frozen): replace the hard-coded `default` workspace with the caller's workspace behind flag `INSTAGRAM_WORKSPACE_SCOPING` (off = today's behaviour exactly). Same for the mock-connect fallback in `routes_meta.py`.
4. W3.4 One response shape for the three channels (id, platform, name, status, health, ai settings, last event) so the UI treats them the same.
5. W3.5 Web: one "Meta channels" page per organization with three cards and one connect flow, using the Many proxy; Instagram becomes visible to client admins (it is staff-only now). Role per card follows the same rule as Facebook and WhatsApp.
6. W3.6 Isolation tests across all three channels and two workspaces; the old unscoped routes stay closed to clients at the proxy/edge.
Exit: `check_instagram_frozen.py` clean; mock Instagram webhook still passes unchanged on a throwaway stack; a client sees only their own three channels.
Needs from owner: Meta test app and test number (no live tokens).

### W4 Unified Automations (extend, not rebuild)
1. W4.1 One Automations list per organization: Instagram and Facebook comment-to-DM campaigns and WhatsApp campaigns, with channel filter, status, run counts. Reads existing tables through the W3 scoped endpoints.
2. W4.2 Create and edit from that page by reusing the existing campaign forms and endpoints (Instagram comment-to-DM included, scoped by W3.3).
3. W4.3 Run log and on/off per automation using existing counters (`total_triggers`, `successful_sends`, `failed_sends`) and `automation_log`.
Extra automation features (triggers, conditions, actions, ordering, conflict warnings) are NOT in this plan yet; see section 7.

### W5 Automation upgrades
Deferred by the owner ("later"). To be planned after W4 with a short list of candidates (section 7).

### W6 AI assistant over the customer's own data
Read-only agent scoped to one organization: analytics, conversations, automations. Can propose changes; applying needs the customer's confirmation. Counted against plan quotas. No cross-tenant data, no write without confirmation. Needs its own design note and a security review before build.

### W7 Trim the admin console
Staff console keeps: support (view as, impersonation rules), plans and quotas, audit, abuse controls, platform health. Create-client and bot-management screens become optional shortcuts.

## 6. Order and dependencies
W0, then W1 and W2 (W2 can follow W1 in the same branch family), then W3 (needs the Meta test setup), then W4, then W6; W5 and W7 whenever the owner calls them. W3 can start before W1 if the owner prefers isolation first, because it is mostly independent.

## 7. Parked automation ideas (not approved)
Triggers: story reply, no reply after X time. Conditions: time of day, new or returning contact, tag. Actions: add tag, assign to staff, start follow-up. Safeguards: ordering, conflict and duplicate warnings, clone. Multi-step sequences, saved replies, routing, simple flow builder. A generic rule engine only if several of these share one need.

## 8. Risks
- Open signup invites abuse and AI cost: W1 limits and verification are a gate, not an extra.
- Instagram isolation gap exists today (section 3); W3.1 proves it before fixing.
- Frozen Instagram code: Option A avoids edits; if a task ever needs one, stop and ask (CLAUDE.md rule 3).
- Scope vs the live cutover: see the scope note in section 4.
- Client-visible bot config could expose prompts: W2.3 checks before showing.
