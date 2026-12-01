"""Rules for library patrons' registrations, in one place for the API and
for circulation later.

A registration runs from ``registered_on`` to ``expires_on``. With no end
date it does not end. It has expired once its end date is before today; on
its last day it is still current.

A patron category's ``registration_months`` is how long a registration in it
lasts: a new registration ends that many months after it starts, and renewing
adds that many months to its end date, or to today if that has passed.
"""

from __future__ import annotations

import calendar
from datetime import date

from app.models import LibraryPatron


def add_months(start: date, months: int) -> date:
    """The same day ``months`` later, or the month's last day if it is
    shorter: 31 January plus one month is 28 (or 29) February."""
    years, month_index = divmod(start.month - 1 + months, 12)
    year, month = start.year + years, month_index + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def is_expired(patron: LibraryPatron, today: date | None = None) -> bool:
    today = today or date.today()
    return patron.expires_on is not None and patron.expires_on < today


def status(patron: LibraryPatron, today: date | None = None) -> str:
    return "expired" if is_expired(patron, today) else "current"


def display_name(patron: LibraryPatron) -> str:
    """"Family, Given", as libraries file names."""
    return ", ".join(part for part in (patron.family_name, patron.given_names) if part)


def renewed_until(patron: LibraryPatron, months: int, today: date | None = None) -> date:
    """The end date after renewing for ``months``: counted from the current
    end date, or from today once that has passed."""
    today = today or date.today()
    start = patron.expires_on if patron.expires_on is not None and patron.expires_on >= today else today
    return add_months(start, months)
