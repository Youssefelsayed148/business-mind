# W4: one Automations list per organization (result note)

Branch `claude/w4-automations` (base `claude/w3-meta-channels`). Flag `INSTAGRAM_WORKSPACE_SCOPING` (default off). Plan: `docs/WATI-PARITY-PLAN.md`, "W4". Extra automation features (triggers, flows, branching) are NOT in W4; they stay in W5 / plan section 7.

## What was built (frozen Instagram files untouched; `scripts/check_instagram_frozen.py` OK)
- `backend/app/api/routes_org_automations.py`, prefix `/org-channels/automations`, 404 while the flag is off (same `_require_enabled` as W3):
  - `GET ""` (optional `channel`): Instagram + Facebook comment-to-DM campaigns and WhatsApp campaigns of the caller's workspace in one shape (`id, platform, kind, name, account_id, account_name, status, enabled, triggers, sent, failed, updated_at`), from the existing tables and counters (`total_triggers`, `successful_sends`, `failed_sends`).
  - Instagram only (the id-based `/campaigns/*` routes are not workspace scoped): `POST /instagram`, `PATCH /instagram/{id}`, `POST /instagram/{id}/activate|pause`. They reuse the existing campaign services and check `Campaign.workspace_id` / `InstagramAccount.workspace_id`; another workspace's id answers 404.
  - `GET /{platform}/{id}/log` (limit 1-200): rows from `automation_log`.
  - Facebook and WhatsApp on/off reuse their existing workspace-scoped routes.
- SaaS API proxy allowlist (`identity/many_routes.py`): 6 entries (read: `campaigns.read`; create/edit/on/off: `campaigns.manage`). Only SaaS API change.
- SaaS web `/app/{org}/automations`: `lib/many-channels/automations-unified.tsx` (channel filter, status, run counts, on/off, run log, lean create form for Instagram). Admin+ can change; others read and open the log. While Many answers 404 (flag off) the old list shows unchanged.

## Tests
- `backend/tests/test_org_automations.py` (4): flag off 404; list scoped per workspace and filter; cross-workspace 404 on edit/on/off/log; counts and log.
- SaaS `tests/test_many_proxy.py` iterates the allowlist.
- Playwright `tests/w4-automations.spec.ts` (5, mocked API).

## Known limits
- Existing Instagram campaign form (staff screens) was not refactored; the org page has its own lean create form (name, account, post/keywords, reply). Edit of an existing automation is by API; the page has on/off and log.
- Facebook/WhatsApp creation still happens on their own Campaigns tabs (linked).
- Not exercised live (no Meta test app).
