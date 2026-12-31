"""
The compose stack runs what the code expects to be running.

The periodic tasks in ``celery_app.beat_schedule`` (Library notices, overdue
loans declared lost, loans anonymized as each library's privacy settings say,
publishing schedules, backup verification) run only when a Celery scheduler
sends them. docker-compose.yml had workers and no scheduler, so on a
self-hosted install none of them ever ran, with nothing to say so. And
docker-compose.release.yml, which points the services built from source at
published images, had missed one of them (pipeline-worker), which would have
had ``pull`` look for an image that doesn't exist.

Invariants under test:
  * exactly one service runs the scheduler (two would send every task
    twice), from the backend's image, restarted if it stops;
  * every scheduled task goes to a queue some worker consumes;
  * every service built from source has a published image in the release
    override, the same one the base builds;
  * the backup overlay (docker-compose.backup.yml) archives WAL where the
    daily check (app/tasks/backup.py) looks; base-backup.sh and
    prepare-recovery.sh use the same layout, COMPLETE written last; the
    scripts are mounted, executable and valid bash;
  * a recovery isn't cut short in silence: prepare-recovery.sh clears what
    an earlier recovery left in the settings, and restore-wal.sh tells a
    file that isn't there from a store it couldn't reach.
"""

from __future__ import annotations

import os
import pathlib
import re
import shlex
import shutil
import subprocess
import tarfile

import pytest
import yaml

_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent


def _services(name: str) -> dict:
    return yaml.safe_load((_ROOT / name).read_text())["services"]


def _command(service: dict) -> list[str]:
    command = service.get("command") or []
    return shlex.split(command) if isinstance(command, str) else list(command)


def _celery(service: dict, subcommand: str) -> bool:
    command = _command(service)
    return command[:1] == ["celery"] and subcommand in command


@pytest.fixture(scope="module")
def base() -> dict:
    return _services("docker-compose.yml")


class TestTheScheduler:
    def test_exactly_one_service_runs_it(self, base):
        schedulers = [name for name, service in base.items() if _celery(service, "beat")]
        assert schedulers == ["celery-beat"]
        # Not folded into a worker (celery worker -B) either: that is a second
        # scheduler for each worker started.
        for name, service in base.items():
            if _celery(service, "worker"):
                assert "-B" not in _command(service) and "--beat" not in _command(service), name

    def test_it_runs_the_backends_code_and_stays_up(self, base):
        beat, backend = base["celery-beat"], base["backend"]
        assert beat["image"] == backend["image"] and beat["build"] == backend["build"]
        assert beat.get("restart") == "unless-stopped"
        assert "profiles" not in beat, "it must start with the stack, not on request"
        assert "replicas" not in (beat.get("deploy") or {})
        # Its schedule goes where the image's unprivileged user may write, and
        # the healthcheck reads the same file.
        command = _command(beat)
        schedule = command[command.index("--schedule") + 1]
        assert schedule.startswith("/tmp/")
        assert schedule in " ".join(beat["healthcheck"]["test"])

    def test_every_scheduled_task_reaches_a_worker(self, base):
        from app.celery_app import celery_app

        consumed: set[str] = set()
        for service in base.values():
            if _celery(service, "worker"):
                command = _command(service)
                queues = command[command.index("-Q") + 1] if "-Q" in command else "celery"
                consumed |= set(queues.split(","))
        assert consumed, "no worker"

        router = celery_app.amqp.router
        for name, entry in celery_app.conf.beat_schedule.items():
            queue = (entry.get("options") or {}).get("queue")
            if queue is None:
                route = router.route({}, entry["task"])
                queue = getattr(route.get("queue"), "name", route.get("queue"))
            queue = queue or celery_app.conf.task_default_queue
            assert queue in consumed, f"{name} goes to {queue!r}, which no worker consumes ({sorted(consumed)})"


class TestTheReleaseOverride:
    def test_every_service_built_from_source_has_a_published_image(self, base):
        release = _services("docker-compose.release.yml")
        published = {
            "./backend": "madrona-backend",
            "./frontend": "madrona-frontend",
            "./docker/postgres": "madrona-postgres",
        }
        built = {name: service["build"]["context"] for name, service in base.items() if service.get("build")}
        assert built, "nothing is built from source"
        for name, context in built.items():
            assert name in release, f"{name} is built from {context} but has no published image"
            image = release[name]["image"]
            assert f"/{published[context]}:" in image and "${MADRONA_VERSION" in image, (name, image)
            assert release[name].get("pull_policy") == "always", name


