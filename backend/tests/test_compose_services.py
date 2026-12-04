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
    override, the same one the base builds.
"""

from __future__ import annotations

import pathlib
import shlex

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
