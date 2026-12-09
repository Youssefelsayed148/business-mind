# A6 Sign-up hardening review (2026-12-09)

Scope: self-service sign-up behind `SELF_SERVE_SIGNUP` in `modules/saas/apps/api` and the web page
`modules/saas/apps/web/app/register/page.tsx`. This is the review note for POST-D-PLAN step A6 and
standalone plan step A6. Paths below are relative to `modules/saas/apps/api` unless they start with
`nginx/` or `web/`. Line numbers are on branch `claude/a6-signup-hardening-2026-12-09`.

Every new control is off by default or follows an existing flag. With the flags off, the answers
are the same as before. The one exception is API docs in production (row 12).

## Findings

| # | Item | Today (evidence) | Risk | Fix | Size / status |
|---|---|---|---|---|---|
| 1 | Per-IP sign-up limit | 5 per hour per IP digest, with `SIGNUP_GUARDS_ENABLED` on (`app/auth/signup_guards.py:74-80`, `app/core/config.py:87`). The IP comes from the first `X-Forwarded-For` value (`app/core/ratelimit.py:81-86`). The edge overwrites that header (`nginx/unified.conf:174,209`), and in proxied mode it trusts only Caddy (`nginx/edge/proxied/listen-*.conf`). | Low, if the API is reachable only through nginx. If anything calls the API port directly, a client can choose its own `X-Forwarded-For` and avoid the per-IP limit. | Keep. Deploy check: saas-api must not be published on a host port. | None |
| 2 | Per-email limit | 3 per hour per address with guards on. Before this change, the key was only lowercased, so `a+1@x`, `a+2@x` and Gmail dot variants each had their own budget. | Medium. One mailbox could create many accounts (the citext unique index sees them as different addresses). | **Done:** the limit key drops `+tag` and Gmail dots (`app/auth/signup_guards.py:35-45`). Only the counter key changes; the stored address is not rewritten. | Small |
| 3 | Global breaker | Hourly breaker only: 200 per hour, answer `SIGNUP_BUSY` (`signup_guards.py:90-101`). | Medium. Up to 4,800 sign-ups a day before anyone notices. | **Done:** a daily breaker `SIGNUP_GLOBAL_DAILY_LIMIT` (default 1000, UTC day window), same answer (`signup_guards.py:93-101`, `config.py` A6 block). | Small |
| 4 | Organizations per account | `/provisioning/self-service` allows one organization per account (`app/provisioning/service.py:229` `ALREADY_PROVISIONED`) and has a per-IP limit. `POST /api/v1/tenants` had neither: one signed-in account could create unlimited organizations. | Medium. Resource abuse; each organization gets a free plan. | **Done:** `POST /tenants` now uses the same per-IP provisioning limit when guards are on (`app/tenants/router.py:80-81`). Whether to allow only one organization per non-staff account there is an **owner decision** (agencies may need several). | Small (one guard call) |
| 5 | Disposable email | Bundled list `app/core/disposable_domains.txt` with subdomain matching (`app/core/disposable.py`), behind `SIGNUP_BLOCK_DISPOSABLE` (`signup_guards.py:48-50`). | Low. The list is small and needs review over time. | Keep. Owner: review or grow the list before launch. No network list. | None |
| 6 | Enumeration: sign-up | `register` answers 409 `EMAIL_TAKEN` (`app/auth/service.py:84`), a documented MVP trade-off (`service.py:60`). With guards on this is limited to 5 per IP and 3 per address per hour. | Medium. Anyone can check whether an address has an account. | **Owner decision:** a neutral answer ("check your email") needs a verification mail flow, which waits on the mailer (D4 / A5). | Medium, blocked on D4 |
| 7 | Enumeration: login | Identity v2 uses the same error and the same Argon2 cost for unknown addresses (`app/identity/login.py:94-97`). The legacy path (v2 off) used the same error, but skipped Argon2 for an unknown address, so timing showed whether it existed. | Medium (timing oracle) | **Done:** the legacy login runs a dummy Argon2 check for an unknown address (`app/auth/service.py:107-108`, `app/auth/security.py:34-42`). | Small |
| 8 | Enumeration: reset | One answer for every address, with per-IP and per-email limits (`app/identity/reset.py:26-48`). Reset exists only with identity v2. | Low | Keep | None |
| 9 | Password policy | 8 to 200 characters, no other rule (`app/auth/schemas.py:8,16`). | Medium. `password123` and the email address itself are accepted. | **Done:** `SIGNUP_BLOCK_WEAK_PASSWORDS` (default off) refuses about 100 bundled common passwords (`app/core/common_passwords.txt`) and the address or its local part, with 422 `WEAK_PASSWORD` (`signup_guards.py:53-61`). It covers self-service sign-up only. **Owner decision:** turn it on, and whether to apply it to change and reset too. A breached-password API (k-anonymity) would be a third-party call, so it is not included. | Small |
| 10 | Abuse path: staff suspend | Staff can deactivate a user: `is_active=false` and all sessions revoked (`app/platform/users.py:320-326`). Every request checks `is_active` (`app/auth/cookies.py:104`). Staff can archive an organization (`app/platform/router.py:253`). Every tenant route then answers 404 (`app/core/tenancy.py:167`) and the widget stops (`app/widget/service.py:58,74`). Archiving does not revoke members' sessions, but those sessions can no longer reach that organization. There is no "suspended" organization state yet; B2 adds it. | Low | Keep. B2 brings a lifecycle `suspended` state with audit. **Owner decision:** a runbook line saying that abuse means deactivating the user and archiving the organization. | None now |
| 11 | CSRF on sign-up | Register and login have no CSRF token because there is no session yet. They accept only a JSON body: a cross-site `text/plain` or form post gets 422 and no cookie (new test). CORS allows only localhost:3000 (`app/main.py:45`). Cookies use SameSite=Lax (`app/auth/cookies.py:40,67`). Authenticated writes use a double-submit token (`cookies.py:72-81`). | Low (login-CSRF is blocked by the JSON-only body) | **Done:** a test locks this in. An `Origin` allowlist check is an optional later item. | Test only |
| 12 | What an anonymous caller can reach | Public API routes (listed from the app): `/health`, `/ready`, `GET /api/v1/auth/config`, `POST /api/v1/auth/{register,login,logout,verify-email}`, `POST /api/v1/auth/password-reset/{request,confirm}` (v2 only), `POST /api/v1/invitations/accept-new` (v2 only), `POST /api/v1/many/public/whatsapp/opt-in/{token}` (Many proxy only), `/api/public/v1/widgets/...` and `/api/public/v1/sessions/...` (widget, own limits), and `POST /api/channels/manyosiris/events`, which is HMAC-signed and denied at the edge (`nginx/unified.conf:180-185,213-218`). Also `/openapi.json`, `/docs` and `/redoc` on the API host, which publish the full route map, platform routes included. | Low to medium (reconnaissance) | **Done:** docs are off in production unless `API_DOCS_ENABLED=true`; unset means on in development and test (`app/main.py:51-66`). | Small |
| 13 | Bot resistance (no CAPTCHA) | Only the rate limits. | Medium | **Done:** a honeypot field `website`, hidden off-screen and from screen readers (`web/app/register/page.tsx`, `web/app/auth-screen.css`). With guards on, the API refuses a filled field with 400 `SIGNUP_REJECTED` (`signup_guards.py:64-67`, `app/auth/router.py:91`). It runs after the limits, so bot attempts still count. **Owner decision:** a CAPTCHA provider (third-party call), or a signed time-trap or proof-of-work token (medium; needs a new signed form token). | Small |
| 14 | Email verification | The W1.2 flow exists behind `EMAIL_VERIFICATION_ENABLED`, but there is no real mailer yet. | High for a public launch (accounts with unproven addresses) | **Owner decision:** D4 mailbox, then A5. Not coded here. | Deferred |
| 15 | Legacy login limit | Legacy login limits only per IP (`app/auth/router.py:59-74`). Identity v2 adds per email+IP and per email (`app/identity/login.py:73-90`). | Low when v2 is on | Run sign-up with identity v2 on in production. | None |

