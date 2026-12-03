"""Holds: patrons waiting to borrow a title, and copies put aside for them.

A patron places a hold on a title, to borrow the next copy that comes back,
or on one copy only (a volume of a set, a particular edition's copy). A hold
is placed when:

- the patron's registration is current, no block stops them, and they
  don't owe the library its limit or more (services/library_fines.py);
- they have no open hold the new one would repeat (the same title, or the
  same copy), nor the copy, or a copy of the title, out on loan already;
- they have fewer open holds than their category allows;
- at least one copy it could be filled by is lent to them by the
  circulation rules under a policy that allows holds.

A copy on the shelf can be held too: it is on the list of copies to pull
(``to_pull``), and is put aside when staff scan it.

Holds on a title queue in the order they were placed. A copy that comes back
(checked in, or pulled from the shelf) is put aside for the first hold it can
fill: a hold that is not suspended, has not lapsed, is on the title or that
copy, and whose patron the rules would lend it to. The copy is then awaiting
pickup on the hold shelf until ``pickup_by``, the last of the library's next
``hold_pickup_days`` open days (services/library_calendar.py), and is lent
to that patron only. Borrowing it fills the hold; so does borrowing another
copy the hold could be filled by, and then the copy that was put aside goes
to the next hold, or back to the shelf.

A copy no longer wanted on the hold shelf (its hold cancelled, or not
collected in time) goes to the next hold in the same way. Holds not
collected by their day, and waiting holds past the day the patron no longer
needs them, expire when staff clear the hold shelf (``clear_shelf``).

A loan is not renewed while another patron's hold waits that its copy could
fill.

Dates are the library's own (services/library_time.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import Session, selectinload

from app.models import (
    LIBRARY_HOLD_OPEN_STATUSES,
    BibHolding,
    BibItem,
    BibRecord,
    LibraryHold,
    LibraryLoan,
    LibraryPatron,
    LibrarySettings,
)
from app.services import library_circulation_rules as rules
from app.services import library_fines, library_patrons
from app.services.library_calendar import SEARCH_DAYS, Calendar

DEFAULT_PICKUP_DAYS = 7


class HoldRefused(ValueError):
    """A hold, or a step of one, that the rules above do not allow.
    ``status_code`` is 409 when the refusal is about the state things are
    in, 422 when about what was asked."""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def is_open(hold: LibraryHold) -> bool:
    return hold.status in LIBRARY_HOLD_OPEN_STATUSES


def is_suspended(hold: LibraryHold, today: date) -> bool:
    return hold.suspended_until is not None and hold.suspended_until > today


def has_lapsed(hold: LibraryHold, today: date) -> bool:
    return hold.expires_on is not None and hold.expires_on < today


def is_active(hold: LibraryHold, today: date) -> bool:
    """Waiting, and to be filled now: not suspended, not lapsed."""
    return hold.status == "waiting" and not is_suspended(hold, today) and not has_lapsed(hold, today)


def past_pickup(hold: LibraryHold, today: date) -> bool:
    return hold.status == "ready" and hold.pickup_by is not None and hold.pickup_by < today


def pickup_days(db: Session, org_id: UUID) -> int:
    days = db.query(LibrarySettings.hold_pickup_days).filter(LibrarySettings.organization_id == org_id).scalar()
    return days or DEFAULT_PICKUP_DAYS


def pickup_by(today: date, calendar: Calendar, days: int) -> date:
    """The last day to collect a copy put aside today: the ``days``-th day
    after today that the library is open."""
    day, counted = today, 0
    for _ in range(SEARCH_DAYS):
        day += timedelta(days=1)
        if calendar.is_open(day):
            counted += 1
            if counted == days:
                return day
    return today + timedelta(days=days)


def record_id_of(item: BibItem) -> UUID:
    return item.holding.bib_record_id


def fills(hold: LibraryHold, item: BibItem) -> bool:
    """``item`` is a copy ``hold`` could be filled by."""
    if hold.item_level:
        return hold.item_id == item.item_id
    return hold.bib_record_id == record_id_of(item)


def hold_problem(db: Session, org_id: UUID, item: BibItem, patron: LibraryPatron) -> str | None:
    """Why ``item`` can't be held for ``patron``, if it can't: the rules
    don't lend it to them, or lend it under a policy without holds."""
    resolution = rules.resolve(db, org_id, item, patron)
    if not resolution.loanable:
        return resolution.reason
    if not resolution.policy.holds_allowed:
        return f"Copies lent under “{resolution.policy.name}” can't be held."
    return None


