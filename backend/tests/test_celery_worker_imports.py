"""What a worker can import once `celery` has loaded the app and is running tasks."""

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def test_a_task_can_import_the_packages_beside_app():
    """Filling a new organization with sample records does, in a worker.

    `-P` keeps the current folder off the path, as it is for an installed
    command; `find_app` puts it there only while it loads the app.
    """
    started_as_a_worker = (
        "from celery.app.utils import find_app; find_app('app.celery_app'); "
        "import seeds.seed_media_config, seeds.seed_demo_collection"
    )
    ran = subprocess.run(
        [sys.executable, "-P", "-c", started_as_a_worker],
        cwd=BACKEND, env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
        capture_output=True, text=True, timeout=120,
    )
    assert ran.returncode == 0, ran.stderr[-2000:]
