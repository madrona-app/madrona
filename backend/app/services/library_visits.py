"""The reading-room sign-in register: who is in the reading room, since when.

A patron signs in at the desk as they arrive, if their registration is
current and no block stops them, and signs out as they leave. Staff may give
the time they left when they sign someone out later (a reader who forgot),
and sign everyone out at closing.

These visits are what the SAA/ACRL-RBMS standard counts as Reading Room
Visits: User Days, each patron once on each day they came, and User Hours,
the time they spent, within each day (services/library_reading_room_stats.py).
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import LibraryPatron, LibraryVisit
from app.services import library_patrons


class VisitRefused(ValueError):
    """A sign-in or sign-out the rules above do not allow. ``status_code``
    is 409: the refusal is about the state things are in."""

    status_code = 409


def open_visit_of(db: Session, org_id: UUID, patron_id: UUID) -> LibraryVisit | None:
    """The patron's visit that has not been signed out, if any."""
    return db.query(LibraryVisit).filter(
        LibraryVisit.organization_id == org_id,
        LibraryVisit.patron_id == patron_id,
        LibraryVisit.signed_out_at.is_(None),
    ).first()


def check_can_sign_in(patron: LibraryPatron, today: date) -> None:
    problem = (
        library_patrons.registration_problem(patron, today, "signing in")
        or library_patrons.blocked_problem(patron, today, "be signed in")
    )
    if problem:
        raise VisitRefused(problem)


def sign_out(visit: LibraryVisit, user_id: UUID | None, at: datetime, now: datetime) -> None:
    """Sign the visit out at ``at``: now, or when the reader left, which
    can't be before they signed in or later than now."""
    if visit.signed_out_at is not None:
        raise VisitRefused("This visit was signed out already.")
    if at < visit.signed_in_at:
        raise VisitRefused("They can't have left before they signed in.")
    if at > now:
        raise VisitRefused("Choose a time that has passed.")
    visit.signed_out_at = at
    visit.signed_out_by_id = user_id
