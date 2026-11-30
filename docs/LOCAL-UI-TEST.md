# Local UI click-through (no Meta, no outside calls)

Run on your machine with Docker, in dev mode (plain HTTP, so cookies work):
`cp .env.unified.example .env.unified` (fill locally, git-ignored), then `scripts/dev-up.sh up`.
Hosts: Many `http://localhost:8080`, SaaS web `http://saas.localhost:8080`, SaaS API `http://saas-api.localhost:8080`.
Do not use the production-shape stack for clicking: it forces secure cookies, so login over HTTP fails.
Record Pass/Fail and a screenshot for each row. Stop at the first Fail and report it.

## Throwaway accounts (neither UI has sign-up)

Run in Git Bash from the repo root, with the stack up. Pick a throwaway password (8+ characters).

```bash
dc() { docker compose -f docker-compose.unified.yml --env-file .env.unified "$@"; }
read -rs -p 'Throwaway password: ' PW; echo; export PW PLATFORM_STAFF_PASSWORD="$PW"
# SaaS platform staff. ENVIRONMENT=production for this one command only: the dev database is
# named "saas" and the script's development guard accepts only names ending _dev or _demo.
dc exec -e ENVIRONMENT=production -e PLATFORM_STAFF_PASSWORD saas-api \
  python -m scripts.create_platform_staff --email staff@example.com
# Many admin
dc exec -e PW many-api sh -c 'python -m app.scripts.create_admin --email admin@example.com --password "$PW" --name "Local Admin"'
unset PW PLATFORM_STAFF_PASSWORD
```

After row 1, create an organization under `/platform` (Organizations) before row 3.

| # | Where | Action | Expect |
|---|---|---|---|
| 1 | SaaS web | Open `/`, press Sign in, use the throwaway staff account | Platform console or dashboard opens, no error banner. There is no sign-up (`/register` goes to `/login`, ADR-021/022) |
| 2 | SaaS web | Log out, log in again | Back on the dashboard |
| 3 | SaaS web | Create a bot and add a short text knowledge item | Item shows as processed (needs an AI key or the stub model; "failed" with no key is expected, note it) |
| 4 | SaaS web | Open the Playground (bot Settings) and send a message; then the public widget | Playground: a reply or "not configured (no model key)". Widget: "not available" or a 409 until the bot is published; never a blank page |
| 5 | SaaS web | Open the inbox, the channels page and settings | Pages load. With the default flags (`MANY_PROXY_ENABLED` and `IDENTITY_V2_ENABLED` off) the channels page says "This page is not available yet." and has no connect buttons; that is expected. If connect buttons appear, do NOT click them (needs Meta) |
| 6 | Many | Open `/`, `/health` and `/api/openapi.json` | `/` shows the login page; `/health` and `/api/openapi.json` return 200. `/docs` is not routed at the edge |
| 7 | Many | Log in with the throwaway admin, open the dashboard | Loads; connect pages show Meta buttons (do NOT click) |
| 8 | Both | Open `http://localhost:8080/api/saas/x` | 403 with header `X-Edge-Deny: 1` (check in browser dev tools) |
| 9 | Both | Log out on one product | The other product's session is unaffected |
| 10 | Browser | Open dev tools Console on every page above | No uncaught errors. Expected red lines with the default flags: `401` `/auth/me` signed out; `404` `/summary`, `/team/members` and `/api/v1/many/...`; `503` Playground without a key; `409` widget with nothing published; `403` on the row 8 edge-deny URL (it is the check) |

Not testable here (needs public HTTPS and Meta): connect OAuth, webhook delivery, real messages and statuses,
templates, compliance callbacks. Those are the 6E cases on the VM staging (`docs/staging/6E-e2e-test-number.md`).
After changing a `NEXT_PUBLIC_*` value (for example the Many API URL), rebuild the dashboard with `docker compose -f docker-compose.unified.yml --env-file .env.unified build --no-cache many-dashboard`: `dev-up.sh up --build` reuses cached layers.
Stop with `scripts/dev-up.sh down` (no `--volumes`).
