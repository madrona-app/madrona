"""Rules for library patrons' registrations, in one place for the API and
for circulation later.

A registration runs from ``registered_on`` to ``expires_on``. With no end
date it does not end. It has expired once its end date is before today; on
its last day it is still current.

A patron category's ``registration_months`` is how long a registration in it
lasts: a new registration ends that many months after it starts, and renewing
adds that many months to its end date, or to today if that has passed.

Every rule here takes ``today``: the library's date (services/library_time.py),
never the server's.

A block is in force from its first day to its last (empty: until lifted),
unless it has been lifted. While one is, the patron cannot borrow, renew,
place holds or reading-room requests, be signed in to the reading room or be
handed anything; whatever they already have can still be returned.
"""

from __future__ import annotations

import calendar
from datetime import date

from sqlalchemy import and_, or_

from app.models import LibraryPatron, LibraryPatronBlock
from app.services.library_time import day_text

# A block's state on a given day, as the API reports it.
BLOCK_STATES = ("in_force", "upcoming", "ended", "lifted")


def add_months(start: date, months: int) -> date:
    """The same day ``months`` later, or the month's last day if it is
    shorter: 31 January plus one month is 28 (or 29) February."""
    years, month_index = divmod(start.month - 1 + months, 12)
    year, month = start.year + years, month_index + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def is_expired(patron: LibraryPatron, today: date) -> bool:
    return patron.expires_on is not None and patron.expires_on < today


def registration_problem(patron: LibraryPatron, today: date, doing: str) -> str | None:
    """Why ``patron`` cannot be ``doing`` ("placing a request") today, if
    their registration has ended."""
    if is_expired(patron, today):
        return f"{display_name(patron)}’s registration ended on {day_text(patron.expires_on)}; renew it before {doing}."
    return None


def status(patron: LibraryPatron, today: date) -> str:
    return "expired" if is_expired(patron, today) else "current"


def display_name(patron: LibraryPatron) -> str:
    """"Family, Given", as libraries file names."""
    return ", ".join(part for part in (patron.family_name, patron.given_names) if part)


def own_name(patron: LibraryPatron) -> str:
    """"Given Family": the patron's name as they are shown it themselves."""
    return " ".join(part for part in (patron.given_names, patron.family_name) if part)


def renewed_until(patron: LibraryPatron, months: int, today: date) -> date:
    """The end date after renewing for ``months``: counted from the current
    end date, or from today once that has passed."""
    start = patron.expires_on if patron.expires_on is not None and patron.expires_on >= today else today
    return add_months(start, months)


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------

def block_state(block: LibraryPatronBlock, today: date) -> str:
    if block.lifted_at is not None:
        return "lifted"
    if block.starts_on > today:
        return "upcoming"
    if block.ends_on is not None and block.ends_on < today:
        return "ended"
    return "in_force"


def block_in_force(patron: LibraryPatron, today: date) -> LibraryPatronBlock | None:
    """The block that stops the patron today, if any: of several, the one
    that lasts longest (one with no end date first)."""
    in_force = [b for b in patron.blocks if block_state(b, today) == "in_force"]
    if not in_force:
        return None
    return max(in_force, key=lambda b: (b.ends_on is None, b.ends_on or date.min))


def in_force_clause(today: date):
    """SQL for "this block is in force on ``today``"."""
    return and_(
        LibraryPatronBlock.lifted_at.is_(None),
        LibraryPatronBlock.starts_on <= today,
        or_(LibraryPatronBlock.ends_on.is_(None), LibraryPatronBlock.ends_on >= today),
    )


def problem_told_to_patron(patron: LibraryPatron, today: date, verb: str = "request copies") -> str | None:
    """Why ``patron`` can't ``verb`` ("renew loans", "borrow") today, said to
    them: in the public catalog, at a self-check machine. Their registration
    has ended, or a block stops them (with what the library tells them,
    never the staff reason)."""
    if is_expired(patron, today):
        return (
            f"Your registration ended on {day_text(patron.expires_on)}. "
            f"Ask the library to renew it, then you can {verb} again."
        )
    block = block_in_force(patron, today)
    if block is not None:
        until = f" until {day_text(block.ends_on)}" if block.ends_on else ""
        text = f"You can't {verb}{until}."
        return f"{text} {block.message}" if block.message else f"{text} Please contact the library."
    return None


def blocked_problem(patron: LibraryPatron, today: date, doing: str) -> str | None:
    """Why ``patron`` cannot ``doing`` ("place requests") today, if a block
    stops them. Says what the patron is to be told, never the staff reason, so the
    desk can read it out."""
    block = block_in_force(patron, today)
    if block is None:
        return None
    until = f"until {day_text(block.ends_on)}" if block.ends_on else "until the block is lifted"
    text = f"{display_name(patron)} is blocked {until}, so they can’t {doing}."
    if block.message:
        text += f" The library’s message to them: “{block.message}”"
    return text
