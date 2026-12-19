# Phone test harness

Part of `docs/PLAN-MOBILE.md` (phase 0). It renders every web route at phone width and measures five things.
Code: `modules/saas/apps/web/tests/mobile/`, config `playwright.mobile.config.ts`.

## What it checks

At 360 px and 430 px, touch emulation (`isMobile`, `hasTouch`, device scale 2), for every route in `tests/mobile/routes.ts`. `page-overflow` also counts the signed-in pages' own scroll area (`.workspace-content`):

| Code | Fails when |
|---|---|
| `page-overflow` | the page is wider than the screen (sideways page scroll) |
| `input-font` | a visible input, select or textarea has text under 16 px (iOS zooms on focus) |
| `off-screen` | a visible control sits partly outside the screen and is not in a scroll row marked `data-scroll-ok` |
| `tap-target` | a visible control is shorter than 44 px (inline links in running text and `data-tap-ok` areas are exempt) |
| `text-clipped` | visible text is cut off by the screen edge or by a box that hides its overflow (swipe rows marked `data-scroll-ok`, intended `...` ellipsis and screen-reader-only text are exempt) |

It also takes a full-page screenshot per route and width, and at 1280 px (screenshots only, for before/after).
Screenshots go to `tests/mobile/screens/<project>/<route>.png` (git-ignored). A summary is written to `tests/mobile/summary.md`.

## Baseline

`tests/mobile/baseline.json` holds today's finding counts per project and route. A normal run fails only when a route
gets **more** findings of a kind than the baseline (a regression). Each phase of the plan fixes findings and then
rewrites the baseline so it shrinks.

- `npm run test:mobile` compares with the baseline.
- `npm run test:mobile:strict` ignores the baseline: every finding fails. The plan is finished when this passes
  (or when each remaining finding is explained in `docs/MERGE-PROGRESS.md`).
- `MOBILE_WRITE_BASELINE=1 npm run test:mobile` rewrites the baseline entries of the routes just measured.
- `MOBILE_ROUTES='^(inbox|contacts)'` runs only matching route ids; `--project=phone-360` one width.

## Running it

It needs a throwaway PostgreSQL with pgvector, and Python with `apps/api/requirements-dev.lock` installed.
Nothing here calls Meta or OpenAI: the API and worker run with `CHAT_STUB_MODEL=1` and `EMBEDDING_TEST_STUB=1`.

```bash
cd modules/saas/apps/web
export TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:15570/mobile_test   # name must end _test
export APP_ENV=test
export E2E_PYTHON=/path/to/venv/bin/python        # Python with the API requirements
# export PW_CHROMIUM_PATH=/path/to/chromium       # only if Playwright's own browser is not installed
npm run test:mobile
```

The setup (`tests/mobile/setup.ts`) prints the host and database name first and refuses a name that does not end in
`_test`. It starts the API and worker (through `tests/e2e-api-setup.ts`) with native Meta, identity v2, client-owned
bots, the assistant, MCP and MCP sign-in, entitlements and the onboarding wizard on, runs
`tests/mobile/seed.py`, and signs in once per role (owner, viewer, editor, staff). The web app is built and served by
the Playwright `webServer`. Set `E2E_REUSE_WEB=1` to reuse a server that is already running on `E2E_WEB_PORT`.

## Seed data (`tests/mobile/seed.py`)

One client organization on the Pro plan with a very long name and an Arabic bot name, an active bot with published
knowledge (English and Arabic), 24 contacts (long and Arabic names), two members plus one pending invitation, three
fake connected channel accounts plus three more (long names), 12 conversations over every channel and state (two of
them through the real widget routes with the `X-Session-Token` header), WhatsApp contacts, templates, campaigns and
QR codes, three automations, two assistant tokens with approvals waiting, change requests, follow-ups, extra signed-in
devices, one user with two-step verification, a valid reset token, a valid email-verification token, a valid invitation
link and a valid opt-in link, and six more organizations, bots and users for the staff lists. The seed refuses any
database whose name does not end in `_test`.

Rows that cannot be created without Meta (templates, QR codes, campaigns) are written directly. They look like
synced data; nothing is sent.

## Phone flow specs

`tests/mobile/phone-flows-*.spec.ts` run real actions by touch at 360 and 430 px (inbox, tables, forms, client pages,
staff console, widget). `phone-flows-widget.spec.ts` loads the real `loader.js` script tag on a bare long host page and
checks the bubble, the open panel, the composer font (16 px) and closing. The host page is served on the app origin:
Chrome's Local Network Access rule blocks a page on another origin from loading a loopback script, so a truly
cross-origin embed is only checked by hand (see `docs/MOBILE-CHECKLIST.md`).

## Not covered

The Many dashboard (`modules/many`, out of scope), real iOS Safari behaviour, the on-screen keyboard, landscape.
Routes that need the Many proxy (`/platform/many`, staff Instagram campaigns, Facebook campaigns) render their
"not available" state locally; they are measured as they are.
