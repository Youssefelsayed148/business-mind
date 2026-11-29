#!/usr/bin/env bash
# Phase 7A: one migration rehearsal on ONE database (a restored copy or a throwaway), end to end.
#
#   CONFIRM_DB=<database name typed by you> DATABASE_URL=... REHEARSAL_DB_URL=... \
#     scripts/cutover/rehearse_migration.sh <many|saas> <out-dir>
#
# Reads the database from $REHEARSAL_DB_URL (a libpq or SQLAlchemy URL; never printed). The
# migration itself runs through alembic, which reads $DATABASE_URL, so both must point at the
# same database; the script checks that before doing anything.
#
# Steps (each prints a result and a timing line to <out-dir>/timing.jsonl):
#   1 inventory before   2 schema dump (old head)   3 plan   4 backup + manifest (pg_dump)
#   5 migrate --apply    6 inventory after + compare   7 schema compatibility (old code vs new schema)
#   8 foreign-key check
# Exit code is non-zero if any step fails. The summary table is written to <out-dir>/summary.txt.
# Needs: python (with psycopg, alembic, the product's dependencies), pg_dump, sha256sum.
set -euo pipefail

product="${1:?usage: rehearse_migration.sh <many|saas> <out-dir>}"
out="${2:?usage: rehearse_migration.sh <many|saas> <out-dir>}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"
tool="python $here/cutover_tool.py --timing-log $out/timing.jsonl"

case "$product" in
  many) versions="$root/backend/alembic/versions"; alembic_dir="$root/backend" ;;
  saas) versions="$root/modules/saas/apps/api/alembic/versions"; alembic_dir="$root/modules/saas/apps/api" ;;
  *) echo "product must be many or saas" >&2; exit 2 ;;
esac
: "${REHEARSAL_DB_URL:?set REHEARSAL_DB_URL}" "${DATABASE_URL:?set DATABASE_URL (alembic reads it)}" "${CONFIRM_DB:?type the database name in CONFIRM_DB}"
[ "$(printf %s "$REHEARSAL_DB_URL" | sed 's/^postgresql+psycopg/postgresql/')" = "$(printf %s "$DATABASE_URL" | sed 's/^postgresql+psycopg/postgresql/')" ] \
  || { echo "STOP: REHEARSAL_DB_URL and DATABASE_URL differ" >&2; exit 2; }
mkdir -p "$out"
export REHEARSAL_DB_URL

pg_url="$(printf %s "$REHEARSAL_DB_URL" | sed 's/^postgresql+psycopg/postgresql/')"
summary="$out/summary.txt"
: > "$summary"
step() { printf '%-28s %s\n' "$1" "$2" | tee -a "$summary"; }

$tool inventory --db-env REHEARSAL_DB_URL --out "$out/inventory-before.json" > /dev/null
step "1 inventory before" "ok ($(python - "$out/inventory-before.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print(f"head {d['head']}, {len(d['tables'])} tables, {d['size_bytes']} bytes")
PY
))"
$tool schema-dump --db-env REHEARSAL_DB_URL --out "$out/schema-old.json" > /dev/null
step "2 schema dump (old head)" "ok"
$tool plan --db-env REHEARSAL_DB_URL --versions-dir "$versions" > "$out/plan.json"
step "3 plan" "$(python -c "import json;d=json.load(open('$out/plan.json'));print(len(d['steps']),'step(s):',d['current_head'],'->',d['target_head'])")"

dump="$out/backup-before.dump"
t0=$(date +%s)
pg_dump --format=custom --file "$dump" "$pg_url"
t1=$(date +%s)
python - "$dump" "$out/backup-manifest.json" <<'PY'
import hashlib, json, sys
from datetime import datetime, UTC
path, manifest = sys.argv[1], sys.argv[2]
digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
json.dump({"file": path, "sha256": digest, "taken_at": datetime.now(UTC).isoformat()}, open(manifest, "w"))
PY
step "4 backup" "ok ($((t1 - t0)) s, $(stat -c %s "$dump") bytes)"

$tool migrate --db-env REHEARSAL_DB_URL --versions-dir "$versions" --alembic-dir "$alembic_dir" \
  --backup-manifest "$out/backup-manifest.json" --confirm-database "$CONFIRM_DB" --apply > "$out/migrate.json"
step "5 migrate" "$(python -c "import json;d=json.load(open('$out/migrate.json'));print('applied' if d['applied'] else 'FAILED', d['migrate_seconds'],'s')")"

$tool inventory --db-env REHEARSAL_DB_URL --out "$out/inventory-after.json" > /dev/null
set +e
$tool schema-compat "$out/schema-old.json" --db-env REHEARSAL_DB_URL > "$out/schema-compat.json"
rc_schema=$?
# Tables the migrations created are expected to be new; every other difference is unexplained.
new_tables="${EXPECT_NEW_TABLES:-$(python -c "import json;print(','.join(json.load(open('$out/schema-compat.json'))['new_tables']))")}"
$tool compare "$out/inventory-before.json" "$out/inventory-after.json" \
  --expect-new-tables "$new_tables" > "$out/compare.json"
rc_compare=$?
$tool fkcheck --db-env REHEARSAL_DB_URL > "$out/fkcheck.json"
rc_fk=$?
set -e
step "6 counts compare" "$([ $rc_compare -eq 0 ] && echo 'ok (no unexplained difference)' || echo 'DIFFERENCES: see compare.json')"
step "7 old code vs new schema" "$([ $rc_schema -eq 0 ] && echo 'ok (additive only)' || echo 'BREAKING: see schema-compat.json')"
step "8 foreign keys" "$([ $rc_fk -eq 0 ] && echo 'ok' || echo 'PROBLEMS: see fkcheck.json')"
[ $rc_compare -eq 0 ] && [ $rc_schema -eq 0 ] && [ $rc_fk -eq 0 ]
