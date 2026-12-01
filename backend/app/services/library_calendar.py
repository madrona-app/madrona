"""The library's calendar: the days it is closed, and what that does to due
dates.

A library is closed on the weekdays it always closes
(``LibrarySettings.closed_weekdays``, ISO numbers, Monday 1 to Sunday 7) and
during its closures (``LibraryClosure``), each once or every year on the same
dates.

A loan that would fall due on a closed day is due as its loan policy says
(``closed_day_due``), the choices FOLIO and Koha give:

- ``next_open_day``, the usual: at the end of the next day the library is
  open;
- ``previous_open_day``: at the end of the last open day before, so long as
  that is after the loan was made; otherwise the next open day;
- ``keep``: as it falls.

Days are the library's own (services/library_time.py) and end at 23:59
there, as due dates do (services/library_circulation_rules.due_at). The
search for an open day gives up after two years: a library closed for longer
than that keeps due dates as they fall.

A change to the calendar never makes a loan already out due sooner. Staff
can move open loans due on days now closed to the next open day
(``move_due_dates``).

There are no opening hours yet: a day is open or closed, and loans in hours
move by whole days like the rest.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models import LibraryClosure, LibraryLoan, LibrarySettings

WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SEARCH_DAYS = 2 * 366
END_OF_DAY = time(23, 59)


def _in_year(day: date, year: int) -> date:
    try:
        return day.replace(year=year)
    except ValueError:  # 29 February, in a year without one
        return day.replace(year=year, day=28)


@dataclass(frozen=True)
class Closure:
    name: str
    starts_on: date
    ends_on: date
    every_year: bool = False

    def _occurrences_near(self, day: date):
        """This closure's dates in the years that could cover ``day``."""
        if not self.every_year:
            yield self.starts_on, self.ends_on
            return
        span = self.ends_on - self.starts_on
        for year in (day.year - 1, day.year, day.year + 1):
            start = _in_year(self.starts_on, year)
            if start >= self.starts_on:
                yield start, start + span

    def covers(self, day: date) -> bool:
        return any(start <= day <= end for start, end in self._occurrences_near(day))

    def next_occurrence(self, today: date) -> tuple[date, date] | None:
        """The dates it next covers, today's if it covers today; None once a
        one-off closure is over."""
        for start, end in self._occurrences_near(today):
            if end >= today:
                return start, end
        return None


@dataclass(frozen=True)
class Calendar:
    closed_weekdays: frozenset[int] = frozenset()
    closures: tuple[Closure, ...] = ()

    @property
    def empty(self) -> bool:
        return not self.closed_weekdays and not self.closures

    def closure_on(self, day: date) -> Closure | None:
        return next((c for c in self.closures if c.covers(day)), None)

    def closed_weekly(self, day: date) -> bool:
        return day.isoweekday() in self.closed_weekdays

    def is_open(self, day: date) -> bool:
        return not self.closed_weekly(day) and self.closure_on(day) is None

    def closed_because(self, day: date) -> str | None:
        """Why the library is closed on ``day``, or None when it is open."""
        closure = self.closure_on(day)
        if closure is not None:
            return closure.name
        if self.closed_weekly(day):
            return f"Closed on {WEEKDAY_NAMES[day.isoweekday() - 1]}s"
        return None

    def open_day_after(self, day: date) -> date | None:
        for n in range(1, SEARCH_DAYS + 1):
            candidate = day + timedelta(days=n)
            if self.is_open(candidate):
                return candidate
        return None

    def open_day_before(self, day: date) -> date | None:
        for n in range(1, SEARCH_DAYS + 1):
            candidate = day - timedelta(days=n)
            if self.is_open(candidate):
                return candidate
        return None


def load(db: Session, org_id: UUID) -> Calendar:
    """The library's calendar as it stands. Scoped to the organization here,
    so the public catalog's admin session reads only its own."""
    weekdays = db.query(LibrarySettings.closed_weekdays).filter(LibrarySettings.organization_id == org_id).scalar()
    closures = (
        db.query(LibraryClosure.name, LibraryClosure.starts_on, LibraryClosure.ends_on, LibraryClosure.every_year)
        .filter(LibraryClosure.organization_id == org_id)
        .order_by(LibraryClosure.starts_on, LibraryClosure.closure_id).all()
    )
    return Calendar(
        closed_weekdays=frozenset(weekdays or ()),
        closures=tuple(Closure(name, starts, ends, every_year) for name, starts, ends, every_year in closures),
    )


def end_of(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, END_OF_DAY, tzinfo=zone)


def off_closed_days(due: datetime, start: datetime, zone: ZoneInfo, calendar: Calendar, rule: str) -> datetime:
    """A due date moved off a closed day by ``rule`` (a policy's
    ``closed_day_due``); ``start`` is when the loan, or renewal, was made."""
    if rule == "keep" or calendar.empty:
        return due
    day = due.astimezone(zone).date()
    if calendar.is_open(day):
        return due
    if rule == "previous_open_day":
        before = calendar.open_day_before(day)
        if before is not None and end_of(before, zone) > start:
            return end_of(before, zone)
    after = calendar.open_day_after(day)
    return end_of(after, zone) if after is not None else due


def format_day(day: date) -> str:
    return f"{WEEKDAY_NAMES[day.weekday()]} {day.day} {day.strftime('%B')} {day.year}"


def closed_message(calendar: Calendar, day: date) -> str | None:
    """What a patron is told when they ask for a closed day."""
    closure = calendar.closure_on(day)
    if closure is not None:
        return f"The library is closed on {format_day(day)} ({closure.name}). Choose another day."
    if calendar.closed_weekly(day):
        return f"The library is closed on {WEEKDAY_NAMES[day.weekday()]}s. Choose another day."
    return None


# ---------------------------------------------------------------------------
# Loans already out
# ---------------------------------------------------------------------------

def _due_on_closed_days(db: Session, org_id: UUID, calendar: Calendar, zone: ZoneInfo, now: datetime, *, lock=False):
    if calendar.empty:
        return []
    loans = db.query(LibraryLoan).filter(
        LibraryLoan.organization_id == org_id,
        LibraryLoan.returned_at.is_(None),
        LibraryLoan.due_at >= now,
    ).order_by(LibraryLoan.due_at, LibraryLoan.loan_id)
    if lock:
        # A desk renewing one of them waits, then renews from the moved date.
        loans = loans.with_for_update()
    return [loan for loan in loans if not calendar.is_open(loan.due_at.astimezone(zone).date())]


def count_due_on_closed_days(db: Session, org_id: UUID, calendar: Calendar, zone: ZoneInfo, now: datetime) -> int:
    """Open loans, not yet overdue, due on a day the library is closed."""
    return len(_due_on_closed_days(db, org_id, calendar, zone, now))


def move_due_dates(db: Session, org_id: UUID, calendar: Calendar, zone: ZoneInfo, now: datetime) -> int:
    """Move open loans due on a closed day to the end of the next open day,
    whatever their policy says: a loan already out is never made due sooner.
    Overdue loans stay as they are. Returns how many moved; the caller
    commits."""
    moved = 0
    for loan in _due_on_closed_days(db, org_id, calendar, zone, now, lock=True):
        after = calendar.open_day_after(loan.due_at.astimezone(zone).date())
        if after is not None:
            loan.due_at = end_of(after, zone)
            moved += 1
    return moved
