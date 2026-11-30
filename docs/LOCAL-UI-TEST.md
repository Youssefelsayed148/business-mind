# Local UI click-through (no Meta, no outside calls)

Run on your machine with Docker, in dev mode (plain HTTP, so cookies work):
`cp .env.unified.example .env.unified` (fill locally, git-ignored), then `scripts/dev-up.sh up`.
Hosts: Many `http://localhost:8080`, SaaS web `http://saas.localhost:8080`, SaaS API `http://saas-api.localhost:8080`.
Do not use the production-shape stack for clicking: it forces secure cookies, so login over HTTP fails.
Record Pass/Fail and a screenshot for each row. Stop at the first Fail and report it.

| # | Where | Action | Expect |
|---|---|---|---|
| 1 | SaaS web | Open `/`, then sign up with a throwaway email | Dashboard opens, no error banner |
| 2 | SaaS web | Log out, log in again | Back on the dashboard |
| 3 | SaaS web | Create a bot and add a short text knowledge item | Item shows as processed (needs an AI key or the stub model; "failed" with no key is expected, note it) |
| 4 | SaaS web | Open the chat widget preview, send a message | A reply or a clear "AI not configured" message, never a blank page |
| 5 | SaaS web | Open the inbox, the channels page and settings | Pages load; the channels page offers connect buttons (do NOT click Connect: needs Meta) |
| 6 | Many | Open `/` and `/docs` (if enabled) | Page loads; `/health` is 200 |
| 7 | Many | Sign up or log in, open the dashboard | Loads; connect pages show Meta buttons (do NOT click) |
| 8 | Both | Open `http://localhost:8080/api/saas/x` | 403 with header `X-Edge-Deny: 1` (check in browser dev tools) |
| 9 | Both | Log out on one product | The other product's session is unaffected |
| 10 | Browser | Open dev tools Console on every page above | No red errors besides the Meta/AI ones noted |

Not testable here (needs public HTTPS and Meta): connect OAuth, webhook delivery, real messages and statuses,
templates, compliance callbacks. Those are the 6E cases on the VM staging (`docs/staging/6E-e2e-test-number.md`).
Stop with `scripts/dev-up.sh down` (no `--volumes`).
