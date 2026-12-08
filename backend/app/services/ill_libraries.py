"""Interlibrary loan: the directory of libraries, and who may do what for
which of them.

Someone who runs interlibrary loan (``ill.manage``) acts for every library.
Anyone else acts for the libraries they are on the staff of
(models/ill.py IllLibraryStaff), and changes the directory's entry for those
they manage.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models import IllClosure, IllLibrary, IllLibraryStaff
from app.models.ill import ILL_WEEKDAYS
from app.permissions import Permission


@dataclass
class Access:
    """What someone may do: ``everything``, or the libraries they work for,
    and those of them they manage."""
    everything: bool = False
    works_for: set[uuid.UUID] = field(default_factory=set)
    manages: set[uuid.UUID] = field(default_factory=set)

    def may_act_for(self, library_id: uuid.UUID | None) -> bool:
        return self.everything or library_id in self.works_for

    def may_change(self, library_id: uuid.UUID | None) -> bool:
        return self.everything or library_id in self.manages


def access(db: Session, org_id: uuid.UUID, user_id: uuid.UUID) -> Access:
    from app.services.rbac_service import get_user_permissions, is_platform_admin, with_app_roles

    everything = is_platform_admin(user_id, session=db) or Permission.ILL_MANAGE.value in with_app_roles(
        get_user_permissions(user_id, org_id, session=db), user_id, org_id, session=db)
    rows = db.query(IllLibraryStaff.library_id, IllLibraryStaff.is_manager).filter(
        IllLibraryStaff.organization_id == org_id, IllLibraryStaff.user_id == user_id).all()
    return Access(everything, {r.library_id for r in rows}, {r.library_id for r in rows if r.is_manager})


def closures_now(db: Session, org_id: uuid.UUID, today: date, days: int = 0) -> list[IllClosure]:
    """The closures, any library's or all of theirs, that aren't over by
    ``today`` and begin within ``days`` of it."""
    return db.query(IllClosure).filter(
        IllClosure.organization_id == org_id, IllClosure.ends_on >= today,
        IllClosure.starts_on <= today + timedelta(days=days),
    ).order_by(IllClosure.starts_on).all()


def closed_until(library_id: uuid.UUID, today: date, closures: list[IllClosure]) -> date | None:
    """The last day a library is closed, if it is closed ``today``: to the end
    of closures that follow on from one another."""
    mine = sorted((c for c in closures if c.library_id in (None, library_id)), key=lambda c: c.starts_on)
    last = None
    for c in mine:
        if c.starts_on <= (today if last is None else last + timedelta(days=1)) and c.ends_on >= today:
            last = c.ends_on if last is None else max(last, c.ends_on)
    return last


def open_on(library: IllLibrary, day: date, closures: list[IllClosure]) -> bool:
    """Whether a library is open on ``day``: by its hours (if they aren't
    said, on weekdays) and its closures."""
    weekday = ILL_WEEKDAYS[day.weekday()]
    if library.hours:
        if str(library.hours.get(weekday) or "").strip().lower() in ("", "closed"):
            return False
    elif day.weekday() >= 5:
        return False
    return not any(c.starts_on <= day <= c.ends_on for c in closures if c.library_id in (None, library.library_id))


def library(db: Session, org_id: uuid.UUID, library_id: uuid.UUID) -> IllLibrary | None:
    return db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.library_id == library_id).first()


def closures_of(db: Session, org_id: uuid.UUID, library_id: uuid.UUID, since: date) -> list[IllClosure]:
    """A library's own closures and everyone's, not over by ``since``."""
    return db.query(IllClosure).filter(
        IllClosure.organization_id == org_id, IllClosure.ends_on >= since,
        or_(IllClosure.library_id == library_id, IllClosure.library_id.is_(None)),
    ).order_by(IllClosure.starts_on).all()
