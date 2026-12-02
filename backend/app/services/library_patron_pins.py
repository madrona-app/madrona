"""Patron PINs: what a patron types with their card number to sign in to
the public catalog, and at a self-check machine.

Only a bcrypt hash is kept (services/auth_utils.hash_password). Staff set,
remove and unlock a patron's PIN on their record
(routers/library_patrons.py); a patron signed in to the catalog may choose
their own when the library lets them sign in with one
(``LibrarySettings.catalog_pins_enabled``, routers/discover_library_patron.py).
Setting or removing a PIN ends the patron's sessions in the catalog.

What a PIN may be
-----------------
From ``PIN_MIN_LENGTH`` to ``PIN_MAX_LENGTH`` letters, digits and
punctuation, with no spaces: what a self-check keypad or a sign-in form can
type in any character set, and never the ``|`` that separates the fields of
a self-check message.

Guessing
--------
A PIN is short, so wrong ones are counted on the patron, wherever they were
typed. ``MAX_FAILURES`` in a row lock it for ``LOCK_MINUTES``; while it is
locked even the right PIN is refused, and nothing more is counted. The right
PIN starts the count again, and so does staff unlocking it. Checking locks
the patron's row, so guesses made at the same moment are counted one after
another. A card number that is no patron's costs the same time as one that
is (a hash is checked either way), so timing doesn't tell a caller which
cards exist.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import LibraryPatron
from app.services.auth_utils import hash_password, verify_password
from app.services.library_patron_sessions import end_sessions

PIN_MIN_LENGTH = 4
PIN_MAX_LENGTH = 32
#: Wrong PINs in a row that lock it.
MAX_FAILURES = 5
#: How long it stays locked.
LOCK_MINUTES = 15

# Printable ASCII without the space and without "|".
_PIN_RE = re.compile(r"^[!-{}~]+$")


def pin_problem(pin: str | None) -> str | None:
    """Why ``pin`` can't be a PIN, said to whoever chose it; None if it can."""
    if not pin:
        return "Enter a PIN."
    if len(pin) < PIN_MIN_LENGTH:
        return f"A PIN has at least {PIN_MIN_LENGTH} characters."
    if len(pin) > PIN_MAX_LENGTH:
        return f"A PIN has at most {PIN_MAX_LENGTH} characters."
    if not _PIN_RE.match(pin):
        return "A PIN can have letters, digits and punctuation, but no spaces, accented letters or |."
    return None


def set_pin(patron: LibraryPatron, pin: str, now: datetime) -> None:
    """Give ``patron`` this PIN (checked with ``pin_problem`` first), unlock
    it, and end their sessions in the catalog. The caller commits."""
    problem = pin_problem(pin)
    if problem:
        raise ValueError(problem)
    patron.pin_hash = hash_password(pin)
    patron.pin_set_at = now
    patron.pin_failures = 0
    patron.pin_locked_until = None
    end_sessions(patron)


def clear_pin(patron: LibraryPatron) -> None:
    """Take ``patron``'s PIN away, and end their sessions in the catalog."""
    patron.pin_hash = None
    patron.pin_set_at = None
    patron.pin_failures = 0
    patron.pin_locked_until = None
    end_sessions(patron)


def unlock(patron: LibraryPatron) -> None:
    """Let ``patron`` try their PIN again now, with the count started again."""
    patron.pin_failures = 0
    patron.pin_locked_until = None


def locked_until(patron: LibraryPatron, now: datetime) -> datetime | None:
    """When ``patron``'s PIN is locked until, if it is locked now."""
    until = patron.pin_locked_until
    return until if until is not None and until > now else None


def minutes_left(until: datetime, now: datetime) -> int:
    """Whole minutes, rounded up, until ``until``: at least 1."""
    return max(1, math.ceil((until - now).total_seconds() / 60))


@dataclass(frozen=True)
class PinCheck:
    """What checking a PIN found. ``ok`` only for the right PIN of a patron
    whose PIN isn't locked. ``locked_until`` is set when it is locked now,
    including by this wrong PIN."""

    ok: bool
    locked_until: datetime | None = None


@lru_cache(maxsize=1)
def _decoy_hash() -> str:
    return hash_password("not-a-patron-pin")


def _spend_time(pin: str) -> None:
    """Check a hash no PIN matches, so a refusal takes as long as checking a
    real one."""
    verify_password(pin, _decoy_hash())


def patron_for_card(db: Session, org_id: UUID, card_number: str | None) -> LibraryPatron | None:
    """The patron in this library with ``card_number``, whatever its case."""
    card = (card_number or "").strip()
    if not card:
        return None
    return db.query(LibraryPatron).filter(
        LibraryPatron.organization_id == org_id,
        func.lower(LibraryPatron.card_number) == card.lower(),
    ).first()


def check(db: Session, patron: LibraryPatron | None, pin: str | None, now: datetime) -> PinCheck:
    """Whether ``pin`` is ``patron``'s PIN, counting a wrong one and locking
    the PIN after ``MAX_FAILURES`` in a row. ``patron`` None (no such card)
    is refused in the same time. Locks the patron's row; the caller
    commits."""
    pin = pin or ""
    if patron is None:
        _spend_time(pin)
        return PinCheck(ok=False)
    # Counted one after another, from what is stored now.
    db.query(LibraryPatron).filter(LibraryPatron.patron_id == patron.patron_id).with_for_update().populate_existing().one()
    held = locked_until(patron, now)
    if held is not None:
        return PinCheck(ok=False, locked_until=held)
    if patron.pin_hash is None or len(pin) > PIN_MAX_LENGTH:
        _spend_time(pin)
        return PinCheck(ok=False)
    if verify_password(pin, patron.pin_hash):
        if patron.pin_failures or patron.pin_locked_until is not None:
            unlock(patron)
        return PinCheck(ok=True)
    failures = (patron.pin_failures or 0) + 1
    if failures >= MAX_FAILURES:
        patron.pin_failures = 0
        patron.pin_locked_until = now + timedelta(minutes=LOCK_MINUTES)
        return PinCheck(ok=False, locked_until=patron.pin_locked_until)
    patron.pin_failures = failures
    return PinCheck(ok=False)