def copies_of(db: Session, org_id: UUID, record_id: UUID) -> list[BibItem]:
    """The record's copies that are still the library's (not withdrawn)."""
    return (
        db.query(BibItem)
        .join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .options(selectinload(BibItem.holding), selectinload(BibItem.loan_type), selectinload(BibItem.temporary_loan_type))
        .filter(
            BibItem.organization_id == org_id,
            BibHolding.bib_record_id == record_id,
            BibItem.withdrawn.is_(False),
        )
        .order_by(BibItem.copy_number, BibItem.barcode, BibItem.item_id)
        .all()
    )


def _open_holds(db: Session, org_id: UUID, *conditions):
    return db.query(LibraryHold).filter(
        LibraryHold.organization_id == org_id,
        LibraryHold.status.in_(LIBRARY_HOLD_OPEN_STATUSES),
        *conditions,
    )


def open_holds_of(db: Session, org_id: UUID, patron_id: UUID) -> int:
    return _open_holds(db, org_id, LibraryHold.patron_id == patron_id).count()


def _repeated(db: Session, org_id: UUID, patron_id: UUID, record_id: UUID, item: BibItem | None) -> LibraryHold | None:
    """The patron's open hold the new one would repeat, if any: one on the
    title, or, for a hold on the title, any on it; for a hold on one copy,
    one on that copy."""
    mine = _open_holds(db, org_id, LibraryHold.patron_id == patron_id, LibraryHold.bib_record_id == record_id)
    if item is None:
        return mine.first()
    return mine.filter(or_(LibraryHold.item_level.is_(False), LibraryHold.item_id == item.item_id)).first()


def _borrowing(db: Session, org_id: UUID, patron_id: UUID, record_id: UUID, item: BibItem | None) -> bool:
    loans = db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == org_id,
        LibraryLoan.patron_id == patron_id,
        LibraryLoan.returned_at.is_(None),
    )
    if item is not None:
        return loans.filter(LibraryLoan.item_id == item.item_id).first() is not None
    return loans.filter(LibraryLoan.item_id.in_(
        db.query(BibItem.item_id).join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .filter(BibHolding.bib_record_id == record_id)
    )).first() is not None


def check_dates(suspended_until: date | None, expires_on: date | None, today: date | None) -> None:
    """Refuse an end already past (when ``today`` is given), or a suspension
    past the end."""
    if expires_on is not None and today is not None and expires_on < today:
        raise HoldRefused("The day it is no longer needed can't be in the past.", 422)
    if suspended_until is not None and expires_on is not None and suspended_until > expires_on:
        raise HoldRefused("A hold can't be suspended past the day it is no longer needed.", 422)


