> Written before ManyOsirisChat was removed. Steps and names that refer to it no longer apply.

# Flags-on walk: how to repeat it (local, no secrets, no Meta)

Purpose: check the single-app frontend with the identity flags on. Flags are OFF by default.
Never put key values, passwords or tokens in this file, in a commit or in a chat message.

## 1. Turn the flags on (local `.env.unified`, git-ignored)

SaaS: `IDENTITY_V2_ENABLED=true`, `SSO_ISSUER_ENABLED=true`, `MANY_PROXY_ENABLED=true`.
Many: `SSO_ASSERTION_ENABLED=true`. Keys: the dev key recipe in `docs/RUNBOOK-DEV.md` (Identity and SSO).
Then `scripts/dev-up.sh up` (it restarts nginx after `up -d`, see RUNBOOK-DEV F1).

## 2. Signed-out smoke check (scripted)

```bash
scripts/flags_smoke.sh on    # flags on: three routes answer 401 or 403
scripts/flags_smoke.sh off   # flags off: the same routes answer 404
```

`SAAS_API` overrides the host (default `http://saas-api.localhost:8080`). Written but not run in the cloud
container that wrote it (no Docker there): treat the first local run as its own test.

## 3. Mapping one organization to a Many workspace (manual, by design)

Nothing in the API sets `tenants.many_workspace_id` or `workspaces.saas_tenant_id`; the proxy answers
"not available" for an organization without it. Use `scripts/identity_migrate.py` (it sets both sides,
refuses on conflict, and `verify-mapping` checks them).

## 4. Click-through by role (manual)

Sign in as Owner, Admin, Manager, Agent, Viewer and platform staff, one at a time, and check:

| Area | Owner | Admin | Manager | Agent / Viewer | Staff |
|---|---|---|---|---|---|
| Sidebar | all client items | all | no WhatsApp | no WhatsApp | Instagram, platform |
| WhatsApp (tabs, QR codes, welcome message) | yes | yes | refused page | refused page | yes |
| Facebook, Automations | yes | yes | yes | read only | yes |
| Team, Reset 2-step | yes (not on an Owner row) | no button | no | no | yes |
| Inbox | yes | yes | yes | yes | needs a membership |

The browser console should show no 403 on `/members` for Manager, Agent and Viewer.

## 5. Known facts (checked in the code)

- `SSO_RETURN_ALLOWLIST` and `/api/v1/sso/authorize` serve only a redirect-based flow for Many's own
  dashboard callback. The SaaS web app reaches Many through the proxy (`/api/v1/many/...`), which does
  not use that callback. Leave the list empty unless you use the redirect flow.
- Staff can create an organization (`POST /platform/tenants`, no owner is attached). There is no API
  that creates a Many workspace or an Owner: owners come from the invite flow ("invite a Manager, staff
  promotes") and workspace mapping is the manual step in section 3.
- Staff cannot permanently delete a channel, and cannot act in an inbox without a membership
  (`docs/IDENTITY-DESIGN.md`, dated note).
