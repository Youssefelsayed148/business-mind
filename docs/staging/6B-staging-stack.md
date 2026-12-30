> Written before ManyOsirisChat was removed. Steps and names that refer to it no longer apply.

# Phase 6B: staging stack

Status: **written 2026-11-28; nothing deployed.** Static checks that ran here: `scripts/staging/test_check_outside.py` (6 tests: the outside check passes a correct fake edge and fails on a leaked exchange route, missing HSTS, a missing redirect, an untrusted certificate and a certificate with fewer than 14 days left), `scripts/staging/preflight.sh` run against a placeholder env (fails as it should) and against a filled one with a real generated PKI (passes), `bash -n` on every script, `docker compose config` for the prod overlay. **Not run:** build, start, migrate, any container, certbot, DNS, firewall. D6 approved as recommended: one small VPS, the same Postgres 15 and 17 as production, separate from live. You choose the provider and size.

## What staging is
The production overlay (`docker-compose.unified.prod.yml`) on its own server, own databases, own secrets, a Meta **test** number, no customer data. All identity and data flags stay off until 6G is closed. A staging secret is never a live one: new `META_WEBHOOK_VERIFY_TOKEN`, a test Meta app secret, an OpenAI key with a spend limit.

## Files
| File | Use |
|---|---|
| `.env.staging.example` | Compose settings only (passwords, hosts, paths, flags). Copy to `.env.unified` on the host, `chmod 600`. Not injected into any container |
| `.env.saas.staging.example` | SaaS-only secrets, including the native Meta names. Copy to `.env.saas`, `chmod 600`. (D8: `.env.many` is gone; preflight notes a left-over one and ignores it) |
| `scripts/staging/preflight.sh` | Read-only checks: env file mode and placeholders, clean checkout, compose config, PKI, edge certificate, flags |
| `scripts/staging/deploy.sh` | preflight, backup (not on `--first-run`), build, start, wait for nginx healthy, outside checks |
| `scripts/staging/check_outside.py` | From another machine: HTTP redirects, certificate chain and days left, HSTS, every edge deny over HTTPS, health |
| `scripts/staging/rollback.sh` | Stop the stack; restore is the manual step in `docs/staging/6C-backup-restore-drill.md` |

## Host checklist (owner)
1. **Server**: Ubuntu LTS, 2 vCPU and 4 GB RAM as a start (see 6F for the real number), 40 GB disk. Docker Engine and the compose plugin (`docs/deployment-vps.md` sections 1 and 2).
2. **Firewall**: UFW allows 22, 80, 443 only (`security-checklist.md`); SSH keys only, password login off; no database port published (the overlay publishes nginx only).
3. **DNS**: three A records (many, app, api staging names) to the server. Lower the TTL before the first test.
4. **Checkout**: clone the repository at the commit to test; the preflight refuses a dirty tree.
5. **Secrets**: two files, each filled on the host only and `chmod 600`: `.env.unified` from `.env.staging.example`, `.env.saas` from `.env.saas.staging.example`. If you already have a single `.env.unified` with app secrets in it, move each secret to the file of its product: the preflight fails when a secret is left in the wrong file, because `.env.unified` is no longer injected into containers. Generate keys per `docs/RUNBOOK-DEV.md`. Never paste a value into chat or git.
6. **PKI and certificate**: `docs/staging/6A-edge-and-internal-tls.md` steps 1 to 3.
7. **Preflight**: `scripts/staging/preflight.sh` must print `PREFLIGHT PASSED`.
8. **First deploy**: `scripts/staging/deploy.sh --backup-dir /opt/business-mind/backups --first-run`. Later deploys drop `--first-run` so a backup is taken first (needs `scripts/ops/backup_all.sh` from 6C).
9. **Migration heads** (UNVERIFIED commands, adjust if the container layout differs): SaaS `0048_meta_instagram_messaging` (D8: no Many migrate service any more). `source scripts/staging/common.sh; "${COMPOSE[@]}" run --rm --no-deps saas-migrate alembic current`. Using `$COMPOSE` from `common.sh` adds the proxied overlay and the two dummy certbot paths when `EDGE_MODE=proxied`; a hand-written command without them stops on `LETSENCRYPT_DIR`. Record the output. (The local rehearsal of 2026-11-30 was before Phase D: heads `0033_sso_link` and `0038_grant_location_scope`.)
10. **Outside checks** from your own machine (not the server): `python3 scripts/staging/check_outside.py --many <host> --saas-web <host> --saas-api <host>`; every line must be PASS (D8: `--many` expects a 301 to the web host on `/` and a forwarded `/webhooks/meta`).
11. **Meta test number**: in the Meta test app set the webhook callback to `https://<SAAS_API_HOST>/api/meta/webhook` with the staging verify token (`META-TEST-APP.md`, "Native Meta on the SaaS API"; the old `https://<MANY_HOST>/webhooks/meta` is still forwarded as a safety net) (verification call in `docs/deployment-vps.md` section 7). Never point a live app at staging.
12. **Delegation stays off** per channel until 6E says which case to run; internal URLs stored in channel rows are `https://`.

