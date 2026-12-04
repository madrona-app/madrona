"""Patrons' privacy: loans and holds that stop naming the patron.

What a patron borrowed is theirs to keep private, and library records laws
treat it as confidential. So a loan that has ended, and a hold that has
closed, stop naming the patron ``anonymize_after_days`` after (the
library's settings; 0, the default: at the next run, within the hour;
empty: never, each patron keeps their history):

- the loan's patron is cleared and ``anonymized_at`` set; the same for a
  hold; and the notices sent about them stop naming the patron too, each
  taken out of the batch it was sent in (``batch_id``), which it shared
  with the patron's other notices of the time;
- the loan keeps what the statistics count
  (services/library_circulation_stats.py): what was lent, when and where,
  the patron's category when it was lent, and ``borrower_key``;
- not while a charge on the loan is still owed, or owed back: the desk
  works those out with the loan in front of it. Once settled, the next run
  takes it;
- not a loan declared lost whose copy hasn't been found: it is the record
  of who has the copy.

Charges keep naming the patron, and what each was for: they are the
library's accounts (services/library_fines.py), so a loan that was fined
can be found from its charge. Lending or renewing for another organization
at its self-check account is in the data-sharing log, by the day
(services/library_sharing.py). Reading-room requests and the sign-in
register are left as they are: special collections keep records of use for
the security of their collections.

The borrower key. An HMAC of the organization and the patron, keyed with a
secret derived from the server's SECRET_KEY, which is not in the database,
so a key can't be turned back into the patron. Loans by one patron share
it, so the statistics can count borrowers. These rules keep it from tying
a patron's loans back to them:

- a loan gets its key only when it stops naming the patron: no row that
  names a patron holds their key, so their open loans, and the next they
  borrow, don't lead to the ones that no longer name them. The statistics
  work out the key of a loan that still names its patron when they count;
- a loan with a charge on it (``fined_clause``), which the accounts tie to
  the patron, gets the patron's other key, for fined loans
  (``borrower_key(..., fined=True)``): it leads only to their other fined
  loans, which the accounts name anyway, not to the rest;
- a loan lent or renewed for another organization at its self-check
  account (``for_another_clause``), and not fined, gets no key and counts
  as a borrower of its own;
- a notice, as above, leaves its batch.

So a patron with fined loans in a period counts as two borrowers in it,
and once more for each loan made for another organization.

A new SECRET_KEY starts new keys: a patron who borrowed on both sides of
the change counts twice in a period spanning it.

Runs every hour (tasks/library.py) for every library, whether or not the
Library app is on: patrons' privacy doesn't stop when the app does.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import String, case, cast, exists, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session, aliased

from app.models import (
    LibraryCharge,
    LibraryHold,
    LibraryLoan,
    LibraryLoanRenewal,
    LibraryNotice,
    LibrarySelfCheckAccount,
    LibrarySettings,
)
from app.services import library_time

logger = logging.getLogger(__name__)

# The most loans, and holds, one run anonymizes in a library; the next run
# goes on.
MAX_PER_RUN = 5000
DEFAULT_AFTER_DAYS = 0


def _key_secret() -> bytes:
    from app.config import get_settings

    return hashlib.sha256(b"madrona-library-borrower-key\x00" + get_settings().secret_key.encode()).digest()


def borrower_key(org_id: UUID, patron_id: UUID, *, fined: bool = False) -> str:
    """The code a loan keeps for its patron once it stops naming them: the
    same for each of their loans in this library (``fined``: each of their
    fined loans), and saying nothing of who they are."""
    message = f"{org_id}:{patron_id}" + (":fined" if fined else "")
    return hmac.new(_key_secret(), message.encode(), hashlib.sha256).hexdigest()


def fined_clause():
    """Loans with a charge on them, which the library's accounts tie to the
    patron. For a query of ``LibraryLoan``."""
    C = aliased(LibraryCharge)
    return exists().where(C.loan_id == LibraryLoan.loan_id)


def for_another_clause():
    """Loans lent or renewed at a self-check account another organization
    runs, which the data-sharing log ties to the patron (by the day:
    services/library_sharing.py). For a query of ``LibraryLoan``."""
    L = LibraryLoan
    RN = aliased(LibraryLoanRenewal)
    lent_by, renewed_by = aliased(LibrarySelfCheckAccount), aliased(LibrarySelfCheckAccount)
    return or_(
        exists().where(lent_by.self_check_account_id == L.lent_at_self_check_id, lent_by.recipient_id.isnot(None)),
        exists().where(
            RN.loan_id == L.loan_id, renewed_by.self_check_account_id == RN.self_check_account_id,
            renewed_by.recipient_id.isnot(None),
        ),
    )


def key_for(org_id: UUID, patron_id: UUID, *, fined: bool, for_another: bool) -> str | None:
    """The key a loan gets when it stops naming ``patron_id``."""
    if fined:
        return borrower_key(org_id, patron_id, fined=True)
    if for_another:
        return None
    return borrower_key(org_id, patron_id)


def named_keys(org_id: UUID, patron_ids):
    """A table of (``patron_id``, ``borrower_key``, ``fined_key``): the keys
    each patron's loans get when they stop naming them, for loans that still
    do; None when there are none. Made here, not stored: see the module's
    rules."""
    ids = sorted({p for p in patron_ids if p is not None}, key=str)
    if not ids:
        return None
    keys = [borrower_key(org_id, p) for p in ids]
    fined = [borrower_key(org_id, p, fined=True) for p in ids]
    return select(
        func.unnest(literal(ids, ARRAY(PG_UUID(as_uuid=True))), type_=PG_UUID(as_uuid=True)).label("patron_id"),
        func.unnest(literal(keys, ARRAY(String)), type_=String).label("borrower_key"),
        func.unnest(literal(fined, ARRAY(String)), type_=String).label("fined_key"),
    ).subquery("named_borrowers")


def with_named(query, named):
    """``query`` (of loans) joined to ``named`` (``named_keys``), if any."""
    if named is None:
        return query
    return query.outerjoin(named, named.c.patron_id == LibraryLoan.patron_id)


def borrower(named):
    """What tells one borrower from another in a query of loans joined
    ``with_named``: the borrower key, stored or made, as ``key_for`` gives
    it; a loan of its own when it gets no key, or has no patron to tell
    (lent before loans kept keys, or its patron since deleted)."""
    L = LibraryLoan
    own = func.concat("loan:", cast(L.loan_id, String))
    made, made_fined = (None, None) if named is None else (named.c.borrower_key, named.c.fined_key)
    return case(
        (fined_clause(), func.coalesce(L.borrower_key, made_fined, own)),
        (for_another_clause(), own),
        else_=func.coalesce(L.borrower_key, made, own),
    )


def anonymize_after_days(db: Session, org_id: UUID) -> int | None:
    """How many days after a loan ends, or a hold closes, it stops naming
    the patron; None: never. A library that hasn't said has the default."""
    row = db.query(LibrarySettings.anonymize_after_days).filter(LibrarySettings.organization_id == org_id).first()
    return DEFAULT_AFTER_DAYS if row is None else row[0]


