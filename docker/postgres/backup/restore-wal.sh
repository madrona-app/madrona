#!/bin/bash
# Postgres's restore_command while it recovers (set by prepare-recovery.sh):
# fetch one file from s3://$BACKUP_S3_BUCKET/wal/.
#
#   restore-wal.sh <name> <where to put it>
#
# Exit 1 means there is no such file, which is how Postgres learns that it has
# reached the end of the archive. Any other trouble exits 200, on which it
# stops. The AWS CLI exits 1 for both, and a store that couldn't be reached
# would pass for the end: the database would open without the changes after it.
set -euo pipefail

endpoint=()
if [ -n "${BACKUP_S3_ENDPOINT_URL:-}" ]; then
  endpoint=(--endpoint-url "$BACKUP_S3_ENDPOINT_URL")
fi
where="s3://${BACKUP_S3_BUCKET}/wal/$1"

status=0
listed=$(aws "${endpoint[@]}" s3 ls "$where") || status=$?
# 1 is an empty listing.
[ "$status" -le 1 ] || exit 200
# The listing is by prefix; this name exactly.
awk -v name="$1" '$4 == name { found = 1 } END { exit !found }' <<< "$listed" || exit 1
aws "${endpoint[@]}" s3 cp --only-show-errors "$where" "$2" || exit 200
