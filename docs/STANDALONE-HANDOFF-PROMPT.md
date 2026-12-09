# Handoff for a new Claude session (no prior context)

How to use: open Claude Code in the repo folder (`D:\Projects\Work Projects\The Osiris Labs\business_mind`), paste the prompt in section 1. For later phases paste the one-line starter from section 4. The owner is Youssef; reply in the language he writes in.

## 1. The prompt to paste

```
You are joining an existing project. Do not start coding yet.

Project: Business Mind = the merge of two working apps into one platform: ManyOsirisChat ("Many", the Meta gateway for Instagram, Facebook, WhatsApp: backend/ and the original dashboard) and Saas-Chatbot ("SaaS", bots, knowledge base, inbox, quotas, now the shell users open: modules/saas/). Goal: Business Mind is the ONLY product users see; Many is a hidden engine and is later absorbed and switched off.

Read in this order, fully, before anything else:
1. CLAUDE.md (binding rules for this repo)
2. docs/BUSINESS-MIND-STANDALONE-PLAN.md (the approved plan: end state, decisions, phases A to E, rules)
3. docs/STANDALONE-HANDOFF-PROMPT.md section 2 and 3 (staging facts, gotchas)
4. docs/MERGE-PLAN.md and docs/MERGE-PROGRESS.md (history; update the latter at the end of every session)
5. For Phase A also: docs/W1-ONBOARDING-DESIGN.md, docs/IDENTITY-DESIGN.md, modules/saas/DECISIONS.md (ADR-021, 025, 026)

Your job: carry out the phases of docs/BUSINESS-MIND-STANDALONE-PLAN.md section 6 in order (A first; B and C beside it; D and E later). Start with Phase A only.

How to work (non-negotiable):
- Plan first. Before changing anything, post the written scope of the step, the exact files and commands, the tests you will run, and a "what the owner will see" list. Wait for the owner's OK. After a phase scope is approved do not re-ask for each small step.
- Never open, print, cat or commit .env files, tokens, keys or "popeye access token.txt". Check variables by NAME or set/unset only. The owner types secrets and passwords himself; never ask him to paste them into chat.
- Feature branch plus draft PR for every change. No push to main, no force-push, no tags, no merge without the owner's explicit OK.
- Tests only on a throwaway database with APP_ENV=test and TEST_DATABASE_URL set explicitly; print host and database name first. Never test against staging or live data.
- The 5 frozen Instagram files stay untouched: run `python scripts/check_instagram_frozen.py` before every commit. If a task needs an Instagram edit, STOP and ask.
- Staging only (the VPS below). Back up before changing anything that exists. No rm -rf, no docker system prune, no --volumes, no firewall, SSH, DNS or other sites' Caddy changes without asking.
- No real Meta, OpenAI or mail calls unless the owner approved that exact call.
- Never invent results. Every claim comes with the command that produced it. If something fails, show the error and stop; do not change application code to work around it without asking.
- Do not ask the owner to test something before the code path exists and you exercised it yourself. Each phase ends with a demonstration the owner can see in the browser, then a short report (what changed, files, commands and results, risks, what was NOT run) and you wait for "continue".
- Global rule: before producing a large output the owner did not ask for, say what it is in one sentence and wait.

First action now: read the files above, then reply with (a) what you understood in 10 lines, (b) anything in the docs that contradicts the code you see, (c) your scope and test list for step A1 (see the plan), and wait for the owner's OK. Do not write code in this first reply.
```

## 1b. Start prompt: pull, clean, then work through the phases
Paste this when you want the new session to prepare the checkout and begin.

```
Prepare the checkout, then start the phases. Do not write application code until the step scope below is approved.

1. Clean start (read-only checks first, report them): run `git status`, `git branch --show-current`, `git remote -v`. If the tree has uncommitted changes or you are not on main, STOP and tell me; never discard changes. If clean: `git fetch origin`, `git checkout main`, `git pull --ff-only origin main`. Report the commit you are on (it must be at or after 96074d0, which contains docs/BUSINESS-MIND-STANDALONE-PLAN.md). Run `git branch -a` and list stale local branches that are already merged; tell me, do not delete without my OK.
2. Read in order: CLAUDE.md, docs/BUSINESS-MIND-STANDALONE-PLAN.md, docs/STANDALONE-HANDOFF-PROMPT.md sections 2 and 3, docs/MERGE-PROGRESS.md (Last session), then for Phase A docs/W1-ONBOARDING-DESIGN.md, docs/IDENTITY-DESIGN.md, modules/saas/DECISIONS.md (ADR-021, 025, 026).
3. Create a work branch from main named claude/<short-topic>-<date>. One draft PR per step; never push to main; never merge without my OK.
4. Phase order: A (steps A1, A2, A3, A4, A6; A5 email is DEFERRED), then C, with B (structure only, flag OFF) beside them; D and E later. Phases are in docs/BUSINESS-MIND-STANDALONE-PLAN.md section 6.
5. For each step post first: scope, exact files and commands, test list, and a "what you will see" list. Wait for my OK. After I approve a phase scope, do not re-ask for each small step inside it.
6. At the end of each step: run the tests on a throwaway database (print host and name first), run `python scripts/check_instagram_frozen.py`, show me the result in the browser where there is UI, write the report (changes, files, commands and results, what was NOT run), update docs/MERGE-PROGRESS.md, and wait for "continue".

Begin with step 1 now and reply with the results. Then give the scope and test list for step A1 and wait.
```