@dataclass
class Anonymized:
    loans: int = 0
    holds: int = 0
    notices: int = 0
    # More were due than one run takes.
    more: bool = False


def _due_loans(db: Session, org_id: UUID, before: datetime):
    L, C = LibraryLoan, LibraryCharge
    unsettled = exists().where(C.loan_id == L.loan_id, or_(C.outstanding > 0, C.refund_due > 0))
    return (
        db.query(L.loan_id, L.patron_id, fined_clause(), for_another_clause())
        .filter(
            L.organization_id == org_id,
            L.patron_id.isnot(None),
            L.returned_at.isnot(None),
            L.returned_at <= before,
            or_(L.lost_at.is_(None), L.found_at.isnot(None)),
            ~unsettled,
        )
        .order_by(L.returned_at, L.loan_id)
        .limit(MAX_PER_RUN + 1)
        # One being changed at the desk (a charge on it paid, say) waits for the next run.
        .with_for_update(of=L, skip_locked=True)
        .all()
    )


def anonymize(db: Session, org_id: UUID, *, now: datetime) -> Anonymized:
    """Make the loans and holds of ``org_id`` that are due stop naming their
    patron, and the notices about them; commits."""
    days = anonymize_after_days(db, org_id)
    if days is None:
        return Anonymized()
    before = now - timedelta(days=days)
    out = Anonymized()

    L = LibraryLoan
    loans = _due_loans(db, org_id, before)
    out.more = len(loans) > MAX_PER_RUN
    loans = loans[:MAX_PER_RUN]
    if loans:
        db.execute(update(L), [
            {
                "loan_id": loan_id, "patron_id": None, "anonymized_at": now,
                # The key is made now, from the patron it is about to forget.
                "borrower_key": key_for(org_id, patron_id, fined=fined, for_another=for_another),
            }
            for loan_id, patron_id, fined, for_another in loans
        ])
    out.loans = len(loans)

    H = LibraryHold
    holds = [
        row[0] for row in db.query(H.hold_id).filter(
            H.organization_id == org_id, H.patron_id.isnot(None), H.closed_at.isnot(None), H.closed_at <= before,
        ).order_by(H.closed_at, H.hold_id).limit(MAX_PER_RUN + 1).with_for_update(skip_locked=True).all()
    ]
    out.more = out.more or len(holds) > MAX_PER_RUN
    holds = holds[:MAX_PER_RUN]
    if holds:
        db.execute(update(H).where(H.hold_id.in_(holds)).values(patron_id=None, anonymized_at=now))
    out.holds = len(holds)

    # Notices about loans and holds that no longer name the patron, once
    # they are past sending. Each leaves its batch: the patron's other
    # notices sent with it, about loans still theirs, would say whose it was.
    N = LibraryNotice
    about_anonymized = or_(
        exists().where(L.loan_id == N.loan_id, L.anonymized_at.isnot(None)),
        exists().where(H.hold_id == N.hold_id, H.anonymized_at.isnot(None)),
    )
    out.notices = db.execute(
        update(N)
        .where(N.organization_id == org_id, N.patron_id.isnot(None), N.status != "queued", about_anonymized)
        .values(patron_id=None, batch_id=func.gen_random_uuid())
        .execution_options(synchronize_session=False)
    ).rowcount or 0
    db.commit()
    return out


def org_ids_to_check(db: Session) -> list[UUID]:
    """Libraries with an ended loan or a closed hold still naming a patron."""
    L, H = LibraryLoan, LibraryHold
    loans = select(L.organization_id).where(L.patron_id.isnot(None), L.returned_at.isnot(None))
    holds = select(H.organization_id).where(H.patron_id.isnot(None), H.closed_at.isnot(None))
    return [row[0] for row in db.execute(loans.union(holds))]


def run_scheduled(db: Session, now: datetime | None = None) -> dict:
    """Every library: anonymize the loans and holds that are due."""
    now = now or library_time.now()
    totals = {"libraries": 0, "loans": 0, "holds": 0, "notices": 0, "more": 0, "failed": 0}
    for org_id in org_ids_to_check(db):
        try:
            done = anonymize(db, org_id, now=now)
        except Exception:  # noqa: BLE001 - one library's failure must not stop the others
            db.rollback()
            totals["failed"] += 1
            logger.exception("Anonymizing loans failed for org %s", org_id)
            continue
        totals["libraries"] += 1
        totals["loans"] += done.loans
        totals["holds"] += done.holds
        totals["notices"] += done.notices
        totals["more"] += int(done.more)
    return totals
