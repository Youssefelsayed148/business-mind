#!/usr/bin/env bash
# Nightly backup of both databases, with a check and optional pruning. Meant for a systemd timer
# (ops/systemd/) or cron. Writes nothing to stdout except progress lines (journald keeps them).
#
#   scripts/ops/backup_nightly.sh --target DIR [--keep-days N] [--min-keep M] [--offsite-cmd CMD]
#
#   --target DIR       where backups go (required). Must be writable: the script tests this FIRST and
#                      fails loudly if not (for example a directory made immutable by mistake).
#   --keep-days N      after a SUCCESSFUL backup, delete backup_* folders older than N days, but never
#                      leave fewer than --min-keep (default 3). Default: no deletion at all.
#   --offsite-cmd CMD  run after a verified backup with the new folder path in $BACKUP_DIR_NEW
#                      (for example an rclone or rsync command). A failure makes the run fail.
#
# What counts as success: the backup script exits 0, the new folder exists, `sha256sum -c SHA256SUMS`
# passes. Only then is `last_success` rewritten, pruning done and the offsite command run. A failed run
# never deletes anything. `last_success` is the only file written next to the backup_* folders on
# purpose: scripts/ops/alert_check.py reads the newest entry in the folder as "the newest backup", so a
# log file there would hide a stale backup.
#
# Exit: 0 ok, 1 backup, verification or offsite failed, 2 usage or target problem.
# BACKUP_CMD (tests only) replaces `scripts/platform.sh backup --target DIR`.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
log() { echo "$(date -u +%FT%TZ) backup_nightly: $*"; }
usage() { sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

TARGET=""; KEEP_DAYS=""; MIN_KEEP=3; OFFSITE=""
while [ $# -gt 0 ]; do case "$1" in
  --target) [ $# -ge 2 ] || usage; TARGET="$2"; shift 2;;
  --keep-days) [ $# -ge 2 ] || usage; KEEP_DAYS="$2"; shift 2;;
  --min-keep) [ $# -ge 2 ] || usage; MIN_KEEP="$2"; shift 2;;
  --offsite-cmd) [ $# -ge 2 ] || usage; OFFSITE="$2"; shift 2;;
  -h|--help) usage;;
  *) echo "unknown argument $1" >&2; usage;; esac; done
[ -n "$TARGET" ] || { echo "--target DIR is required" >&2; usage; }
case "$KEEP_DAYS" in ""|*[!0-9]*) [ -z "$KEEP_DAYS" ] || { echo "--keep-days must be a whole number" >&2; exit 2; };; esac
case "$MIN_KEEP" in ""|*[!0-9]*) echo "--min-keep must be a whole number" >&2; exit 2;; esac

# 1. The target must be writable BEFORE anything else (a locked or full target fails here, loudly).
mkdir -p "$TARGET" 2>/dev/null || { log "FAILED: cannot create $TARGET"; exit 2; }
probe="$TARGET/.write_probe.$$"
( : > "$probe" ) 2>/dev/null && rm -f "$probe" || { log "FAILED: $TARGET is not writable (read-only, full or immutable)"; exit 2; }

# 2. Back up.
before=$(find "$TARGET" -maxdepth 1 -type d -name 'backup_*' | sort)
log "starting backup into $TARGET"
if [ -n "${BACKUP_CMD:-}" ]; then
  $BACKUP_CMD "$TARGET" || { log "FAILED: backup command exited non-zero"; exit 1; }
else
  "$ROOT/scripts/platform.sh" backup --target "$TARGET" || { log "FAILED: backup command exited non-zero"; exit 1; }
fi
after=$(find "$TARGET" -maxdepth 1 -type d -name 'backup_*' | sort)
new=$(comm -13 <(printf '%s\n' "$before") <(printf '%s\n' "$after") | tail -n 1)
[ -n "$new" ] && [ -d "$new" ] || { log "FAILED: no new backup folder appeared"; exit 1; }

# 3. Verify.
( cd "$new" && sha256sum -c SHA256SUMS > /dev/null 2>&1 ) || { log "FAILED: checksum verification of $new"; exit 1; }
log "verified $new"
date -u +%FT%TZ > "$TARGET/last_success"

# 4. Optional offsite copy, then pruning (only after success).
if [ -n "$OFFSITE" ]; then
  BACKUP_DIR_NEW="$new" bash -c "$OFFSITE" > /dev/null || { log "FAILED: offsite command (backup itself is verified and kept)"; exit 1; }
  log "offsite command ok"
fi
if [ -n "$KEEP_DAYS" ]; then
  mapfile -t all < <(find "$TARGET" -maxdepth 1 -type d -name 'backup_*' | sort -r)   # newest first
  mapfile -t old < <(find "$TARGET" -maxdepth 1 -type d -name 'backup_*' -mtime +"$KEEP_DAYS")
  removed=0
  for i in "${!all[@]}"; do
    [ $((i + 1)) -gt "$MIN_KEEP" ] || continue          # never touch the newest MIN_KEEP
    for o in "${old[@]}"; do
      if [ "$o" = "${all[$i]}" ]; then rm -rf -- "${all[$i]}"; removed=$((removed + 1)); break; fi
    done
  done
  log "pruned $removed folder(s) older than $KEEP_DAYS days (always keeping the newest $MIN_KEEP)"
fi
log "DONE"
