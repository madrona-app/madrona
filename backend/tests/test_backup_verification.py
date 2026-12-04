"""
Backup verification (app/tasks/backup.py): the daily check that the
database's base backups and WAL archive are where
docs/operations/backup-and-restore.md puts them.

It had never been tested, and it had three faults:
  * it read the WAL archive in one request of 100 objects, the oldest
    first, so once a day's archiving passed 100 segments it saw only old
    ones and reported the archive stale every day;
  * it judged the archive by the age of its newest file, but a quiet
    database writes no WAL, so a library closed overnight would have been
    reported failing each morning;
  * it couldn't be pointed at an S3-compatible store other than AWS.

Invariants under test:
  * WAL segment numbers across logs, timelines and segment sizes;
  * nothing is checked without a bucket;
  * every page of a listing is read: 1,500 segments, the newest found;
  * the archive is judged against where the database is: a quiet database
    passes however old its newest segment, an archive segments behind
    fails, a failing archive_command fails until one succeeds;
  * .backup and .history files aren't segments; a new timeline counts on;
  * a missing or stale base backup fails, and one without COMPLETE (it
    didn't finish) doesn't count; no WAL fails; a database or a
    bucket that can't be read is reported, not raised;
  * failures are emailed, escaped in the HTML;
  * the endpoint and keys reach boto3 when set, and only then;
  * the query the check asks the database runs on Postgres.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from botocore.exceptions import ClientError

from app.tasks import backup

NOW = datetime.now(UTC)
MB16 = 16 * 1024 * 1024


def segment(number: int, timeline: int = 1, per_log: int = 256) -> str:
    return f"{timeline:08X}{number // per_log:08X}{number % per_log:08X}"


class FakeBucket:
    """list_objects_v2 as boto3's paginator gives it: sorted keys, pages."""

    def __init__(self, objects: dict[str, datetime], page_size: int = 1000, error: Exception | None = None):
        self.objects, self.page_size, self.error = objects, page_size, error
        self.pages_read = 0

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, Bucket, Prefix, Delimiter=None):  # boto3's argument names
        if self.error is not None:
            raise self.error
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        if Delimiter:
            keys = sorted({Prefix + k[len(Prefix):].split(Delimiter)[0] + Delimiter
                           for k in keys if Delimiter in k[len(Prefix):]})
        for start in range(0, len(keys), self.page_size):
            self.pages_read += 1
            chunk = keys[start:start + self.page_size]
            if Delimiter:
                yield {"CommonPrefixes": [{"Prefix": k} for k in chunk]}
            else:
                yield {"Contents": [{"Key": k, "LastModified": self.objects[k]} for k in chunk]}


def base_backup(days_ago: float, *, complete: bool = True) -> dict[str, datetime]:
    taken = NOW - timedelta(days=days_ago)
    objects = {f"basebackup/{taken:%Y%m%d_%H%M%S}/base.tar.gz": taken}
    if complete:
        objects[f"basebackup/{taken:%Y%m%d_%H%M%S}/COMPLETE"] = taken
    return objects


def wal(numbers, *, timeline=1, at=NOW) -> dict[str, datetime]:
    return {f"wal/{segment(n, timeline)}": at for n in numbers}


def database(current: str, **archiver) -> backup.DatabaseWal:
    values = {"last_archived_wal": None, "last_archived_at": NOW - timedelta(minutes=1),
              "last_failed_wal": None, "last_failed_at": None}
    values.update(archiver)
    return backup.DatabaseWal(current=current, segment_bytes=MB16, **values)


@pytest.fixture
def setup(monkeypatch):
    """Point the task at a fake bucket and database; collect what it emails."""
    state = NS(bucket=FakeBucket({}), database=None, sent=[], settings=NS(
        backup_s3_bucket="backups", backup_s3_endpoint_url="", backup_s3_access_key_id="",
        backup_s3_secret_access_key="", backup_alert_emails="ops@example.org, it@example.org",
        aws_region="us-east-1",
    ))

    def database_wal():
        if isinstance(state.database, Exception):
            raise state.database
        return state.database

    monkeypatch.setattr("app.config.get_settings", lambda: state.settings)
    monkeypatch.setattr(backup, "_client", lambda settings: state.bucket)
    monkeypatch.setattr(backup, "_database_wal", database_wal)
    monkeypatch.setattr("app.services.email_service.get_email_service",
                        lambda: NS(send_email=lambda **kw: state.sent.append(kw)))
    return state


