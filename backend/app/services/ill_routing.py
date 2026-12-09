"""Interlibrary loan: which libraries to ask for something, in what order.

A library isn't asked for what it wants itself; nor one outside the group for
what another outside it wants; nor if it has left the group,
doesn't lend (or not that format, or not that copy), or the library that
wants it has blocked it. The rest are asked in this order:

  1. those in the group; then those outside it;
  2. those that have a copy in, or may; then those whose copies are all out;
  3. those that are open; then those closed for a while;
  4. those with no more to see to than they like; then those with as much;
  5. those the library that wants it prefers, in its order;
  6. those that say a copy is in; then those that don't say;
  7. those that have been asked for least lately (unless the group's settings
     say not to count), so that no library lends for all the rest;
  8. and otherwise by lot.

At most ``max_lenders`` of them are asked.
"""

from __future__ import annotations

import random
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.connectors.core.library_system import AVAILABLE, NOT_LENT, OUT, UNKNOWN
from app.models import IllAttempt, IllLenderPreference, IllLibrary, IllRequest, IllSettings
from app.services import ill_libraries, library_time

# How long back asking counts against asking again.
LATELY = timedelta(days=30)
# A library closed for no longer than this is asked as if it were open.
CLOSED_DAYS = 2

# Why a library isn't asked.
OWN, GONE, BLOCKED, FORMAT, COPY, LIMIT = "own", "not_lending", "blocked", "format", "not_lent", "limit"


@dataclass
class Holding:
    """A library that has it, as the search found."""
    library_id: uuid.UUID
    status: str = UNKNOWN
    call_number: str | None = None
    location: str | None = None


@dataclass
class Choice:
    """A library to ask; or, with ``why``, not to."""
    library: IllLibrary
    holding: Holding
    preferred: bool = False
    closed_until: date | None = None
    why: str | None = None


class UnknownLibrary(ValueError):
    pass


def closed_for_a_while(library_id: uuid.UUID, today: date, closures: list) -> date | None:
    """The last day of a closure too long to wait out."""
    until = ill_libraries.closed_until(library_id, today, closures)
    return until if until is not None and (until - today).days >= CLOSED_DAYS else None


def choose(
    db: Session, org_id: uuid.UUID, borrower_id: uuid.UUID, format_: str, holdings: list[Holding],
    settings: IllSettings, *, keep_order: bool = False,
) -> tuple[list[Choice], list[Choice]]:
    """The libraries to ask for something, in order, of those that have it;
    and those not to. ``keep_order``: someone has put them in order."""
    today = library_time.today(db, org_id)
    unique = list({h.library_id: h for h in reversed(holdings)}.values())[::-1]
    ids = [h.library_id for h in unique]
    libraries = {
        lib.library_id: lib for lib in db.query(IllLibrary).filter(
            IllLibrary.organization_id == org_id, IllLibrary.library_id.in_(ids))
    } if ids else {}
    if set(ids) - set(libraries):
        raise UnknownLibrary("One of those libraries isn't in the directory")
    from_outside = db.query(IllLibrary.outside).filter(
        IllLibrary.organization_id == org_id, IllLibrary.library_id == borrower_id).scalar()
    preferred, blocked = preferences(db, org_id, borrower_id)
    closures = ill_libraries.closures_now(db, org_id, today, days=366)

    to_ask, not_to = [], []
    for holding in unique:
        library = libraries[holding.library_id]
        choice = Choice(library, holding, library.library_id in preferred,
                        ill_libraries.closed_until(library.library_id, today, closures))
        choice.why = _why_not(library, holding, borrower_id, format_, blocked)
        if choice.why is None and library.outside and from_outside:
            choice.why = GONE
        (not_to if choice.why else to_ask).append(choice)

    if not keep_order:
        lately = asked_lately(db, org_id, [c.library.library_id for c in to_ask]) if settings.spread_requests else {}
        busy = too_busy(db, org_id, [c.library for c in to_ask])
        lot = {c.library.library_id: random.random() for c in to_ask}  # noqa: S311 - nothing rests on it
        to_ask.sort(key=lambda c: (
            c.library.outside,
            c.holding.status == OUT,
            closed_for_a_while(c.library.library_id, today, closures) is not None,
            c.library.library_id in busy,
            preferred.get(c.library.library_id, len(preferred)),
            c.holding.status != AVAILABLE,
            lately.get(c.library.library_id, 0),
            lot[c.library.library_id],
        ))
    for choice in to_ask[settings.max_lenders:]:
        choice.why = LIMIT
        not_to.append(choice)
    return to_ask[:settings.max_lenders], not_to


def _why_not(
    library: IllLibrary, holding: Holding, borrower_id: uuid.UUID, format_: str, blocked: set[uuid.UUID],
) -> str | None:
    if library.library_id == borrower_id:
        return OWN
    if not may_be_asked(library):
        return GONE
    if library.library_id in blocked:
        return BLOCKED
    if format_ in (library.formats_not_lent or []):
        return FORMAT
    return COPY if holding.status == NOT_LENT else None


def may_be_asked(library: IllLibrary) -> bool:
    return library.is_active and library.lends


def preferences(
    db: Session, org_id: uuid.UUID, library_id: uuid.UUID,
) -> tuple[dict[uuid.UUID, int], set[uuid.UUID]]:
    """Those a library would rather ask, with where each comes; and those it
    doesn't ask."""
    rows = db.query(IllLenderPreference).filter(
        IllLenderPreference.organization_id == org_id, IllLenderPreference.library_id == library_id,
    ).order_by(IllLenderPreference.rank).all()
    first = [r.lender_id for r in rows if r.preference == "preferred"]
    return {lender: i for i, lender in enumerate(first)}, {r.lender_id for r in rows if r.preference == "blocked"}


def set_preferences(
    db: Session, org_id: uuid.UUID, library_id: uuid.UUID, preferred: list[uuid.UUID], blocked: Iterable[uuid.UUID],
) -> None:
    """Say which libraries one would rather ask, in order, and doesn't ask."""
    db.query(IllLenderPreference).filter(
        IllLenderPreference.organization_id == org_id, IllLenderPreference.library_id == library_id).delete()
    db.add_all([
        *(IllLenderPreference(organization_id=org_id, library_id=library_id, lender_id=x, preference="preferred", rank=i)
          for i, x in enumerate(preferred)),
        *(IllLenderPreference(organization_id=org_id, library_id=library_id, lender_id=x, preference="blocked")
          for x in blocked),
    ])


def too_busy(db: Session, org_id: uuid.UUID, libraries: list[IllLibrary]) -> set[uuid.UUID]:
    """Those with as many requests to answer, or things to send, as they see
    to at once."""
    most = {lib.library_id: lib.lend_at_once for lib in libraries if lib.lend_at_once is not None}
    if not most:
        return set()
    waiting = dict(
        db.query(IllRequest.lender_id, func.count())
        .filter(IllRequest.organization_id == org_id, IllRequest.lender_id.in_(most),
                IllRequest.status.in_(("asking", "sending")))
        .group_by(IllRequest.lender_id).all()
    )
    return {library_id for library_id, count in waiting.items() if count >= most[library_id]}


def asked_lately(db: Session, org_id: uuid.UUID, library_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many requests each has been asked to fill lately."""
    if not library_ids:
        return {}
    return dict(
        db.query(IllAttempt.library_id, func.count())
        .filter(IllAttempt.organization_id == org_id, IllAttempt.library_id.in_(library_ids),
                IllAttempt.asked_at > library_time.now() - LATELY)
        .group_by(IllAttempt.library_id).all()
    )
