"""
The operations guides (docs/operations/) and the files that point into them
are read when something has gone wrong, which is the worst time to find a
link that leads nowhere. The staff guides (docs/library/,
docs/interlibrary-loan/) point into them and one another.

Invariants under test:
  * every relative link in them reaches a file that exists;
  * every #anchor reaches a heading, as GitHub names headings;
  * the files and commands the guides name exist: the backup overlay, its
    scripts, the daily check.
"""

from __future__ import annotations

import pathlib
import re

import pytest

_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
_GUIDES = sorted((_ROOT / "docs" / "operations").glob("*.md"))
_STAFF_GUIDES = sorted(p for name in ("library", "interlibrary-loan") for p in (_ROOT / "docs" / name).glob("*.md"))
_POINTING_IN = [_ROOT / "README.md", _ROOT / "UPGRADING.md"]
_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def _slug(heading: str) -> str:
    """A heading's anchor, as GitHub makes it."""
    text = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return text.replace(" ", "-")


def _anchors(path: pathlib.Path) -> set[str]:
    seen: dict[str, int] = {}
    anchors = set()
    in_code = False
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if in_code:
            continue
        match = re.match(r"^#{1,6}\s+(.*)$", line)
        if match:
            base = _slug(match.group(1))
            count = seen.get(base, 0)
            anchors.add(base if count == 0 else f"{base}-{count}")
            seen[base] = count + 1
    return anchors


def _links(path: pathlib.Path) -> list[str]:
    text = re.sub(r"```.*?```", "", path.read_text(), flags=re.DOTALL)
    return [target for target in _LINK.findall(text) if not re.match(r"^[a-z]+:", target)]


def test_the_guides_exist():
    assert {p.name for p in _GUIDES} >= {"backup-and-restore.md", "environments.md", "runbooks.md"}


@pytest.mark.parametrize("path", _GUIDES + _STAFF_GUIDES + _POINTING_IN, ids=lambda p: str(p.relative_to(_ROOT)))
def test_every_link_and_anchor_resolves(path):
    broken = []
    for target in _links(path):
        file_part, _, anchor = target.partition("#")
        destination = (path.parent / file_part).resolve() if file_part else path
        if not destination.exists():
            broken.append(f"{target}: no such file")
            continue
        if anchor and destination.suffix == ".md" and anchor not in _anchors(destination):
            broken.append(f"{target}: no heading #{anchor} in {destination.name}")
    assert not broken, f"{path.name}: {broken}"


def test_what_the_guides_name_exists():
    for name in ("docker-compose.backup.yml", "docker/postgres/backup/base-backup.sh",
                 "docker/postgres/backup/prepare-recovery.sh",
                 "docker/postgres/backup/restore-wal.sh", "backend/app/tasks/backup.py"):
        assert (_ROOT / name).exists(), name