## 2. Staging facts (as of 2026-12-09)
- Server: `ssh root@galaxy` (owner's VPS, shared with other sites; touch only `/opt/business-mind`). Checkout on `main`; deploy with `scripts/platform.sh up --build` (it sources `scripts/staging/common.sh`; a plain `docker compose` fails with "required variable LETSENCRYPT_DIR is missing").
- URLs: web `https://business-mind.theosirislabs.com`, API `https://api.business-mind.theosirislabs.com`, Many `https://many.business-mind.theosirislabs.com`. `EDGE_MODE=proxied` (host Caddy/nginx in front, containers on `PROXIED_PORT=18080`).
- Containers (11, project `business-mind`): saas-api, saas-worker, saas-web, many-api, many workers, nginx, Postgres 15 (Many) and 17 (SaaS), Redis.
- Env files on the server: `.env.unified` (compose interpolation only: hosts, passwords, flags; NOT injected into containers), `.env.many` (Many containers), `.env.saas` (SaaS containers). The compose `environment:` block sets IDENTITY_V2_ENABLED, SSO_ISSUER_ENABLED, MANY_PROXY_ENABLED, MANY_API_BASE_URL, SSO_ASSERTION_ENABLED, MFA_*, PUBLIC_BASE_URL, MAILER_BACKEND from `.env.unified` and wins over the env files. Back up an env file before editing it (`cp -p .env.x .env.x.bak.<tag>`); keep mode 600.
- Flags now: `SELF_SERVE_SIGNUP=true` (staging), email verification off, `MAILER_BACKEND=console`, identity flags on, `CHANNEL_AUTO_DELEGATE_ENABLED=false`, `DISABLE_DOCS=true` on Many. Staff MFA not enforced.
- Accounts: the owner created his own platform-staff account (SaaS) and Many admin. Many login for his Many admin was failing on 2026-12-09; not needed for the product, treat as a side issue.
- Migrations at last deploy: Many `0033_sso_link`, SaaS `0040_onboarding_state`.
- Pre-deploy DB backup: `/root/bm-backups/backup_20261209T192653Z` (not copied offsite).
- SSO: SaaS holds the Ed25519 private key (`SSO_SIGNING_KEY_PEM`, `SSO_SIGNING_KID=staging-1`), Many holds the public key (`SSO_PUBLIC_KEYS`). PEM goes in env files on ONE line with literal `\n`. Meta app: "Business Mind Test" (test mode).

## 3. Gotchas that already cost time
- After recreating `saas-api`, nginx keeps the old container address and returns 502: run `docker exec business-mind-nginx-1 nginx -t` then `nginx -s reload`.
- Through the Bash tool and ssh heredocs, backslashes get halved; write multi-line values with Python using `chr(92)`; `docker exec -e VAR` passes only an exported variable.
- Circular imports in the SaaS API are invisible to normal test order; `modules/saas/apps/api/tests/test_app_import.py` imports each module in a fresh process. Keep it green.
- `saas-web` runs `next build` with type checking; a missing import fails the whole image build.
- OpenRouter free chat models: every name in `CHAT_FREE_MODEL_CHAIN` must end in `:free` or the code refuses it.
- The r19 index migration test needs a Unix-socket Postgres under `/var/tmp/saas-*`; on a Docker TCP database use an equivalent Alembic upgrade/downgrade roundtrip and say it is equivalent, not the test.
- Production startup refuses `SELF_SERVE_SIGNUP` with required email verification when `MAILER_BACKEND=console`.
- Many has no API to create a workspace (Phase A1 adds one); until then the org-to-workspace mapping is `scripts/identity_migrate.py map-report` then `map-apply`.
- Windows machine, PowerShell default; Bash tool available. `/tmp` is not `C:\tmp`.

## 4. One-line starters for later phases (paste after the first prompt, when the owner says continue)
- Phase A: "Phase A is approved. Start step A1 with the design and test list, then wait."
- Phase B: "Start Phase B (structure only, flag OFF): post the scope, the entitlement keys table and the test list, then wait."
- Phase C: "Start Phase C: first the read-only trace of contacts, automations and analytics, then the gap table from the Phase A walk, then wait."
- Phase D: "Start Phase D0 only: inventory every Many route, table and worker with its Business Mind home, and the jobs ADR. No code."
- Phase E: "Start Phase E: post the checklist (restore drill, offsite backup, NTP, alerting, security review, load check, soak) and wait."
