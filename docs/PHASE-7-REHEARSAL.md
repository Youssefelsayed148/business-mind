# Phase 7: rehearsal tooling (7A) and rehearsal record (7B)

Status: **7A built and tested here on throwaway databases. 7B (the rehearsal on restored copies of the live databases) is NOT RUN; every 7B cell is empty.** Tool: `scripts/cutover/cutover_tool.py`, wrapper `scripts/cutover/rehearse_migration.sh`, tests `scripts/cutover/test_cutover_tool.py`. Design: `docs/CUTOVER-DESIGN.md`.

## 1. What 7A proved in the cloud container (Postgres 16, throwaway databases, no data)

| Check | Command | Result |
|---|---|---|
| Unit and database tests | `python -m unittest scripts.cutover.test_cutover_tool` (APP_ENV=test, TEST_DATABASE_URL set, PGPORT=5439) | 13 tests OK (chain parsing, branch refusal, compare, beat count, backup manifest, schema compatibility, inventory, foreign-key check, key check that never prints a secret and rejects an injected column name, migrate refusals) |
| Repository chains | in the test above | Many ends at `0033_sso_link`, SaaS at `0038_grant_location_scope`, one linear chain each |
| SaaS drill | `rehearse_migration.sh saas` on a throwaway database at `0031_contact_erasure` | applied 7 steps in 1.1 s, counts compare ok, old code vs new schema ok (additive only; 14 new tables), foreign keys ok |
| Many drill | `rehearse_migration.sh many` at `0030_meta_account_erasure` | applied 1 step in 0.9 s, all checks ok |
| Replay of a webhook twice | existing Many tests `test_webhook_processing.py -k duplicate` | 2 passed: a repeated event stores once and does not duplicate the message |

Limits of these results, stated plainly: the drill databases were **empty of customer data**, so the 1 s timings say nothing about the live databases and "counts compare ok" only proves the tool works. "Old code vs new schema" is the **static** half (nothing the old code needs was removed or changed, no new NOT NULL column without a default); running the old application's own test suite against the migrated schema is still to do in 7B. The single-beat check was tested on text listings only, not on real containers.

## 2. Tool reference

All subcommands read the database URL from an environment variable you name with `--db-env` and print only the database name and counts.

| Subcommand | Use |
|---|---|
| `inventory` | head, size, exact row count per table |
| `compare before.json after.json [--expect-new-tables a,b] [--expect-changed t]` | exit 1 on any unexplained difference |
| `plan` | migration steps still to run; exit 2 when the database head is not in this repository (**unknown head: stop**) |
| `migrate --apply` | refuses without `--backup-manifest` (checksum and age), without the typed `--confirm-database`, or when another run holds the advisory lock; runs `alembic upgrade head`, times it |
| `schema-dump` and `schema-compat` | old-code-against-new-schema, static |
| `keycheck --product many\|saas --key-env NAME` | decrypts a sample of stored tokens with the key ring in `NAME`; counts only |
| `fkcheck` | NOT VALID constraints and orphan rows for every foreign key |
| `beatcheck` | exactly one running Celery beat in `docker ps` |

## 3. 7B: how to run it (owner, on the staging copy, never on live)

Prerequisite: restored copies of both live databases on the staging host (6C `restore_drill.sh`), disk encrypted (Q6). For each product:

```bash
CONFIRM_DB=<typed database name> \
DATABASE_URL=<copy url> REHEARSAL_DB_URL=<same url> \
scripts/cutover/rehearse_migration.sh many ./rehearsal-many-run1
```

(`saas` the same way, with the SaaS copy.) Needs `psycopg`, `alembic` and the product's dependencies in the Python environment, and `pg_dump`. Then, in order:

1. `keycheck --product many --db-env REHEARSAL_DB_URL --key-env TOKEN_ENCRYPTION_KEY` and the SaaS one with `CHANNEL_SECRET_ENCRYPTION_KEYS` (decrypt must succeed for every checked row; the key stays in your shell and never in this chat).
2. User migration, in the order the tool documents (`scripts/identity_migrate.py`): `report`, review, `apply` with the report hash, `map-report`, `map-apply`, `verify`, `verify-mapping`.
3. Phase 5 restored-copy link check (`docs/DATA-UNIFICATION.md` section 18) if not yet done.
4. Run the whole thing twice from fresh restores; two runs in a row must give the same counts with no unexplained difference.
5. Send me the `summary.txt`, `timing.jsonl` and the JSON files (they contain table names and counts only). I record them below.

## 4. 7B record (empty until the owner runs it)

| Item | Many | SaaS |
|---|---|---|
| Live head found (F2) | | |
| Plan steps | | |
| Database size | | |
| Migration time, run 1 / run 2 | | |
| Counts compare | | |
| Old code vs new schema (static) | | |
| Foreign-key check | | |
| Key check (rows decrypted / failed) | | |
| Old application suite against migrated schema | | |
| Single beat verified on real containers | | |

User report review (classes and counts): not run. Deletion of the restored copies and its date: not done.

## 5. Change log

- 2026-11-29, Claude Code: 7A tooling written and tested on throwaway databases; 7B left empty.
