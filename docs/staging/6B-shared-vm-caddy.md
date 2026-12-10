# 6B on the shared VM: the platform behind the host's Caddy

Status: **written 2026-11-30, NOT RUN.** Static checks only (compose render, `nginx -t`, unit tests). No container has been built or started, Caddy was not run, nothing was changed on the VM.

## Rule for this host
The VM already runs other services (a Caddy that owns ports 80 and 443, a Traefik, several Postgres instances, many other stacks). **We change none of them.** The platform adapts to the host:

| Host fact (readiness check 2026-11-30) | How the platform adapts |
|---|---|
| Caddy owns 80 and 443 | nginx publishes one port on `127.0.0.1` only (default 18080, `PROXIED_PORT`). It never binds 80 or 443. Caddy does public TLS and proxies to it |
| Many stacks, networks and volumes already exist | Compose project is named `business-mind`; no `container_name` is used; nothing is published except that one loopback port; Postgres and Redis are not published |
| `ufw` default-drop in, CrowdSec, a service blocking Docker-published high ports | Only a loopback port is published, so no inbound rule is needed |
| Clock not synchronised | **Host fix, owner's decision, needed before go-live** (below) |
| No backups | Needed before any data goes in: `scripts/platform.sh backup`; target and offsite are the owner's |

## Files
| File | Use |
|---|---|
| `docker-compose.unified.proxied.yml` | Third compose file: nginx loopback port, no certificate mounts, project name. `scripts/platform.sh` adds it when `.env.unified` has `EDGE_MODE=proxied` |
| `nginx/edge/proxied/` | nginx edge set: plain HTTP in the container, real client address from Caddy's `X-Forwarded-For` (trusted only from loopback and the Docker bridge), backends told `https` |
| `deploy/caddy/business-mind.caddy` | The Caddy site block for the three hostnames, three placeholders to fill. **Not applied by us** |
| `scripts/test_proxied_mode.py` | 10 checks: one loopback port, never 80/443, no certbot mounts, project name, internal TLS kept, direct mode untouched, Caddy snippet headers |

## Names and backup folder (owner, 2026-11-30)
| Item | Value |
|---|---|
| Domain | a subdomain of the company domain, same VM and same public IP, no separate IP |
| `SAAS_WEB_HOST` | `business-mind.theosirislabs.com` |
| `SAAS_API_HOST` | `api.business-mind.theosirislabs.com` (confirmed by the owner 2026-11-30) |
| `MANY_HOST` | `many.business-mind.theosirislabs.com` (confirmed by the owner 2026-11-30; at the Meta cutover the live webhook name decided in Q10 is added to the Caddy file) |
| DNS | three A records to the VM's public IP, created at the DNS provider. Check with `dig +short <name>` before reloading Caddy: Caddy can only get a certificate once the name resolves to this VM |
| Backup folder | `<checkout>/backups` (`/opt/business-mind/backups`), inside the checkout, mode 700, git-ignored (`backups/` and `*.dump`; `scripts/test_backup_folder.py` guards it) and outside every Docker build context |
| Backup rules | The folder holds customer data and the repository is public. Never `git add -f` it, never run `git clean -x` or `-fdx` in the checkout (it would delete the backups), and nothing but `backup_*` folders and `last_success` goes in it. It is on the same disk as the databases, so the **offsite copy is still required** (owner picks the destination) |
| Schedule | `ops/systemd/business-mind-backup.service` and `.timer`: nightly 02:40, keeps 14 days and at least 3 copies; the VPS agent installs the two files as new units, nothing existing is edited |

## Steps (owner or VM admin; each is reversible)
1. **Clock** (we do not change it; owner's rule: no change to the host). Second readiness pass (2026-11-30): drift +46 s against a public clock, no NTP, KVM guest. Both of our apps share this one clock; the signed channel requests allow 300 s. The one tighter check is the TOTP sign-in code (30 s steps): while the clock runs ahead, set `TOTP_PAST_STEPS=3` in `.env.saas`. Measure again at the start of each week and write it down; the host owner decides if it passes 120 s.
2. **Checkout** at the commit to test; `chmod 600` on the three env files. In `.env.unified` set `EDGE_MODE=proxied` (and `PROXIED_PORT` if 18080 is taken). Leave `LETSENCRYPT_DIR` and `CERTBOT_WEBROOT` out.
3. **Internal PKI only** (`docs/staging/6A-edge-and-internal-tls.md` steps 1 and 2); skip the certbot step.
4. **Docker address pools**: the host already has about 25 networks. Before the first start run `docker network ls | wc -l`. If compose later says "all predefined address pools have been fully subnetted", stop and tell me; do not change Docker's daemon settings (other stacks share it).
5. `scripts/staging/preflight.sh` must print `PREFLIGHT PASSED` (in proxied mode it checks the loopback port is free instead of looking for a certificate).
6. `scripts/platform.sh up --build`. Test locally on the VM, before Caddy changes: `curl -s -H 'Host: <MANY_HOST>' http://127.0.0.1:18080/health`.
7. **Caddy** (the only change to a shared service, made by its owner). The host's Caddy 2.6.2 imports one file per site from `/etc/caddy/sites/*.caddyfile` and has no `bind` directive, so it listens on all addresses (a separate IP would not help: a wildcard listener on :80 and :443 covers it). Our site is therefore one NEW file, `/etc/caddy/sites/business-mind.caddyfile`, a copy of `deploy/caddy/business-mind.caddy` with the three placeholders replaced by the new domain's hostnames. No existing file is edited. Then `caddy validate --config /etc/caddy/Caddyfile` and `systemctl reload caddy` (graceful; if the config were invalid Caddy keeps running the old one). Rollback: delete that one file and reload.
8. DNS A records for the three hostnames to the VM, TTL lowered first.
9. From another machine: `python3 scripts/staging/check_outside.py --many <host> --saas-web <host> --saas-api <host>`; every line PASS (it checks the redirect, certificate, HSTS, edge denies and health through Caddy).
10. Egress: containers must reach Meta. The VM has outbound `ufw` denies; confirm with a `curl -sI https://graph.facebook.com` from inside a container (`docker compose ... exec many-api ...`). If it is blocked, tell me which rule; do not edit the firewall without the host owner.

## Rollback
- Remove the `import` line, `caddy validate`, `systemctl reload caddy`: the public sites are back to what they were.
- `scripts/platform.sh down` stops the platform; data volumes are kept. Nothing else on the host was touched.

## What is not proven
No container started, so these are untested here: the loopback publish and `X-Forwarded-For` source address seen by nginx (the docker bridge range is trusted for that reason), Caddy 2.6.2 replacing a client's `X-Forwarded-For`, address-pool headroom, egress through `ufw`. Step 6 to 10 settle them; send me the outputs.
