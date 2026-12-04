#!/bin/bash
# A base backup of the database cluster, to
# s3://$BACKUP_S3_BUCKET/basebackup/<YYYYMMDD_HHMMSS>/: base.tar.gz (from
# pg_basebackup, with the WAL it needs), then COMPLETE once that has all
# arrived. A backup without COMPLETE didn't finish: prepare-recovery.sh
# doesn't use it and the worker's daily check doesn't count it.
#
# Runs inside the postgres container, where docker-compose.backup.yml mounts
# it and sets the bucket and keys:
#
#   docker compose -f docker-compose.yml -f docker-compose.backup.yml \
#     exec -T postgres /backup/base-backup.sh
#
# docs/operations/backup-and-restore.md has the cron line.
set -euo pipefail

: "${BACKUP_S3_BUCKET:?BACKUP_S3_BUCKET is not set: run this with docker-compose.backup.yml}"

endpoint=()
if [ -n "${BACKUP_S3_ENDPOINT_URL:-}" ]; then
  endpoint=(--endpoint-url "$BACKUP_S3_ENDPOINT_URL")
fi
s3() { aws "${endpoint[@]}" s3 "$@"; }

stamp=$(date -u +%Y%m%d_%H%M%S)
where="s3://${BACKUP_S3_BUCKET}/basebackup/${stamp}"
user="${POSTGRES_USER:-postgres}"

# A stream's size isn't known in advance. The AWS CLI sizes its upload parts
# from this; the cluster's size is more than its compressed backup.
size=$(psql -U "$user" -d postgres -Atc "SELECT sum(pg_database_size(datname)) FROM pg_database")

echo "Base backup of ${size} bytes to ${where}/"
pg_basebackup -U "$user" -D - -Ft -X fetch --checkpoint=fast \
  | gzip \
  | s3 cp --only-show-errors --expected-size "$size" - "${where}/base.tar.gz"
printf '%s\n' "$stamp" | s3 cp --only-show-errors - "${where}/COMPLETE"
echo "Done: ${where}/"
