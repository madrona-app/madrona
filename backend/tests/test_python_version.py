"""
CI and the shipped image must run the backend on the same Python.

They did not: Dependabot moved backend/Dockerfile from 3.12 to 3.14 and then
3.15 while the backend suite ran on 3.12 and the E2E suite on 3.11, so nothing
had run the app on the Python a release would carry. backend/.python-version is
now the single source: the workflows read it through python-version-file, and
this guards the place that cannot read it, the Dockerfile's FROM lines.

The frontend's twin is frontend/src/test/nodeVersion.test.ts.
"""

import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
WORKFLOWS = BACKEND.parent / ".github" / "workflows"


def _python_version() -> str:
    version = (BACKEND / ".python-version").read_text().strip()
    assert re.fullmatch(r"3\.\d+", version), (
        f'backend/.python-version should name a minor version like "3.12", got "{version}"'
    )
    return version


def test_the_image_runs_the_python_ci_tests_on():
    dockerfile = (BACKEND / "Dockerfile").read_text()
    images = re.findall(r"^FROM python:(\d+\.\d+)", dockerfile, re.MULTILINE)
    assert images, "backend/Dockerfile should start FROM python:<minor version>"
    assert set(images) == {_python_version()}


def test_no_workflow_pins_its_own_python():
    if not WORKFLOWS.is_dir():
        # The backend container does not carry the workflows.
        pytest.skip(".github/workflows is not present in this tree")
    setups = []
    pinned = []
    for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if "actions/setup-python" in line:
                setups.append(f"{path.name}:{number}")
            if re.match(r"\s*python-version\s*:", line):
                pinned.append(f"{path.name}:{number}: {line.strip()}")
    # Guards the assertion below against passing because nothing was read.
    assert setups
    assert not pinned, "use python-version-file: backend/.python-version instead:\n" + "\n".join(
        pinned
    )