class TestTheBackupOverlay:
    @pytest.fixture(scope="class")
    def postgres(self) -> dict:
        overlay = _services("docker-compose.backup.yml")
        assert set(overlay) == {"postgres"}, "the overlay changes only the database"
        return overlay["postgres"]

    @staticmethod
    def _script(name: str) -> pathlib.Path:
        return _ROOT / "docker" / "postgres" / "backup" / name

    def test_archiving_is_on_and_goes_where_the_check_looks(self, postgres):
        settings = dict(arg.split("=", 1) for arg in postgres["command"] if "=" in arg)
        assert postgres["command"][0] == "postgres"
        assert settings["archive_mode"] == "on" and settings["wal_level"] in ("replica", "logical")
        assert 0 < int(settings["archive_timeout"]) <= 300
        assert '"s3://$$BACKUP_S3_BUCKET/wal/%f"' in settings["archive_command"]
        # The AWS CLI in the image is too old to read an endpoint from the
        # environment, so the command passes it when one is set.
        assert "$${BACKUP_S3_ENDPOINT_URL:+--endpoint-url $$BACKUP_S3_ENDPOINT_URL}" in settings["archive_command"]

    def test_it_keeps_the_settings_of_the_command_it_replaces(self, base, postgres):
        assert {arg for arg in base["postgres"]["command"] if "=" in arg} <= set(postgres["command"])

    def test_the_bucket_and_keys_are_required_and_documented(self, postgres):
        env = postgres["environment"]
        for name, source in (("BACKUP_S3_BUCKET", "BACKUP_S3_BUCKET"),
                             ("AWS_ACCESS_KEY_ID", "BACKUP_S3_ACCESS_KEY_ID"),
                             ("AWS_SECRET_ACCESS_KEY", "BACKUP_S3_SECRET_ACCESS_KEY")):
            assert env[name].startswith("${" + source + ":?"), name
        example = (_ROOT / ".env.example").read_text()
        for name in ("BACKUP_S3_BUCKET", "BACKUP_S3_ENDPOINT_URL", "BACKUP_S3_ACCESS_KEY_ID",
                     "BACKUP_S3_SECRET_ACCESS_KEY", "BACKUP_ALERT_EMAILS"):
            assert re.search(rf"^#?{name}=", example, re.MULTILINE), name

    def test_the_scripts_are_mounted_executable_and_valid(self, postgres):
        assert "./docker/postgres/backup:/backup:ro" in postgres["volumes"]
        bash = shutil.which("bash")
        for name in ("base-backup.sh", "prepare-recovery.sh", "restore-wal.sh"):
            script = self._script(name)
            assert os.access(script, os.X_OK), f"{name} isn't executable"
            assert "set -euo pipefail" in script.read_text(), name
            if bash:
                checked = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True, check=False)
                assert checked.returncode == 0, checked.stderr

    def test_the_layout_matches_the_daily_check(self):
        from app.tasks import backup

        made = self._script("base-backup.sh").read_text()
        assert "stamp=$(date -u +%Y%m%d_%H%M%S)" in made
        assert backup._BASE_BACKUP.match("20261204_164455")
        assert 'where="s3://${BACKUP_S3_BUCKET}/basebackup/${stamp}"' in made
        # COMPLETE only after the whole backup has arrived.
        assert made.index('"${where}/base.tar.gz"') < made.index('"${where}/COMPLETE"')
        read = self._script("prepare-recovery.sh").read_text()
        assert "basebackup/([0-9]{8}_[0-9]{6})/COMPLETE$" in read
        assert "basebackup/${base}/base.tar.gz" in read
        assert "/backup/restore-wal.sh %f %p" in read
        assert 'where="s3://${BACKUP_S3_BUCKET}/wal/$1"' in self._script("restore-wal.sh").read_text()

    @staticmethod
    def _run(tmp_path, script: pathlib.Path, *args: str, aws: str) -> subprocess.CompletedProcess:
        """Run a script with ``aws`` as the AWS CLI, and nothing to chown to."""
        stubs = tmp_path / "bin"
        stubs.mkdir(exist_ok=True)
        for name, body in (("aws", aws), ("chown", "exit 0")):
            (stubs / name).write_text(f"#!/bin/bash\n{body}\n")
            (stubs / name).chmod(0o755)
        env = {"PATH": f"{stubs}:{os.environ['PATH']}", "PGDATA": str(tmp_path / "data"),
               "BACKUP_S3_BUCKET": "backups", "BACKUP_S3_ENDPOINT_URL": "http://store.test"}
        return subprocess.run(["bash", str(script), *args], env=env, capture_output=True, text=True, check=False)

    @pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
    def test_a_recovery_forgets_the_one_before(self, tmp_path):
        """The settings of a recovery stay in the database, and so in its base backups."""
        conf = tmp_path / "postgresql.auto.conf"
        conf.write_text("work_mem = '64MB'\n"
                        "# Added by prepare-recovery.sh: replay the WAL archive, then open.\n"
                        "restore_command = 'an old one'\n"
                        "recovery_target_time = '2026-12-04 16:49:48+00'\n"
                        "recovery_target_action = 'promote'\n")
        with tarfile.open(tmp_path / "base.tar.gz", "w:gz") as tar:
            tar.add(conf, arcname=conf.name)

        done = self._run(tmp_path, self._script("prepare-recovery.sh"), "", "20261204_164455",
                         aws=f'cat "{tmp_path}/base.tar.gz"')

        assert done.returncode == 0, done.stderr
        written = (tmp_path / "data" / "postgresql.auto.conf").read_text()
        settings = [line for line in written.splitlines() if line and not line.startswith("#")]
        assert settings == ["work_mem = '64MB'",
                            "restore_command = '/backup/restore-wal.sh %f %p'",
                            "recovery_target_action = 'promote'"]
        assert (tmp_path / "data" / "recovery.signal").exists()

    @pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
    @pytest.mark.parametrize(("ls", "cp", "expected"), [
        ("echo '2026-12-04 16:49:48 16777216 0000000100000000000000A1'", "exit 0", 0),
        ("exit 1", "exit 0", 1),  # nothing by that name: the end of the archive
        ("echo '2026-12-04 16:49:48 41 0000000100000000000000A1.partial'", "exit 0", 1),
        ("exit 255", "exit 0", 200),  # not reached, or refused
        ("echo '2026-12-04 16:49:48 16777216 0000000100000000000000A1'", "exit 1", 200),
    ])
    def test_trouble_with_the_store_is_not_the_end_of_the_archive(self, tmp_path, ls, cp, expected):
        """Postgres opens the database on 1 to 125, and stops on anything above."""
        done = self._run(tmp_path, self._script("restore-wal.sh"), "0000000100000000000000A1", "pg_wal/RECOVERYXLOG",
                         aws=f'case " $* " in *" ls "*) {ls};; *) {cp};; esac')
        assert done.returncode == expected, done.stderr
