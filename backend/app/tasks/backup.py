"""
Backup verification.

Checks, once a day (celery_app.beat_schedule), that the database's backups
are where docs/operations/backup-and-restore.md puts them, in the bucket
BACKUP_S3_BUCKET:

    basebackup/<YYYYMMDD_HHMMSS>/   a base backup (pg_basebackup), and
                                    COMPLETE once it has all arrived
    wal/<segment>                   each WAL segment, as archive_command
                                    sends it

docker-compose.backup.yml and docker/postgres/backup/base-backup.sh put
them there.

1. The newest complete base backup is less than
   ``BASE_BACKUP_MAX_AGE_DAYS`` old. One without COMPLETE didn't finish and
   doesn't count.
2. The WAL archive has caught up with the database: its newest segment is
   at most ``WAL_MAX_SEGMENTS_BEHIND`` behind the one the database is
   writing, and the database's archiver hasn't failed since it last
   succeeded. A quiet database writes no WAL, so this asks the database
   where it is rather than how old the newest file is, and doesn't cry wolf
   overnight.

A failed check is emailed to BACKUP_ALERT_EMAILS. Nothing is checked when
BACKUP_S3_BUCKET isn't set. BACKUP_S3_ENDPOINT_URL points the check at an
S3-compatible store other than AWS (SeaweedFS, MinIO, Backblaze B2, ...);
BACKUP_S3_ACCESS_KEY_ID and BACKUP_S3_SECRET_ACCESS_KEY give it keys of its
own, else boto3's usual chain (AWS_ACCESS_KEY_ID and so on).
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.celery_app import celery_app
from app.sentry_crons import cron_monitor
from app.tasks.base import SystemTask

logger = logging.getLogger(__name__)

BASE_BACKUP_MAX_AGE_DAYS = 8  # a weekly base backup, and a day's grace
# The segment being written, the one just finished (being archived), and one
# more of slack for the moment a segment switches.
WAL_MAX_SEGMENTS_BEHIND = 2

_SEGMENT = re.compile(r"^[0-9A-F]{24}$")
_BASE_BACKUP = re.compile(r"^\d{8}_\d{6}$")


@dataclass
class DatabaseWal:
    """Where the database's WAL is, from the database itself."""

    current: str  # the segment being written, as pg_walfile_name names it
    segment_bytes: int
    last_archived_wal: str | None
    last_archived_at: datetime | None
    last_failed_wal: str | None
    last_failed_at: datetime | None


def segment_number(name: str, segment_bytes: int) -> int:
    """A WAL segment file's place in the WAL, whatever its timeline.

    A name is the timeline, then the log and segment numbers, eight hex
    digits each; a log holds 4 GiB of WAL.
    """
    per_log = 0x1_0000_0000 // segment_bytes
    return int(name[8:16], 16) * per_log + int(name[16:24], 16)


def _client(settings):
    import boto3

    options: dict = {"region_name": settings.aws_region}
    if settings.backup_s3_endpoint_url:
        options["endpoint_url"] = settings.backup_s3_endpoint_url
    if settings.backup_s3_access_key_id and settings.backup_s3_secret_access_key:
        options["aws_access_key_id"] = settings.backup_s3_access_key_id
        options["aws_secret_access_key"] = settings.backup_s3_secret_access_key
    return boto3.client("s3", **options)


def _database_wal() -> DatabaseWal:
    from sqlalchemy import text

    from app.tasks.rls_helpers import admin_db_session

    with admin_db_session() as db:
        row = db.execute(text(
            "SELECT pg_walfile_name(pg_current_wal_lsn()),"
            " (SELECT setting::bigint FROM pg_settings WHERE name = 'wal_segment_size'),"
            " a.last_archived_wal, a.last_archived_time, a.last_failed_wal, a.last_failed_time"
            " FROM pg_stat_archiver a"
        )).one()
    return DatabaseWal(*row)


def _base_backups(s3, bucket: str) -> list[str]:
    """The base backups that finished: those with COMPLETE."""
    names = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="basebackup/"):
        for obj in page.get("Contents", []):
            parts = obj["Key"].split("/")
            if len(parts) == 3 and parts[2] == "COMPLETE" and _BASE_BACKUP.match(parts[1]):
                names.append(parts[1])
    return names


def _wal_segments(s3, bucket: str) -> list[tuple[str, datetime]]:
    """Every archived segment (not .backup or .history files), all pages of them."""
    found = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="wal/"):
        for obj in page.get("Contents", []):
            name = obj["Key"].rsplit("/", 1)[-1]
            if _SEGMENT.match(name):
                found.append((name, obj["LastModified"]))
    return found


def _check_base_backup(s3, bucket: str, now: datetime, checks: dict, failures: list) -> None:
    names = _base_backups(s3, bucket)
    if not names:
        checks["base_backup"] = "FAIL: no complete base backups in basebackup/"
        failures.append("No complete base backups found in basebackup/")
        return
    newest = max(names)
    taken = datetime.strptime(newest, "%Y%m%d_%H%M%S").replace(tzinfo=UTC)
    age_days = (now - taken).total_seconds() / 86400
    if age_days > BASE_BACKUP_MAX_AGE_DAYS:
        checks["base_backup"] = f"FAIL: {newest} is {age_days:.1f} days old (threshold {BASE_BACKUP_MAX_AGE_DAYS})"
        failures.append(
            f"The newest base backup, {newest}, is {age_days:.1f} days old; "
            f"the threshold is {BASE_BACKUP_MAX_AGE_DAYS} days"
        )
    else:
        checks["base_backup"] = f"OK: {newest} ({age_days:.1f} days old)"