## Rollback
`scripts/staging/rollback.sh` stops the stack and keeps the volumes. To return to the state before a deploy, restore both databases from the `pre-deploy-*` backup folder (6C). Staging has no live traffic, so no DNS or webhook rollback is needed beyond removing the test webhook in the Meta test app.

## Done when (6B)
Preflight passes, deploy finishes, both Alembic heads recorded, `check_outside.py` is all PASS from outside, and the staging run of `docs/staging/6A` open items is written down. A failure is pasted back to me with the last 40 lines of `docker compose ... logs <service>`.

| Item | Result |
|---|---|
| Preflight | |
| Deploy output (last lines) | |
| Many head / SaaS head | |
| `check_outside.py` summary | |
| Anything unexpected | |

## One command for the whole stack (Phase 7)

`scripts/platform.sh` wraps the production compose files and the host-only env file (`.env.unified`):

| Command | Does |
|---|---|
| `scripts/platform.sh up [--build]` | preflight, start every service, wait for nginx to be healthy |
| `scripts/platform.sh down` | stop every service; the four data volumes are kept. It accepts no options, so `down -v` (which deletes the databases) is refused |
| `scripts/platform.sh status` | health of every container |
| `scripts/platform.sh logs [service ...]` | last 200 lines, then follow |
| `scripts/platform.sh backup --target DIR` | back up both databases (`scripts/ops/backup_all.sh`) |

Tested here with stub programs only (`scripts/test_platform_sh.py`, 11 tests). NOT run against a real Docker engine: the first real `up` is the staging deploy.

Fixed in the same change: `scripts/staging/deploy.sh` called `backup_all.sh` with a positional folder, but `backup_all.sh` only accepts `--target DIR`, so the pre-deploy backup would have failed. It now passes `--target` and the compose files.

## Secrets split (Phase 7, G-12; D8: Many and Redis removed)

Which container reads what, in the production overlay:

| Container | Reads |
|---|---|
| `saas-api`, `saas-worker`, `saas-migrate` | `.env.saas` and the compose-level values |
| `pg15` (idle, kept for the read-only window), `pg17`, `nginx`, `saas-web` | no env file |

Native Meta secrets (`META_APP_SECRETS`, `META_TOKEN_ENCRYPTION_KEYS`, `META_WEBHOOK_VERIFY_TOKEN`) are read only from `.env.saas`; dashboard values are in `META-TEST-APP.md`, "Native Meta on the SaaS API". `.env.many`, `redis` and the Many containers are gone since D8; the `redis_data` volume is left on the host until it is deleted by hand. Tested by rendering the real compose config (`scripts/test_secret_split.py`); NOT run as containers. The dev stack (`docker-compose.unified.yml` alone) is unchanged.

## Image digests (Phase 7, G-13)

The three third-party images in `docker-compose.unified.prod.yml` (postgres 15, pgvector pg17, nginx 1.27-alpine; redis was removed at D8) and the base image of each Dockerfile (python 3.11 and 3.12 slim, node 20-alpine and 24-bookworm-slim) are pinned as `tag@sha256:digest`. The digests were read from Docker Hub on 2026-11-29 (the multi-architecture index digest, so the same line works on amd64 and arm64). `scripts/test_image_pins.py` fails when a third-party image or a Dockerfile base image is not pinned.

**Not run:** no image was pulled and no Dockerfile was built where this was written (no Docker engine). The first real pull and build is the staging stack; if a digest is wrong the pull fails loudly, it cannot pull something else.

To move to a newer image on purpose, read its new digest and edit the line:

```bash
repo=library/postgres; tag=15
tok=$(curl -s "https://auth.docker.io/token?service=registry.docker.io&scope=repository:$repo:pull" | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")
curl -sI -H "Authorization: Bearer $tok" -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json" "https://registry-1.docker.io/v2/$repo/manifests/$tag" | grep -i docker-content-digest
```

Change the digest in the compose overlay or the Dockerfile, run `python -m unittest scripts.test_image_pins`, and note the date here. Security fixes in the base images then arrive only when someone does this on purpose; schedule it (for example monthly) so the pins do not go stale. `certbot/certbot` and the other dev-only compose files are not covered (they are not part of the unified stack).



Key and variable notes (local rehearsal, 2026-11-30): `TOKEN_ENCRYPTION_KEY` and each entry of `CHANNEL_SECRET_ENCRYPTION_KEYS` must be Fernet keys: `openssl rand -base64 32 | tr '+/' '-_'` (preflight checks the shape). `.env.saas` needs `EMBEDDING_PROVIDER` (production refuses to start without it). With two Meta apps, `.env.many` needs both `META_APP_ID`/`META_APP_SECRET` (Instagram app) and `FACEBOOK_APP_ID`/`FACEBOOK_APP_SECRET` (main app); empty Facebook values fall back to the Instagram app.
