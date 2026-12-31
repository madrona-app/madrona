#!/bin/bash
# Fill an empty data directory from a base backup in
# s3://$BACKUP_S3_BUCKET/basebackup/, and have Postgres, when it next starts,
# replay the WAL archive in s3://$BACKUP_S3_BUCKET/wal/ up to a moment, or to
# the end of the archive when none is given. Then it opens for use, on a new
# timeline.
#
#   prepare-recovery.sh                              # everything archived
#   prepare-recovery.sh '2026-12-04 16:49:48+00'     # up to that moment
#   prepare-recovery.sh '2026-12-04 16:49:48+00' 20261204_164455
#                                                    # from that base backup
#
# Without a base backup named, it takes the newest complete one started
# before the moment. Runs in a one-off container on the emptied volume; see
# docs/operations/backup-and-restore.md:
#
#   docker compose -f docker-compose.yml -f docker-compose.backup.yml \
#     run --rm --no-deps --entrypoint /backup/prepare-recovery.sh postgres '<moment>'
set -euo pipefail

: "${BACKUP_S3_BUCKET:?BACKUP_S3_BUCKET is not set: run this with docker-compose.backup.yml}"
target="${1:-}"
base="${2:-}"
data="${PGDATA:-/var/lib/postgresql/data}"

endpoint=()
if [ -n "${BACKUP_S3_ENDPOINT_URL:-}" ]; then
  endpoint=(--endpoint-url "$BACKUP_S3_ENDPOINT_URL")
fi
s3() { aws "${endpoint[@]}" s3 "$@"; }

if [ -n "$(ls -A "$data" 2>/dev/null)" ]; then
  echo "$data is not empty. Recover into an empty volume; keep the old one until this one is checked." >&2
  exit 1
fi

if [ -z "$base" ]; then
  before="99999999_999999"
  if [ -n "$target" ]; then
    before=$(date -u -d "$target" +%Y%m%d_%H%M%S)
  fi
  base=$(s3 ls --recursive "s3://${BACKUP_S3_BUCKET}/basebackup/" \
    | awk '{print $4}' \
    | sed -nE 's#^basebackup/([0-9]{8}_[0-9]{6})/COMPLETE$#\1#p' \
    | awk -v before="$before" '$1 < before' \
    | sort | tail -n 1)
  if [ -z "$base" ]; then
    echo "No complete base backup in s3://${BACKUP_S3_BUCKET}/basebackup/ before ${target:-now}." >&2
    exit 1
  fi
fi

echo "Restoring base backup ${base}"
mkdir -p "$data"
s3 cp --only-show-errors "s3://${BACKUP_S3_BUCKET}/basebackup/${base}/base.tar.gz" - | tar -xzf - -C "$data"

# Settings of an earlier recovery are in every base backup taken since. Left
# in, the moment it stopped at would stop this one there too.
conf="$data/postgresql.auto.conf"
kept=$(grep -vE '^[[:space:]]*(restore_command|recovery_target[a-z_]*)[[:space:]]*=|^# Added by prepare-recovery' "$conf" || true)
{
  printf '%s\n\n' "$kept"
  echo "# Added by prepare-recovery.sh: replay the WAL archive, then open."
  echo "restore_command = '/backup/restore-wal.sh %f %p'"
  if [ -n "$target" ]; then
    echo "recovery_target_time = '${target}'"
  fi
  echo "recovery_target_action = 'promote'"
} > "$conf"
touch "$data/recovery.signal"
chown -R postgres:postgres "$data"
chmod 700 "$data"

echo "Ready. Start postgres: it replays the archive${target:+ to ${target}}, then opens."
