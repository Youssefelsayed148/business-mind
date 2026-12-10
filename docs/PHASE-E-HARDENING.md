# Phase E hardening: what was built and checked locally (2026-12-10)

Branch `claude/pe-hardening-2026-12-10` (stacked on `claude/d1a-foundations-2026-12-09`).
All runs below are local: Postgres 16.15 + pgvector 0.6.0 in the session container (fsync off),
throwaway databases only, mocks only. **No staging, no real Meta, no real mail.** Numbers from
this container are a floor for comparison, not a production capacity figure.

## 1. Operations signals (alerting)
- `app/meta/ops_signals.py` + `python -m scripts.ops_signals [--json] [--max-<name> N]`.
  Read-only counts: jobs pending, oldest pending age, jobs failed in the last hour, scheduler
  lag, webhook deliveries failed/unrouted in the last hour, deliveries stuck in `received` for
  over 15 minutes, channel sends failed in the last hour. Exit 0 ok, 1 over a limit, 2 error.
- `scripts/ops/alert_check.py`: new `ALERT_SIGNALS_CMD` hook; when set, the mail alert runs it
  (no shell) and alerts on a non-zero exit. Test: `scripts/ops/test_alert_check.py`.
- Tests: `tests/test_ops_signals.py` 3 passed; `scripts/ops/test_alert_check.py` 24 passed.

## 2. Load checks
| Check | Command | Result in this container |
|---|---|---|
| Jobs queue, exactly-once under parallel workers | `DATABASE_URL=…/bm_load_test python -m scripts.jobs_load_check --jobs 2000 --workers 1/4/8` | 2000/2000 succeeded, `exactly_once=True` each time; 278.0, 281.5 and 238.8 claims/s |
| Webhook burst with racing duplicates | `tests/test_meta_webhook_burst.py` (240 signed posts, each message twice, 8 threads) | 1 passed; 2.89 s; 120 stored, 120 answered `duplicate`, each processed once |

**Finding (not fixed, owner decision):** queue throughput does not grow with more workers
(about 280 claims/s at 1 and 4 workers, lower at 8). Every claim is a separate
`SELECT … FOR UPDATE SKIP LOCKED … ORDER BY created_at LIMIT 1` plus a commit, and release is a
second commit. A 10,000-recipient broadcast would need roughly 35–40 s of pure queue overhead
here before any Graph call. That is acceptable for launch volumes; if broadcasts grow, the
options are batch claims (N jobs per claim) or one job per batch of recipients. No change was
made because neither is in the plan.

Not run (needs staging or D8): inbox polling under load, the one-week soak, webhook bursts
through the real edge (nginx/Cloudflare) and real Meta volume (needs the owner's OK).

## 3. Security review (local evidence)
| Area | Evidence | Status |
|---|---|---|
| Dependencies (API) | `pip-audit -r requirements.lock`: 9 known CVEs in pypdf 6.21.2 (7), dnspython 2.9.0, opentelemetry-api 1.45.1 | **Fixed**: pinned pypdf 6.21.4, dnspython 2.9.2, opentelemetry-api 1.45.2 in both locks and pyproject; re-audit "No known vulnerabilities found"; PDF tests (`test_pdf_structure`, `test_knowledge_parsers`, `test_knowledge_uploads`) 60 passed; `pip check` clean |
| Dependencies (web) | `npm audit --omit=dev` | 0 vulnerabilities |
| Token encryption and key rotation | `app/meta/credentials.py` (MultiFernet); new `python -m scripts.rotate_meta_tokens [--confirm]` (dry run by default, counts only) | Drill tested: `tests/test_rotate_meta_tokens.py` 2 passed. Staging drill still to do |
| Webhook signatures | `tests/test_meta_webhook_receiver.py` / `test_meta_webhook_signatures.py` (existing): unsigned, wrong secret, no secret configured, body cap, constant-time verify token | Covered by existing tests (not rerun) |
| Tenant isolation | `tests/test_tenant_route_matrix.py`, `test_role_matrix.py` (every tenant route in both tables, flag-on-only matrix) plus tenant A/B tests per Meta lane | Covered by existing tests (not rerun) |
| Auth and sessions | `test_auth.py`, `test_sessions.py`, `test_staff_member_revocation_race.py`, CSRF in 53 test files, A6 sign-up hardening | Covered by existing tests (not rerun) |
| Edge rules | nginx/Cloudflare config lives on the server | **Blocked**: no server access in this session |

## 4. Still open for Phase E (needs the owner or staging)
1. NTP on the VM, the offsite backup copy and a restore drill on a clean machine (server access).
2. Run `scripts.ops_signals` through `ALERT_SIGNALS_CMD` on staging and tune the limits.
3. Key-rotation drill on staging: add a new key first, `rotate_meta_tokens` dry run, `--confirm`,
   dry run shows `to_rotate=0`, then remove the old key.
4. One-week soak with test traffic, then the written test report.
5. Decide on the queue-throughput finding above before large broadcasts.