def _check_wal(s3, bucket: str, now: datetime, checks: dict, failures: list) -> None:
    segments = _wal_segments(s3, bucket)
    day = sum(1 for _, modified in segments if modified >= now - timedelta(hours=24))
    checks["wal_last_24h"] = f"{day} segments archived in the last 24 hours"
    try:
        database = _database_wal()
    except Exception as error:  # noqa: BLE001 - reported, not raised
        checks["wal_archive"] = f"ERROR: could not ask the database: {error}"
        failures.append(f"Could not ask the database where its WAL is: {error}")
        return
    if (database.last_failed_at is not None
            and (database.last_archived_at is None or database.last_failed_at > database.last_archived_at)):
        checks["wal_archive"] = f"FAIL: archiving {database.last_failed_wal} failed at {database.last_failed_at}"
        failures.append(
            f"The database failed to archive {database.last_failed_wal} at "
            f"{database.last_failed_at:%Y-%m-%d %H:%M UTC} and has archived nothing since: "
            "check archive_command and the bucket"
        )
        return
    if not segments:
        checks["wal_archive"] = "FAIL: no WAL segments in wal/"
        failures.append("No WAL segments found in wal/: is archive_command sending them here?")
        return
    newest = max((name for name, _ in segments), key=lambda name: (segment_number(name, database.segment_bytes), name))
    behind = segment_number(database.current, database.segment_bytes) - segment_number(newest, database.segment_bytes)
    if behind > WAL_MAX_SEGMENTS_BEHIND:
        checks["wal_archive"] = f"FAIL: newest archived {newest} is {behind} segments behind {database.current}"
        failures.append(
            f"The newest archived WAL segment, {newest}, is {behind} segments behind the one "
            f"the database is writing, {database.current}"
        )
    else:
        checks["wal_archive"] = f"OK: {newest} archived; the database is writing {database.current}"


@celery_app.task(
    base=SystemTask,
    name='app.tasks.backup.verify_backups',
    max_retries=2,
    autoretry_for=(Exception,),
    retry_backoff=True,
    soft_time_limit=120,
    time_limit=180,
)
@cron_monitor("verify-backups")
def verify_backups() -> dict:
    """Check the database's backups; email BACKUP_ALERT_EMAILS if they fail."""
    from botocore.exceptions import BotoCoreError, ClientError

    from app.config import get_settings

    settings = get_settings()
    bucket = settings.backup_s3_bucket
    if not bucket:
        logger.info("backup_verify_skipped: BACKUP_S3_BUCKET not configured")
        return {'status': 'skipped', 'reason': 'BACKUP_S3_BUCKET not set'}

    s3 = _client(settings)
    now = datetime.now(UTC)
    checks: dict = {}
    failures: list[str] = []
    for name, check in (("base_backup", _check_base_backup), ("wal_archive", _check_wal)):
        try:
            check(s3, bucket, now, checks, failures)
        except (BotoCoreError, ClientError) as error:
            checks[name] = f"ERROR: {error}"
            failures.append(f"Could not read the bucket {bucket}: {error}")

    if failures:
        logger.error("backup_verify_failed", extra={'checks': checks, 'failures': failures})
        _send_alert(settings, failures, checks)
        return {'status': 'failed', 'checks': checks, 'failures': failures}
    logger.info("backup_verify_passed", extra={'checks': checks})
    return {'status': 'passed', 'checks': checks}


def _send_alert(settings, failures: list[str], checks: dict) -> None:
    """Send email alert about backup verification failures."""
    if not settings.backup_alert_emails:
        logger.warning(
            "backup_alert_skipped: BACKUP_ALERT_EMAILS not configured"
        )
        return

    from app.services.email_service import get_email_service

    recipients = [
        e.strip() for e in settings.backup_alert_emails.split(',') if e.strip()
    ]
    if not recipients:
        return

    failure_lines = '\n'.join(f'  - {f}' for f in failures)
    check_lines = '\n'.join(f'  {k}: {v}' for k, v in checks.items())
    when = datetime.now(UTC).isoformat()
    bucket = settings.backup_s3_bucket

    subject = 'Madrona Backup Verification FAILED'
    text = (
        f'Backup verification failed at {when}\n\n'
        f'Failures:\n{failure_lines}\n\n'
        f'All checks:\n{check_lines}\n\n'
        f'Bucket: {bucket}\n'
        f'Action required: Investigate immediately.\n'
    )
    # What goes in comes from the bucket and the database: escape it.
    e = html.escape
    page = (
        f'<h2>Backup Verification Failed</h2>'
        f'<p>Time: {e(when)}</p>'
        f'<h3>Failures</h3><ul>'
        + ''.join(f'<li>{e(f)}</li>' for f in failures)
        + '</ul>'
        '<h3>All Checks</h3><ul>'
        + ''.join(f'<li><strong>{e(k)}</strong>: {e(str(v))}</li>' for k, v in checks.items())
        + '</ul>'
        f'<p>Bucket: <code>{e(bucket)}</code></p>'
        f'<p><strong>Action required:</strong> Investigate immediately.</p>'
    )

    email_service = get_email_service()
    email_service.send_email(
        channel='notifications',
        to=recipients,
        subject=subject,
        html=page,
        text=text,
        tags={'type': 'backup-alert'},
    )