def place(
    db: Session,
    org_id: UUID,
    patron: LibraryPatron,
    record: BibRecord,
    item: BibItem | None = None,
    *,
    user_id: UUID | None,
    now: datetime,
    today: date,
    online: bool = False,
    suspended_until: date | None = None,
    expires_on: date | None = None,
    notes: str | None = None,
) -> LibraryHold:
    """A hold for ``patron`` on ``record``, or on ``item`` only when given,
    or raise ``HoldRefused`` saying why not. The caller adds and commits.
    ``online``: the patron is placing it in the public catalog, and is told
    why not in their own terms, never a policy's name."""
    problem = (
        library_patrons.registration_problem(patron, today, "placing holds")
        or library_patrons.blocked_problem(patron, today, "place holds")
        or library_fines.owing_problem(db, org_id, patron, "place holds", online=online)
    )
    if problem:
        raise HoldRefused(problem)
    if item is not None and record_id_of(item) != record.bib_record_id:
        raise HoldRefused("That copy isn't a copy of this title.", 422)
    if item is not None and item.withdrawn:
        raise HoldRefused("This copy has been withdrawn, so it can't be held.")
    check_dates(suspended_until, expires_on, today)
    name, has = ("You", "have") if online else (library_patrons.display_name(patron), "has")
    repeat = _repeated(db, org_id, patron.patron_id, record.bib_record_id, item)
    if repeat is not None:
        # Say what they hold, not what was asked for.
        held = (
            "this title" if not repeat.item_level
            else "this copy" if item is not None and repeat.item_id == item.item_id
            else "a copy of this title"
        )
        raise HoldRefused(f"{name} {has} a hold on {held} already.")
    if _borrowing(db, org_id, patron.patron_id, record.bib_record_id, item):
        raise HoldRefused(
            f"{name} {has} {'this copy' if item is not None else 'a copy of this title'} on loan already."
        )
    limit = patron.category.max_holds if patron.category is not None else None
    if limit is not None and open_holds_of(db, org_id, patron.patron_id) >= limit:
        holds = f"{limit} hold{'s' if limit != 1 else ''}"
        raise HoldRefused(
            f"You have {holds} already, as many as the library allows you. Cancel one to place another."
            if online else f"{name} has {holds} already, the most their category allows."
        )
    candidates = [item] if item is not None else copies_of(db, org_id, record.bib_record_id)
    if online:
        # Only what the public catalog shows the patron.
        candidates = [copy for copy in candidates if not copy.holding.suppressed]
    if not candidates:
        raise HoldRefused("This title has no copies to hold.")
    problems = [hold_problem(db, org_id, copy, patron) for copy in candidates]
    if all(problems):
        first = problems[0]
        if online:
            raise HoldRefused(
                ("This copy can't" if item is not None else "No copy of this title can")
                + " be held for you. Ask the library if you need it."
            )
        raise HoldRefused(first if item is not None else f"No copy of this title can be held for {name}: {first}")
    return LibraryHold(
        organization_id=org_id,
        patron_id=patron.patron_id,
        bib_record_id=record.bib_record_id,
        item_id=item.item_id if item is not None else None,
        item_level=item is not None,
        status="waiting",
        suspended_until=suspended_until,
        expires_on=expires_on,
        notes=notes,
        placed_online=online,
        placed_at=now,
        placed_by_id=user_id,
        updated_at=now,
        updated_by_id=user_id,
    )


# ---------------------------------------------------------------------------
# The queue
# ---------------------------------------------------------------------------

def queue_positions(db: Session, org_id: UUID, record_ids) -> dict[UUID, int]:
    """Each waiting hold's place in its title's queue, first 1."""
    record_ids = {r for r in record_ids if r is not None}
    if not record_ids:
        return {}
    position = func.row_number().over(
        partition_by=LibraryHold.bib_record_id, order_by=(LibraryHold.placed_at, LibraryHold.hold_id),
    )
    rows = db.query(LibraryHold.hold_id, position).filter(
        LibraryHold.organization_id == org_id,
        LibraryHold.status == "waiting",
        LibraryHold.bib_record_id.in_(record_ids),
    ).all()
    return {hold_id: n for hold_id, n in rows}


def _waiting_on(db: Session, org_id: UUID, record_id: UUID, *, lock: bool):
    query = (
        db.query(LibraryHold)
        .filter(
            LibraryHold.organization_id == org_id,
            LibraryHold.bib_record_id == record_id,
            LibraryHold.status == "waiting",
        )
        .order_by(LibraryHold.placed_at, LibraryHold.hold_id)
    )
    if lock:
        query = query.with_for_update(of=LibraryHold)
    return query.options(selectinload(LibraryHold.patron).selectinload(LibraryPatron.blocks)).all()


def next_hold(db: Session, org_id: UUID, item: BibItem, today: date) -> LibraryHold | None:
    """The first hold ``item`` can fill now, locked."""
    for hold in _waiting_on(db, org_id, record_id_of(item), lock=True):
        if not is_active(hold, today) or hold.patron is None or not fills(hold, item):
            continue
        if hold_problem(db, org_id, item, hold.patron) is None:
            return hold
    return None


def wanted_by_others(db: Session, org_id: UUID, item: BibItem, patron_id: UUID | None, today: date) -> bool:
    """Another patron's hold is waiting that ``item`` could fill: its loan
    is not renewed."""
    for hold in _waiting_on(db, org_id, record_id_of(item), lock=False):
        if hold.patron_id == patron_id or not is_active(hold, today) or hold.patron is None:
            continue
        if fills(hold, item) and hold_problem(db, org_id, item, hold.patron) is None:
            return True
    return False


# ---------------------------------------------------------------------------
# The hold shelf
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Shelving:
    """Where a copy goes once it isn't wanted where it was: put aside for
    ``hold`` (None: back on the shelf)."""

    item: BibItem
    hold: LibraryHold | None


