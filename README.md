# Business Mind

One platform for customer conversations: website widget, WhatsApp, Messenger and Instagram,
with knowledge-based answers, automations, campaigns and an optional customer-service agent.

## Layout

| Path | What is there |
|---|---|
| `modules/saas/apps/api` | API and workers (FastAPI, Postgres with pgvector) |
| `modules/saas/apps/web` | Web app (Next.js) |
| `nginx/`, `deploy/caddy/` | Edge configuration |
| `docker-compose.unified*.yml` | The stack: development, production and shared-server overlays |
| `scripts/` | Deploy, preflight, rollback, backup and checks |
| `docs/` | Runbooks and the progress record (`docs/MERGE-PROGRESS.md`) |

## Run it locally

Needs Docker. Fill the placeholders in your own `.env.unified` (never commit it).

```bash
cp .env.unified.example .env.unified
```

```bash
scripts/dev-up.sh up
```

## Deploy

See `docs/staging/6B-shared-vm-caddy.md` and, for the agent, `docs/V2-AGENT-RUNBOOK.md`.

ManyOsirisChat, the older Instagram automation app, was removed from this repository. Its code is in
the Git history.
