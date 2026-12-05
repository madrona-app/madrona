"""Staff shown patrons' details: who saw whose, what, and on what day.

Who a library's patrons are, and what they borrow, is confidential: library
records laws let staff see it to run the library, and for nothing else. So
each time a member of staff is shown a patron's details, a row says who,
whose, what (``LIBRARY_PATRON_READ_WHAT``: their record, their loans, a
report naming them...) and the library's day; once a day for each, counting
the times (LibraryPatronRead). Shown means sent to them by the API. Each
patron named on a page of a list counts, not only one opened: the list of
loans names its patrons as plainly as a patron's record does.

Not logged:

- staff acting for a patron: lending, taking back, renewing, placing a
  hold, taking a payment. The loan or the charge says what was done; a row
  here would go on saying it, by the day, after the loan stops naming the
  patron (services/library_privacy.py);
- the patron reading their own account in the catalog, and self-check
  machines: the disclosure log covers machines another organization runs
  (services/library_sharing.py);
- what was searched for: a search by name names someone who may not be a
  patron at all.

By the day, not the moment: see LibraryPatronRead.

The log is for the library's administrators (library.manage), and seeing it
is logged too ("reads"). A day older than the library's
``patron_reads_kept_days`` (365 unless it says; empty: kept for good) is
deleted by the hourly privacy run (tasks/library.py).

A read that can't be logged isn't shown: ``log`` runs in the request's own
transaction, which the route commits before it answers.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import exists
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import LibraryPatron, LibraryPatronRead, LibrarySettings, Organization
from app.services import library_time

DEFAULT_KEPT_DAYS = 365
# Rows in one statement: seven values each, within the 65,535 one may carry.
_PART = 5000

LABELS = {
    "record": "Their record",
    "list": "The list of patrons",
    "loans": "Their loans",
    "holds": "Their holds",
    "requests": "Their reading-room requests",
    "charges": "What they owe",
    "notices": "Notices to them",
    "visits": "The sign-in register",
    "blocks": "Their blocks",
    "sharing": "Their consents and data shared",
    "history": "Changes to their record",
    "reports": "A report",
    "reads": "This log",
}


def log(db: Session, org_id: UUID, user_id: UUID | None, patron_ids, what: str) -> None:
    """``user_id`` was shown the details of ``patron_ids``: ``what``. Not
    committed: the route commits it with the rest."""
    ids = sorted({p for p in patron_ids if p is not None}, key=str)
    if not ids or user_id is None:
        return
    if what not in LABELS:
        raise ValueError(f"Not something of a patron's: {what!r}")
    R = LibraryPatronRead
    day = library_time.today(db, org_id)

    def upsert(patron_ids: list[UUID]) -> None:
        # In the order of the patrons' ids, so two pages naming the same
        # patrons at once wait for each other, not deadlock; in parts that
        # keep within what one statement may carry.
        for start in range(0, len(patron_ids), _PART):
            stmt = pg_insert(R).values([
                {"read_id": uuid.uuid4(), "organization_id": org_id, "patron_id": patron_id, "user_id": user_id,
                 "day": day, "what": what, "times": 1}
                for patron_id in patron_ids[start:start + _PART]
            ])
            db.execute(stmt.on_conflict_do_update(
                index_elements=[R.patron_id, R.user_id, R.day, R.what], set_={"times": R.times + 1},
            ))

    try:
        with db.begin_nested():
            upsert(ids)
    except IntegrityError:
        # A patron deleted at another desk since they were read: there is no
        # one to name for them now, so log the others.
        still = {row[0] for row in db.query(LibraryPatron.patron_id).filter(LibraryPatron.patron_id.in_(ids))}
        upsert(sorted(still, key=str))


def named_in(rows) -> list[UUID]:
    """The patrons named by the rows a route answers with: each row's
    ``patron``, when it is a dict with the patron's ``patron_id``; else the
    row's own ``patron_id``."""
    ids = []
    for row in rows:
        if not row:
            continue
        patron = row.get("patron")
        patron_id = patron.get("patron_id") if isinstance(patron, dict) else row.get("patron_id")
        if patron_id:
            ids.append(UUID(str(patron_id)))
    return ids


def shown(db: Session, org_id: UUID, user_id: UUID | None, patron_ids, what: str, out):
    """For a route about to answer with ``out``: log what it shows, commit,
    and give back ``out``. Build ``out`` first: committing ends the
    request's row-level security scope, so nothing may be read after."""
    log(db, org_id, user_id, patron_ids, what)
    db.commit()
    return out


def kept_days(db: Session, org_id: UUID) -> int | None:
    """How many days the library keeps a day of the log; None: for good."""
    row = db.query(LibrarySettings.patron_reads_kept_days).filter(LibrarySettings.organization_id == org_id).first()
    return DEFAULT_KEPT_DAYS if row is None else row[0]


def forget_old(db: Session, now: datetime | None = None) -> int:
    """Every library: delete the days of the log older than it keeps them;
    commits. How many rows went."""
    now = now or library_time.now()
    R = LibraryPatronRead
    org_ids = [
        row[0] for row in db.query(Organization.organization_id).filter(
            exists().where(R.organization_id == Organization.organization_id),
        )
    ]
    deleted = 0
    for org_id in org_ids:
        days = kept_days(db, org_id)
        if days is None:
            continue
        before = now.astimezone(library_time.zone(db, org_id)).date() - timedelta(days=days)
        deleted += db.query(R).filter(R.organization_id == org_id, R.day < before).delete(synchronize_session=False)
    db.commit()
    return deleted
