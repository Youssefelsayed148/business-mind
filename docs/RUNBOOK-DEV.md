# RUNBOOK-DEV: local stack

| Task | Command |
|---|---|
| Start | `scripts/dev-up.sh up` (needs `.env.unified`; copy `.env.unified.example`) |
| Stop | `scripts/dev-up.sh down` (add `--volumes` to drop the local data) |

Web: `http://saas.localhost:8080`. API: `http://saas-api.localhost:8080`.

## F1: restart nginx after recreating containers

nginx resolves the upstream names once, at start. After any container is recreated it keeps the old
address and answers 502, so restart it after every `up -d`. `dev-up.sh up` does this for you.