## Flags added (all read from the environment)

| Env name | Default | Effect |
|---|---|---|
| `SIGNUP_GLOBAL_DAILY_LIMIT` | 1000 | Daily platform-wide sign-up cap. Applies only with `SIGNUP_GUARDS_ENABLED`. |
| `SIGNUP_BLOCK_WEAK_PASSWORDS` | false | Refuses common passwords and passwords equal to the address. Self-service sign-up only. |
| `API_DOCS_ENABLED` | unset | Unset: docs on outside production, off in production. true or false forces it. |

The honeypot, the alias-folding email key and the `POST /tenants` limit use the existing
`SIGNUP_GUARDS_ENABLED`. The legacy login timing fix is always on: it does not change any answer.

No new dependency. The common-password list is a small bundled text file, like the disposable list.

## Owner decisions

1. Rows 6 and 14: a neutral sign-up answer and email verification, after D4 (mailer) and A5.
2. Row 4: one organization per non-staff account on `POST /tenants`, or keep several.
3. Row 9: turn on `SIGNUP_BLOCK_WEAK_PASSWORDS`, and whether to apply it to change and reset too.
4. Row 13: a CAPTCHA provider (third-party), or a signed time-trap or proof-of-work token.
5. Row 10: the abuse runbook (deactivate the user, archive the organization), and B2 for a real suspend state.
6. Row 12: production now hides `/docs`. Set `API_DOCS_ENABLED=true` on staging if someone needs them.
7. Values: the 5, 3, 200 and 1000 limits are still placeholders; confirm them before launch.

## Tests

`tests/test_signup_hardening.py` (20 tests) covers every "Done" row with the flags on and off.
`tests/test_signup_guards.py` still passes unchanged.
