"""Shelving locations: the readable path of a nested location.

A location is shown with its ancestors ("Main Library, Reading Room,
Range 3"), read from the organization's locations in one query. Libraries
have tens or hundreds of shelving locations, not millions, so loading them
whole is cheaper than walking parents one query at a time.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import ShelvingLocation

PATH_SEPARATOR = ", "


@dataclass(frozen=True)
class LocationPath:
    path: str
    depth: int
    code: str | None
    # The outermost location it is in (or it, if it is in none): a branch, where
    # there are branches. Its code, or else its name.
    branch: str


def location_paths(db: Session, org_id: UUID) -> dict[UUID, LocationPath]:
    """Every shelving location of the organization, keyed by id."""
    rows = db.query(
        ShelvingLocation.location_id, ShelvingLocation.parent_id, ShelvingLocation.name, ShelvingLocation.code,
    ).filter(ShelvingLocation.organization_id == org_id).all()
    by_id = {r.location_id: r for r in rows}
    out: dict[UUID, LocationPath] = {}
    for loc_id, row in by_id.items():
        names = []
        seen = set()
        current = outermost = row
        # A cycle cannot be created through the API (parent changes are
        # checked), but a path must never loop forever on bad data.
        while current is not None and current.location_id not in seen:
            seen.add(current.location_id)
            names.append(current.name)
            outermost = current
            current = by_id.get(current.parent_id) if current.parent_id else None
        names.reverse()
        out[loc_id] = LocationPath(path=PATH_SEPARATOR.join(names), depth=len(names) - 1, code=row.code,
                                   branch=outermost.code or outermost.name)
    return out


def would_create_cycle(db: Session, org_id: UUID, location_id: UUID, new_parent_id: UUID) -> bool:
    """True when making ``new_parent_id`` the parent of ``location_id`` loops."""
    parents = dict(
        db.query(ShelvingLocation.location_id, ShelvingLocation.parent_id)
        .filter(ShelvingLocation.organization_id == org_id)
        .all()
    )
    current = new_parent_id
    seen = set()
    while current is not None and current not in seen:
        if current == location_id:
            return True
        seen.add(current)
        current = parents.get(current)
    return False


def location_and_ancestors(db: Session, org_id: UUID, location_id: UUID | None) -> list[UUID]:
    """The location, then its parent, and so on up: the locations a rule
    can name to cover a copy shelved here. Empty for no location."""
    if location_id is None:
        return []
    parents = dict(
        db.query(ShelvingLocation.location_id, ShelvingLocation.parent_id)
        .filter(ShelvingLocation.organization_id == org_id)
        .all()
    )
    chain: list[UUID] = []
    current = location_id
    while current is not None and current in parents and current not in chain:
        chain.append(current)
        current = parents[current]
    return chain
