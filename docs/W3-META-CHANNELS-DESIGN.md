# W3: one Meta organization, three channels (result note)

Branch `claude/w3-meta-channels`. Flag `INSTAGRAM_WORKSPACE_SCOPING` (default off). Plan: `docs/WATI-PARITY-PLAN.md`, "W3".

## What was wrong
The frozen Instagram routes (`/instagram/*`) and `routes_campaigns.py` are not workspace scoped: the list shows every workspace's accounts, and campaigns use the `default` workspace. Client logins are already kept out of them by `core/client_scope.py`. Facebook and WhatsApp were scoped in an earlier phase.

## What was built (frozen Instagram files untouched; `scripts/check_instagram_frozen.py` OK)
- `backend/app/api/routes_org_channels.py`, prefix `/org-channels`, every route 404 while the flag is off:
  - `GET /accounts`: Instagram, Facebook and WhatsApp of the caller's workspace in ONE shape (`id, platform, name, status, health, ai{...}, token_expires_at, updated_at`; health is `healthy | needs_reconnect | disconnected | erasing`).
  - Instagram: `GET/DELETE /instagram/accounts/{id}`, `GET .../health`, `GET .../media`, `PATCH .../ai-settings`, `GET /instagram/connect/start`, `POST .../reconnect`.
  - Workspace from `X-Workspace-Id` and membership; another workspace's id answers 404, a non-member 403, a missing header 400; mutations need `manage_accounts` / `disconnect_accounts` in that workspace.
- `core/client_scope.py`: `/org-channels` added to the client allowlist (the pinned constant in `tests/test_sso_guard.py` updated). Prefix is not `/meta...` because `/meta` is a denied prefix.
- `routes_campaigns.py` list/create and the dev `routes_meta.py` mock-connect: with the flag on AND `X-Workspace-Id` sent, use that workspace (membership checked); otherwise exactly today's behaviour (default workspace).
- SaaS API proxy allowlist (`identity/many_routes.py`): 8 org entries for `/org-channels/...` (`channels.read`, `channels.connect`, `channels.disconnect`). This is the only SaaS API change.
- SaaS web `/app/{org}/channels`: new Instagram card (health badge, Turn AI on/off, Reconnect, Disconnect, Connect Instagram) above the Facebook and WhatsApp cards; admin acts, others read only; hidden while Many answers 404 (flag off).

## Tests (exact results in MERGE-PROGRESS "Last session")
- `backend/tests/test_org_channels.py` (9): flag off 404; unified list scoped and one shape; cross-workspace 404 on every Instagram route; non-member 403 / missing header 400; own detail, health, AI settings; disconnect; viewer cannot mutate; campaigns follow the header only with the flag on.
- `tests/test_sso_guard.py`: pinned allowlist updated; every route still classified.
- SaaS `tests/test_many_proxy.py` iterates the allowlist (69 passed with the new entries).
- Playwright `tests/w3-meta-channels.spec.ts` (5, mocked API).

## Known limits
- Connect callback (`/meta/connect/callback`) is the existing unauthenticated redirect and is unchanged; it reads the workspace from the Redis state that `/org-channels/instagram/connect/start` now writes. Not exercised live (no Meta test app yet).
- Instagram media listing is tested with the Meta call mocked only.
- The legacy `/instagram/*` list still shows all workspaces to staff; fixing it in place is a frozen-file edit and was not done.
- Instagram campaigns screen for clients is not part of W3.
