# Deploying the release that renames the containers and env files

Do this after the release in `docs/REMOVE-OLD-APP-STEPS.md` is running and checked. Run on the server in
`/opt/business-mind`. Expect a short outage while the containers are replaced.

What changes: `saas-api`, `saas-web`, `saas-worker`, `saas-agent-worker`, `saas-migrate` become `api`,
`web`, `worker`, `agent-worker`, `migrate`; `.env.saas` becomes `.env.business-mind`; `.env.unified`
becomes `.env.stack`. The database, its name, user, password and volumes do not change.

## Prepare (nothing is interrupted)
1. Back up with the current code:
   `scripts/platform.sh backup --target /opt/business-mind/backups`
2. Pull: `git pull origin main`
3. Copy the env files to their new names. The old files stay for going back.
   `cp -p .env.saas .env.business-mind`
   `cp -p .env.unified .env.stack`
4. In `.env.stack`, rename `SAAS_WEB_HOST` to `WEB_HOST` and `SAAS_API_HOST` to `API_HOST`:
   `sed -i 's/^SAAS_WEB_HOST=/WEB_HOST=/; s/^SAAS_API_HOST=/API_HOST=/' .env.stack`
5. The API's internal certificate is issued for its container name, so make a new set in a NEW folder
   next to the old one (the old folder stays for going back):
   `scripts/tls/make_internal_pki.sh <new-folder>`
   Then set `PKI_DIR=<new-folder>` in `.env.stack`.
6. Check that no setting still points at an old container name (this prints counts only):
   `grep -c 'saas-' .env.business-mind .env.stack`  (expect 0 for both)

## Deploy
7. `scripts/staging/deploy.sh --backup-dir /opt/business-mind/backups`

## Check
8. `docker ps` shows `business-mind-api-1`, `-web-1`, `-worker-1`, `-agent-worker-1`, `-nginx-1`,
   `-pg17-1`, and no `saas-` container.
9. The web and API hosts load, sign-in works, existing bots and conversations are there, a website chat
   gets a reply.
10. Change anything on the server that names the old containers or files (cron, timers, scripts).

## Going back
`git checkout <previous commit>` then `scripts/platform.sh up --build`. The old env files and the old
certificate folder are still there, and the data is in the same volumes.