def put_aside(
    db: Session,
    org_id: UUID,
    item: BibItem,
    *,
    user_id: UUID | None,
    now: datetime,
    today: date,
    calendar: Calendar,
    days: int,
) -> LibraryHold | None:
    """A copy on the shelf, or just back: put it aside for the next hold it
    can fill, and say which; None when no hold wants it. Only a copy that is
    available can be."""
    if item.status != "available" or item.withdrawn:
        return None
    hold = next_hold(db, org_id, item, today)
    if hold is None:
        return None
    hold.status = "ready"
    hold.item_id = item.item_id
    hold.item = item
    hold.ready_at = now
    hold.ready_by_id = user_id
    hold.pickup_by = pickup_by(today, calendar, days)
    hold.updated_at = now
    hold.updated_by_id = user_id
    item.status = "awaiting_pickup"
    # Put on the hold shelf by hand.
    item.last_seen_at = now
    return hold


def _let_go(db: Session, org_id: UUID, item: BibItem | None, **kw) -> Shelving | None:
    """A copy put aside, no longer for its hold: to the next hold, or the shelf."""
    if item is None:
        return None
    item.status = "available"
    # The hold it was put aside for is not ready any more; say so before
    # another is (one ready hold to a copy).
    db.flush()
    return Shelving(item=item, hold=put_aside(db, org_id, item, **kw))


def ready_hold_on(db: Session, org_id: UUID, item_id: UUID, *, lock: bool = False) -> LibraryHold | None:
    query = db.query(LibraryHold).filter(
        LibraryHold.organization_id == org_id, LibraryHold.item_id == item_id, LibraryHold.status == "ready",
    )
    if lock:
        query = query.with_for_update(of=LibraryHold)
    return query.options(selectinload(LibraryHold.patron)).first()


def _close(hold: LibraryHold, status: str, *, user_id: UUID | None, now: datetime) -> None:
    hold.status = status
    hold.closed_at = now
    hold.closed_by_id = user_id
    hold.updated_at = now
    hold.updated_by_id = user_id


def cancel(
    db: Session,
    org_id: UUID,
    hold: LibraryHold,
    *,
    reason: str | None,
    user_id: UUID | None,
    now: datetime,
    today: date,
    calendar: Calendar,
    days: int,
) -> Shelving | None:
    """Cancel an open hold. A copy put aside for it goes to the next hold,
    or back to the shelf: the result says which (None: none was)."""
    if not is_open(hold):
        raise HoldRefused("This hold is closed already.")
    was_ready = hold.status == "ready"
    _close(hold, "cancelled", user_id=user_id, now=now)
    hold.cancel_reason = reason
    if not was_ready:
        return None
    return _let_go(db, org_id, hold.item, user_id=user_id, now=now, today=today, calendar=calendar, days=days)


def fill(
    db: Session,
    org_id: UUID,
    patron: LibraryPatron,
    item: BibItem,
    loan: LibraryLoan,
    *,
    user_id: UUID | None,
    now: datetime,
    today: date,
    calendar: Calendar,
    days: int,
) -> tuple[LibraryHold | None, Shelving | None]:
    """``patron`` has borrowed ``item``: their hold it fills is fulfilled
    by ``loan`` (flushed). If a different copy was put aside for that hold,
    it goes to the next hold or the shelf. Returns the hold filled, and
    where that other copy goes."""
    record_id = record_id_of(item)
    mine = (
        _open_holds(db, org_id, LibraryHold.patron_id == patron.patron_id, LibraryHold.bib_record_id == record_id)
        .with_for_update(of=LibraryHold)
        .options(selectinload(LibraryHold.item).selectinload(BibItem.holding))
        .order_by(LibraryHold.item_level.desc(), LibraryHold.placed_at)
        .all()
    )
    # The copy's own hold first: the one it was put aside for, or one on
    # this copy; then one on the title.
    hold = next((h for h in mine if h.item_id == item.item_id), None) or next(
        (h for h in mine if not h.item_level), None,
    )
    if hold is None:
        return None, None
    other = hold.item if hold.status == "ready" and hold.item_id != item.item_id else None
    _close(hold, "fulfilled", user_id=user_id, now=now)
    hold.loan_id = loan.loan_id
    hold.item_id = item.item_id
    hold.item = item
    moved = _let_go(db, org_id, other, user_id=user_id, now=now, today=today, calendar=calendar, days=days)
    return hold, moved