def run(state):
    return backup.verify_backups.run()


class TestSegmentNumbers:
    @pytest.mark.parametrize("name, size, number", [
        ("000000010000000000000004", MB16, 4),
        ("0000000100000001000000FF", MB16, 511),
        ("000000010000000200000000", MB16, 512),
        ("000000020000000100000000", MB16, 256),  # the timeline doesn't count
        ("000000010000000200000003", 64 * 1024 * 1024, 131),  # 64 to a log
    ])
    def test_numbers(self, name, size, number):
        assert backup.segment_number(name, size) == number

    def test_the_helper_names_segments_as_postgres_does(self):
        assert segment(511) == "0000000100000001000000FF"


class TestVerifyBackups:
    def test_nothing_is_checked_without_a_bucket(self, setup):
        setup.settings.backup_s3_bucket = ""
        assert run(setup) == {"status": "skipped", "reason": "BACKUP_S3_BUCKET not set"}
        assert setup.sent == []

    def test_healthy_reading_every_page(self, setup):
        # 1,500 segments over two pages; the newest is on the second.
        objects = {**base_backup(2), **wal(range(1, 1501), at=NOW - timedelta(hours=1))}
        objects["wal/" + segment(1500) + ".00000028.backup"] = NOW
        objects["wal/00000002.history"] = NOW
        setup.bucket = FakeBucket(objects)
        setup.database = database(segment(1501))
        result = run(setup)
        assert result["status"] == "passed", result
        assert setup.bucket.pages_read >= 3
        assert result["checks"]["wal_archive"] == f"OK: {segment(1500)} archived; the database is writing {segment(1501)}"
        assert result["checks"]["wal_last_24h"] == "1500 segments archived in the last 24 hours"
        assert setup.sent == []

    def test_a_quiet_database_passes_however_old_its_newest_segment(self, setup):
        setup.bucket = FakeBucket({**base_backup(5), **wal(range(1, 40), at=NOW - timedelta(days=3))})
        setup.database = database(segment(40), last_archived_at=NOW - timedelta(days=3))
        result = run(setup)
        assert result["status"] == "passed", result
        assert result["checks"]["wal_last_24h"] == "0 segments archived in the last 24 hours"

    def test_an_archive_behind_the_database_fails_and_is_emailed(self, setup):
        setup.bucket = FakeBucket({**base_backup(1), **wal(range(1, 40))})
        setup.database = database(segment(45))
        result = run(setup)
        assert result["status"] == "failed"
        [failure] = result["failures"]
        assert segment(39) in failure and segment(45) in failure and "6 segments behind" in failure
        [mail] = setup.sent
        assert mail["to"] == ["ops@example.org", "it@example.org"]
        assert mail["subject"] == "Madrona Backup Verification FAILED" and failure in mail["text"]

    def test_slack_for_the_segment_being_archived(self, setup):
        setup.bucket = FakeBucket({**base_backup(1), **wal(range(1, 40))})
        setup.database = database(segment(41))
        assert run(setup)["status"] == "passed"

    def test_a_failing_archive_command_fails_until_one_succeeds(self, setup):
        setup.bucket = FakeBucket({**base_backup(1), **wal(range(1, 40))})
        setup.database = database(segment(40), last_failed_wal=segment(40),
                                  last_failed_at=NOW - timedelta(minutes=5),
                                  last_archived_at=NOW - timedelta(hours=2))
        result = run(setup)
        assert result["status"] == "failed"
        assert f"failed to archive {segment(40)}" in result["failures"][0]
        # A later success clears it.
        setup.database = database(segment(40), last_failed_wal=segment(40),
                                  last_failed_at=NOW - timedelta(hours=3),
                                  last_archived_at=NOW - timedelta(hours=2))
        assert run(setup)["status"] == "passed"

    def test_a_new_timeline_counts_on(self, setup):
        # After a point-in-time recovery the database writes timeline 2.
        setup.bucket = FakeBucket({**base_backup(1), **wal(range(1, 17)), **wal([17, 18], timeline=2)})
        setup.database = database(segment(19, timeline=2))
        result = run(setup)
        assert result["status"] == "passed", result
        assert segment(18, timeline=2) in result["checks"]["wal_archive"]

    @pytest.mark.parametrize("objects, says", [
        (wal(range(1, 5)), "No complete base backups found"),
        ({**base_backup(9), **wal(range(1, 5))}, "is 9.0 days old"),
        # A newer backup that never finished doesn't count.
        ({**base_backup(9), **base_backup(1, complete=False), **wal(range(1, 5))}, "is 9.0 days old"),
        ({**base_backup(1, complete=False), **wal(range(1, 5))}, "No complete base backups found"),
        (base_backup(1), "No WAL segments found"),
    ])
    def test_missing_or_stale(self, setup, objects, says):
        setup.bucket = FakeBucket(objects)
        setup.database = database(segment(5))
        result = run(setup)
        assert result["status"] == "failed"
        assert any(says in failure for failure in result["failures"]), result["failures"]

    def test_a_database_that_cant_be_asked_is_reported(self, setup):
        setup.bucket = FakeBucket({**base_backup(1), **wal(range(1, 5))})
        setup.database = RuntimeError("connection refused")
        result = run(setup)
        assert result["status"] == "failed"
        assert result["failures"] == ["Could not ask the database where its WAL is: connection refused"]
        assert result["checks"]["base_backup"].startswith("OK:")

    def test_a_bucket_that_cant_be_read_is_reported(self, setup):
        denied = ClientError({"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "ListObjectsV2")
        setup.bucket = FakeBucket({}, error=denied)
        setup.database = database(segment(5))
        result = run(setup)
        assert result["status"] == "failed"
        assert set(result["checks"]) == {"base_backup", "wal_archive"}
        assert all("AccessDenied" in failure for failure in result["failures"])

    def test_the_email_escapes_what_it_quotes(self, setup):
        denied = ClientError({"Error": {"Code": "X", "Message": "<script>alert(1)</script>"}}, "ListObjectsV2")
        setup.bucket = FakeBucket({}, error=denied)
        setup.database = database(segment(5))
        run(setup)
        [mail] = setup.sent
        assert "<script>" not in mail["html"] and "&lt;script&gt;" in mail["html"]
        assert "<script>" in mail["text"]

    def test_no_email_without_recipients(self, setup):
        setup.settings.backup_alert_emails = ""
        setup.bucket = FakeBucket({})
        setup.database = database(segment(5))
        assert run(setup)["status"] == "failed"
        assert setup.sent == []


class TestTheClient:
    def _options(self, monkeypatch, **settings):
        seen = {}
        monkeypatch.setattr("boto3.client", lambda service, **options: seen.update(service=service, **options))
        values = {"aws_region": "eu-west-1", "backup_s3_endpoint_url": "", "backup_s3_access_key_id": "",
                  "backup_s3_secret_access_key": ""}
        values.update(settings)
        backup._client(NS(**values))
        return seen

    def test_aws_by_default(self, monkeypatch):
        assert self._options(monkeypatch) == {"service": "s3", "region_name": "eu-west-1"}

    def test_an_endpoint_and_keys_of_its_own(self, monkeypatch):
        assert self._options(
            monkeypatch, backup_s3_endpoint_url="https://s3.example.org",
            backup_s3_access_key_id="id", backup_s3_secret_access_key="secret",
        ) == {"service": "s3", "region_name": "eu-west-1", "endpoint_url": "https://s3.example.org",
              "aws_access_key_id": "id", "aws_secret_access_key": "secret"}

    def test_half_a_key_pair_is_not_used(self, monkeypatch):
        assert "aws_access_key_id" not in self._options(monkeypatch, backup_s3_access_key_id="id")


def test_the_database_query_runs_on_postgres(db_session, monkeypatch):
    bind = db_session.get_bind()
    url = getattr(bind, "engine", bind).url.render_as_string(hide_password=False)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    found = backup._database_wal()
    assert len(found.current) == 24 and int(found.current, 16) >= 0
    assert found.segment_bytes >= 1024 * 1024 and found.segment_bytes & (found.segment_bytes - 1) == 0
