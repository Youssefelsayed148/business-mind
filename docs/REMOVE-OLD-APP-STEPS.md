# Deploying the release that removes ManyOsirisChat

Run on the server in `/opt/business-mind`. Commands that print values are not needed; never paste keys.

## Before pulling the new code
1. Back up with the CURRENT scripts, which still dump the old database too:
   `scripts/platform.sh backup --target /opt/business-mind/backups`
2. Copy the env files: `cp -p .env.saas .env.saas.bak.$(date +%F)` and the same for `.env.unified`.
3. Set aside local edits so the preflight passes: `git stash push -m server-notes-before-removal`
4. In the Meta app settings, check that no webhook or redirect address uses the `many.` host.

## Deploy
5. `git pull origin main`
6. `scripts/staging/deploy.sh --backup-dir /opt/business-mind/backups`
   It stops the old `many-*`, `pg15` and `redis` containers. Their volumes stay on the server.

## Check
7. `docker ps` shows no `many-*`, `pg15` or `redis` container for this project.
8. The web and API hosts load, `/ready` answers 200, a website chat gets a reply.
9. An Instagram or Messenger test message arrives in Conversations.

## Afterwards
10. Remove the `many.` host from the Caddy file for Business Mind and reload Caddy.
11. Delete the `MANY_*` lines from `.env.unified`. Keep `.env.many`, the `pg15` volume and the final
    backup until you are sure; then they can be deleted and the old secrets rotated.

## Going back
`git checkout <previous commit>` then `scripts/platform.sh up --build`. Do not use the old `deploy.sh`
for this: its backup step expects the old database to be running already. The old containers return
with their data, because the volumes were not touched. Do this before step 11, which removes settings
the old version needs.