def clear_shelf(
    db: Session,
    org_id: UUID,
    *,
    user_id: UUID | None,
    now: datetime,
    today: date,
    calendar: Calendar,
    days: int,
) -> tuple[list[Shelving], int]:
    """Expire holds not collected by their day, and waiting holds past the
    day the patron no longer needs them. Each copy that was put aside goes
    to the next hold, or back to the shelf. Returns those copies, and how
    many waiting holds lapsed."""
    uncollected = (
        _open_holds(db, org_id, LibraryHold.status == "ready", LibraryHold.pickup_by < today)
        .with_for_update(of=LibraryHold)
        .options(selectinload(LibraryHold.item).selectinload(BibItem.holding))
        .order_by(LibraryHold.pickup_by, LibraryHold.ready_at)
        .all()
    )
    for hold in uncollected:
        _close(hold, "expired", user_id=user_id, now=now)
    lapsed = (
        _open_holds(db, org_id, LibraryHold.status == "waiting", LibraryHold.expires_on < today)
        .with_for_update(of=LibraryHold)
        .all()
    )
    for hold in lapsed:
        _close(hold, "expired", user_id=user_id, now=now)
    moved = []
    for hold in uncollected:
        shelving = _let_go(db, org_id, hold.item, user_id=user_id, now=now, today=today, calendar=calendar, days=days)
        if shelving is not None:
            moved.append(shelving)
    return moved, len(lapsed)


# ---------------------------------------------------------------------------
# Copies to pull from the shelf
# ---------------------------------------------------------------------------

def to_pull(db: Session, org_id: UUID, today: date) -> list[tuple[BibItem, LibraryHold]]:
    """Copies on the shelf that holds are waiting for, each with the hold it
    would be put aside for: in queue order, one copy to a hold and one hold
    to a copy, the hold's patron one the rules would lend it to."""
    waiting = (
        db.query(LibraryHold)
        .filter(LibraryHold.organization_id == org_id, LibraryHold.status == "waiting")
        .filter(or_(LibraryHold.suspended_until.is_(None), LibraryHold.suspended_until <= today))
        .filter(or_(LibraryHold.expires_on.is_(None), LibraryHold.expires_on >= today))
        .filter(exists().where(and_(
            BibItem.holding_id == BibHolding.holding_id,
            BibHolding.bib_record_id == LibraryHold.bib_record_id,
            BibItem.status == "available",
            BibItem.withdrawn.is_(False),
        )))
        .options(selectinload(LibraryHold.patron), selectinload(LibraryHold.record))
        .order_by(LibraryHold.bib_record_id, LibraryHold.placed_at, LibraryHold.hold_id)
        .all()
    )
    if not waiting:
        return []
    record_ids = {h.bib_record_id for h in waiting}
    on_shelf: dict[UUID, list[BibItem]] = {}
    for item in (
        db.query(BibItem)
        .join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .options(
            selectinload(BibItem.holding).selectinload(BibHolding.record),
            selectinload(BibItem.loan_type), selectinload(BibItem.temporary_loan_type),
        )
        .filter(
            BibItem.organization_id == org_id,
            BibHolding.bib_record_id.in_(record_ids),
            BibItem.status == "available",
            BibItem.withdrawn.is_(False),
        )
        .order_by(BibItem.copy_number, BibItem.barcode, BibItem.item_id)
    ):
        on_shelf.setdefault(item.holding.bib_record_id, []).append(item)
    pulls = []
    for record_id in record_ids:
        free = list(on_shelf.get(record_id, []))
        for hold in (h for h in waiting if h.bib_record_id == record_id):
            if not free or hold.patron is None:
                continue
            copy = next(
                (c for c in free if fills(hold, c) and hold_problem(db, org_id, c, hold.patron) is None), None,
            )
            if copy is not None:
                free.remove(copy)
                pulls.append((copy, hold))
    return pulls


# ---------------------------------------------------------------------------
# What an open hold holds
# ---------------------------------------------------------------------------

def item_is_wanted(db: Session, org_id: UUID, item_id: UUID) -> bool:
    """A copy put aside for a hold, or one a hold is on."""
    return _open_holds(db, org_id, LibraryHold.item_id == item_id).first() is not None


def holding_is_wanted(db: Session, org_id: UUID, holding_id: UUID) -> bool:
    return _open_holds(db, org_id, LibraryHold.item_id.in_(
        db.query(BibItem.item_id).filter(BibItem.holding_id == holding_id)
    )).first() is not None


def record_is_wanted(db: Session, org_id: UUID, record_id: UUID) -> bool:
    return _open_holds(db, org_id, LibraryHold.bib_record_id == record_id).first() is not None
