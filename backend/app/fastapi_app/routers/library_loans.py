"""Loans (FastAPI): lending copies, renewing and checking them in.

A loan says which patron borrowed which copy, so its routes take the
circulation permissions, and require the Library app:

  list, get, statistics                    -> library.circulation.view
  check out, renew, check in, declare lost -> library.circulation.edit

The patron is given by id or card number and the copy by id or barcode, so a
desk can scan both; checking in needs only the copy. What may be lent, for
how long and how often renewed comes from the circulation rules
(services/library_loans.py, services/library_circulation_rules.py).

Fines (services/library_fines.py): a loan checked in or renewed after it
was due is fined if its policy says so, and the response names the charge
(``charged``). An open overdue loan says what it would be fined if it came
back now (``fine_so_far``).

At the desk, staff scan the patron's card first: ``/patron`` says whose it
is, why they can't borrow if they can't, and what they have on loan, owe
and have waiting on the hold shelf. The card number is sent in the body, so
that it isn't in the server's logs.

Holds (services/library_holds.py): lending a copy fills the patron's hold it
could fill, and a copy checked in is put aside for the next hold it can
fill, which the response names (``put_aside_for``): it goes to the hold
shelf, not back on the shelf.

Lending and taking back are the same steps a self-check machine takes
(services/library_desk.py, app/sip2/); a loan made or ended at one names it
(``lent_at_self_check``, ``returned_at_self_check``).

Lost copies (services/library_lost.py): an open loan may be declared lost,
which ends it, marks the copy lost, fines it for being late until then and
charges for the copy and processing as its fine policy says
(``charged_lost``); an open loan says what that would charge
(``lost_fees``), and on what day it will be declared lost automatically, if
its fine policy says so (``lost_on``); one declared lost that way says so
(``lost_automatically``). A copy declared lost that is checked in has been
found: the response says what was refunded (``found``).

Routes (all under /api/organizations/{org_id}/library/loans):
  GET    ""                  list (open, overdue, returned; patron, copy, q, pages)
  GET    /statistics         loans, renewals and returns in a period (format=csv for a file)
  POST   ""                  check out
  POST   /check-in           check a copy in by barcode or id
  POST   /patron             whose card this is, and how they stand
  GET    /patron/{patron_id}   the same, for a patron
  GET    /{loan_id}
  POST   /{loan_id}/renew
  POST   /{loan_id}/check-in
  POST   /{loan_id}/lost         declare lost
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
# The patron and copy as the reading-room desk shows them: the loan desk
# shows them the same way.
from app.fastapi_app.routers.library_requests import _item_out, _patron_out
from app.fastapi_app.routers.library_holds import hold_out, serialize_holds, shelving_out
from app.fastapi_app.schemas.library import (
    LibraryCirculationStatistics,
    LibraryDeskCard,
    LibraryDeskPatronOut,
    LibraryLoanCheckIn,
    LibraryLoanCreate,
    LibraryLoanListResponse,
    LibraryLoanOut,
)
from app.models import (
    BibHolding, BibItem, BibRecord, LibraryCharge, LibraryHold, LibraryLoan, LibraryLoanPolicy, LibraryPatron, User,
)
from app.permissions import Permission
from app.services import (
    library_calendar,
    library_circulation_stats,
    library_csv,
    library_desk,
    library_fines,
    library_loans,
    library_lost,
    library_reads,
    library_time,
)
from app.services.api_security import escape_ilike
from app.services.library_locations import location_paths
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/loans"
_APP = "library"
_ON_LOAN = library_desk.ON_LOAN
_NO_SUCH_CARD = "No patron in this library has that card number"

_VIEW = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)
_EDIT = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)

StatusFilter = Literal["open", "overdue", "returned", "lost", "all"]


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _loads():
    return (
        selectinload(LibraryLoan.patron).selectinload(LibraryPatron.blocks),
        selectinload(LibraryLoan.item).selectinload(BibItem.holding).selectinload(BibHolding.record),
        selectinload(LibraryLoan.loan_policy).selectinload(LibraryLoanPolicy.fine_policy),
        selectinload(LibraryLoan.lent_at_self_check),
        selectinload(LibraryLoan.returned_at_self_check),
    )


def _names(db: Session, loans: list[LibraryLoan]) -> dict:
    ids = {x for loan in loans for x in (loan.loaned_by_id, loan.returned_by_id, loan.found_by_id)}
    ids.discard(None)
    if not ids:
        return {}
    return {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    }


class _Fines:
    """What open overdue loans would be fined now, for one response."""

    def __init__(self, db: Session, org_id: UUID, loans: list[LibraryLoan], now: datetime):
        self.now = now
        self.zone = library_time.zone(db, org_id)
        self.calendar = library_calendar.load(db, org_id)
        self.currency = library_fines.terms(db, org_id).currency
        fined = [l.loan_id for l in loans if library_fines.fine_policy_of(l) is not None and l.returned_at is None]
        self.already = library_fines.charged_overdue(db, org_id, fined)

    def so_far(self, loan: LibraryLoan) -> dict | None:
        fine = library_fines.fine_so_far(
            loan, self.now, self.zone, self.calendar, self.already.get(loan.loan_id, library_fines.ZERO),
        )
        if fine is None:
            return None
        return {"amount": str(fine.amount), "units": fine.units, "unit": fine.unit, "currency": self.currency}


def charge_out(charge: LibraryCharge | None, currency: str) -> dict | None:
    """A fine just charged, as a loan response names it."""
    if charge is None:
        return None
    return {
        "charge_id": str(charge.charge_id),
        "amount": str(charge.amount),
        "units": charge.overdue_units,
        "unit": charge.overdue_unit,
        "currency": currency,
    }


def _lost_fees_out(loan: LibraryLoan, currency: str) -> dict | None:
    """What declaring an open loan lost would charge, and refund if it came
    back."""
    if not library_loans.is_open(loan):
        return None
    fees = library_lost.fees(loan)
    if fees is None:
        return None
    policy = library_fines.fine_policy_of(loan)
    return {
        "for_copy": str(fees.for_copy) if fees.for_copy is not None else None,
        "from_copy": fees.from_copy,
        "processing": str(fees.processing) if fees.processing is not None else None,
        "refunds_copy": fees.for_copy is not None and policy.refund_lost_fee,
        "refunds_processing": fees.processing is not None and policy.refund_processing_fee,
        "refund_days": policy.lost_refund_days,
        "currency": currency,
    }


def lost_charges_out(charges: list[LibraryCharge], currency: str) -> list[dict]:
    return [
        {
            "charge_id": str(c.charge_id),
            "kind": c.kind,
            "kind_label": library_fines.KIND_LABELS.get(c.kind, c.kind),
            "amount": str(c.amount),
            "currency": currency,
        }
        for c in charges
    ]


def _serialize(loan: LibraryLoan, paths: dict, names: dict, now: datetime, today: date, fines: _Fines) -> dict:
    policy = loan.loan_policy
    return {
        "loan_id": str(loan.loan_id),
        "patron": _patron_out(loan.patron, today),
        "item": _item_out(loan.item, paths),
        "loan_policy": {"id": str(policy.loan_policy_id), "name": policy.name, "max_renewals": policy.max_renewals}
        if policy is not None else None,
        "loaned_at": loan.loaned_at.isoformat(),
        "loaned_by": names.get(loan.loaned_by_id),
        "lent_at_self_check": loan.lent_at_self_check.name if loan.lent_at_self_check is not None else None,
        "due_at": loan.due_at.isoformat(),
        **library_loans.due_in_library(loan, fines.zone),
        "overdue": library_loans.is_overdue(loan, now),
        "renewals": loan.renewals,
        "last_renewed_at": _iso(loan.last_renewed_at),
        "returned_at": _iso(loan.returned_at),
        "returned_by": names.get(loan.returned_by_id),
        "returned_at_self_check": (
            loan.returned_at_self_check.name if loan.returned_at_self_check is not None else None
        ),
        "lost_at": _iso(loan.lost_at),
        "lost_automatically": loan.lost_automatically,
        # No longer naming the patron (services/library_privacy.py).
        "anonymized": loan.anonymized_at is not None,
        "lost_on": _iso(library_lost.lost_on(loan, fines.zone)),
        "found_at": _iso(loan.found_at),
        "found_by": names.get(loan.found_by_id),
        "lost_fees": _lost_fees_out(loan, fines.currency),
        "fine_so_far": fines.so_far(loan),
    }


def _many(db: Session, org_id: UUID, loans: list[LibraryLoan]) -> list[dict]:
    paths, names, now = location_paths(db, org_id), _names(db, loans), _now()
    today = library_time.today(db, org_id)
    fines = _Fines(db, org_id, loans, now)
    return [_serialize(loan, paths, names, now, today, fines) for loan in loans]


def _get(db: Session, org_id: UUID, loan_id: UUID, *, lock: bool = False) -> LibraryLoan:
    query = db.query(LibraryLoan).filter(LibraryLoan.loan_id == loan_id, LibraryLoan.organization_id == org_id)
    if lock:
        query = query.with_for_update(of=LibraryLoan)
    loan = query.options(*_loads()).first()
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    return loan


def _one(db: Session, org_id: UUID, loan_id: UUID, **extra) -> dict:
    db.expire_all()
    return {**_many(db, org_id, [_get(db, org_id, loan_id)])[0], **extra}


def _find_item(db: Session, org_id: UUID, item_id: str | None, barcode: str | None) -> BibItem:
    query = db.query(BibItem).filter(BibItem.organization_id == org_id)
    if item_id is not None:
        item = query.filter(BibItem.item_id == parse_uuid_or_raise(item_id, "item_id")).first()
        missing = "Copy not found"
    else:
        item = query.filter(BibItem.barcode == barcode).first()
        missing = "No copy in this library has that barcode"
    if item is None:
        raise HTTPException(status_code=400, detail=missing)
    return item


def _refused(exc: library_loans.LoanRefused) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get(_BASE, response_model=LibraryLoanListResponse, summary="List loans")
def list_loans(
    org_id: UUID,
    status: StatusFilter = Query("open"),
    patron_id: UUID | None = Query(None),
    item_id: UUID | None = Query(None),
    q: str | None = Query(None, max_length=200, description="A patron's name or card number, a barcode, or a title"),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """Open loans by due date, soonest first (overdue ones first of all);
    ended ones most recent first. ``returned``: ended, by coming back or
    being declared lost; ``lost``: declared lost and not found."""
    query = db.query(LibraryLoan).filter(LibraryLoan.organization_id == org_id)
    now = _now()
    if status == "open":
        query = query.filter(LibraryLoan.returned_at.is_(None))
    elif status == "overdue":
        query = query.filter(LibraryLoan.returned_at.is_(None), LibraryLoan.due_at < now)
    elif status == "returned":
        query = query.filter(LibraryLoan.returned_at.isnot(None))
    elif status == "lost":
        query = query.filter(LibraryLoan.lost_at.isnot(None), LibraryLoan.found_at.is_(None))
    if patron_id is not None:
        query = query.filter(LibraryLoan.patron_id == patron_id)
    if item_id is not None:
        query = query.filter(LibraryLoan.item_id == item_id)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = (
            query.outerjoin(LibraryPatron, LibraryPatron.patron_id == LibraryLoan.patron_id)
            .outerjoin(BibItem, BibItem.item_id == LibraryLoan.item_id)
            .outerjoin(BibHolding, BibHolding.holding_id == BibItem.holding_id)
            .outerjoin(BibRecord, BibRecord.bib_record_id == BibHolding.bib_record_id)
            .filter(or_(
                func.concat_ws(" ", LibraryPatron.given_names, LibraryPatron.family_name).ilike(term, escape="\\"),
                func.concat_ws(", ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
                LibraryPatron.card_number.ilike(term, escape="\\"),
                BibItem.barcode.ilike(term, escape="\\"),
                BibRecord.title.ilike(term, escape="\\"),
            ))
        )
    total = query.count()
    order = (
        (LibraryLoan.returned_at.desc(), LibraryLoan.loan_id) if status in ("returned", "lost")
        else (LibraryLoan.returned_at.is_(None).desc(), LibraryLoan.due_at, LibraryLoan.loan_id)
    )
    loans = query.options(*_loads()).order_by(*order).offset(offset).limit(limit).all()
    out = {"items": _many(db, org_id, loans), "total": total, "limit": limit, "offset": offset}
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(out["items"]), "loans", out)


@router.post(_BASE, status_code=201, response_model=LibraryLoanOut, summary="Check a copy out")
def check_out(org_id: UUID, body: LibraryLoanCreate, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """Lend a copy to a patron, due by the policy the circulation rules choose."""
    if body.patron_id is not None:
        patron = db.query(LibraryPatron).filter(
            LibraryPatron.organization_id == org_id,
            LibraryPatron.patron_id == parse_uuid_or_raise(body.patron_id, "patron_id"),
        ).first()
        missing = "Patron not found"
    else:
        patron = _with_card(db, org_id, body.card_number)
        missing = _NO_SUCH_CARD
    if patron is None:
        raise HTTPException(status_code=400, detail=missing)
    item = _find_item(db, org_id, body.item_id, body.barcode)
    try:
        lent = library_desk.lend(db, org_id, patron, item, user_id=auth.user_id, now=_now())
    except library_loans.LoanRefused as exc:
        raise _refused(exc) from None
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _ON_LOAN) from None
    db.commit()
    other = lent.other
    return _one(db, org_id, lent.loan.loan_id, other_copy_now=shelving_out(db, org_id, other) if other else None)


def _with_card(db: Session, org_id: UUID, card_number: str) -> LibraryPatron | None:
    return db.query(LibraryPatron).filter(
        LibraryPatron.organization_id == org_id, func.lower(LibraryPatron.card_number) == card_number.lower(),
    ).first()


def _at_desk(db: Session, org_id: UUID, patron: LibraryPatron) -> dict:
    today = library_time.today(db, org_id)
    on_loan = db.query(func.count(), func.count().filter(LibraryLoan.due_at < _now())).filter(
        LibraryLoan.organization_id == org_id,
        LibraryLoan.patron_id == patron.patron_id,
        LibraryLoan.returned_at.is_(None),
    ).one()
    holds = db.query(LibraryHold).filter(
        LibraryHold.organization_id == org_id, LibraryHold.patron_id == patron.patron_id,
    )
    ready = holds.filter(LibraryHold.status == "ready").order_by(LibraryHold.pickup_by, LibraryHold.hold_id).all()
    return {
        **_patron_out(patron, today),
        "category_name": patron.category.name if patron.category is not None else None,
        "cannot_borrow": library_loans.borrowing_problem(db, org_id, patron, today),
        "on_loan": on_loan[0],
        "overdue": on_loan[1],
        "owed": str(library_fines.balance(db, org_id, patron.patron_id)),
        "currency": library_fines.terms(db, org_id).currency,
        "holds_ready": serialize_holds(db, org_id, ready),
        "holds_waiting": holds.filter(LibraryHold.status == "waiting").count(),
    }


@router.post(_BASE + "/patron", response_model=LibraryDeskPatronOut, summary="Whose card this is")
def patron_with_card(
    org_id: UUID, body: LibraryDeskCard, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db),
):
    """The patron whose card was scanned at the desk, and how they stand."""
    patron = _with_card(db, org_id, body.card_number)
    if patron is None:
        raise HTTPException(status_code=404, detail=_NO_SUCH_CARD)
    out = _at_desk(db, org_id, patron)
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in([out]), "record", out)


@router.get(_BASE + "/patron/{patron_id}", response_model=LibraryDeskPatronOut, summary="How a patron stands")
def patron_at_desk(
    org_id: UUID, patron_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    """Why a patron can't borrow if they can't, and what they have on loan,
    owe and have waiting."""
    patron = db.query(LibraryPatron).filter(
        LibraryPatron.organization_id == org_id, LibraryPatron.patron_id == patron_id,
    ).first()
    if patron is None:
        raise HTTPException(status_code=404, detail="Patron not found")
    out = _at_desk(db, org_id, patron)
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in([out]), "record", out)


@router.post(_BASE + "/check-in", response_model=LibraryLoanOut, summary="Check a copy in")
def check_in_copy(org_id: UUID, body: LibraryLoanCheckIn, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """Check in the copy scanned: its open loan closes and it is on the
    shelf again. A copy declared lost has been found (``found``)."""
    item = _find_item(db, org_id, body.item_id, body.barcode)
    loan_id = db.query(LibraryLoan.loan_id).filter(
        LibraryLoan.organization_id == org_id, LibraryLoan.item_id == item.item_id, LibraryLoan.returned_at.is_(None),
    ).scalar()
    if loan_id is None:
        lost = library_lost.lost_loan_of(db, org_id, item.item_id)
        if lost is None:
            raise HTTPException(status_code=409, detail="This copy isn't on loan")
        loan_id = lost.loan_id
    return _close(db, org_id, loan_id, auth)


def _found(db: Session, org_id: UUID, loan: LibraryLoan, auth: AuthContext) -> dict:
    back = library_desk.take_back_lost(db, org_id, loan, user_id=auth.user_id, now=_now())
    currency = library_fines.terms(db, org_id).currency
    found = back.found
    found_out = {
        "in_time": found.in_time,
        "no_longer_owed": str(found.no_longer_owed),
        "refund_due": str(found.refund_due),
        "kept": lost_charges_out(found.kept, currency),
        "currency": currency,
    }
    hold = back.hold
    db.commit()
    return _one(
        db, org_id, loan.loan_id, put_aside_for=hold_out(db, org_id, hold.hold_id) if hold else None, found=found_out,
    )


def _close(db: Session, org_id: UUID, loan_id: UUID, auth: AuthContext) -> dict:
    loan = _get(db, org_id, loan_id, lock=True)
    if loan.lost_at is not None and loan.found_at is None:
        return _found(db, org_id, loan, auth)
    try:
        back = library_desk.take_back(db, org_id, loan, user_id=auth.user_id, now=_now())
    except library_loans.LoanRefused as exc:
        raise _refused(exc) from None
    charged = charge_out(back.charge, library_fines.terms(db, org_id).currency)
    hold = back.hold
    db.commit()
    return _one(
        db, org_id, loan_id, put_aside_for=hold_out(db, org_id, hold.hold_id) if hold else None, charged=charged,
    )


# A decade is more than any report asks for, and keeps one query bounded.
_LONGEST_PERIOD_DAYS = 3660


@router.get(_BASE + "/statistics", response_model=LibraryCirculationStatistics, summary="Circulation statistics")
def circulation_statistics(
    org_id: UUID,
    start: date = Query(..., description="First day of the period"),
    end: date = Query(..., description="Last day of the period"),
    format: Literal["json", "csv"] = Query("json", description="csv: the same figures as a file, a row each"),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """Loans, renewals, returns, lost copies, holds and active borrowers for
    a period, by month, by the copy's record type, material type, loan type
    and location, by patron category and by where (desk, each self-check
    machine, catalog), with the most borrowed titles. Days run midnight to
    midnight in the organization's time zone."""
    if end < start:
        raise HTTPException(status_code=422, detail="The period cannot end before it starts")
    if (end - start).days >= _LONGEST_PERIOD_DAYS:
        raise HTTPException(status_code=422, detail="Choose a period of ten years or less")
    stats = library_circulation_stats.statistics(db, org_id, start, end, library_time.zone_name(db, org_id))
    if format == "csv":
        return Response(
            content=library_csv.BOM + library_circulation_stats.to_csv(stats),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="circulation-{start}-to-{end}.csv"'},
        )
    return stats


@router.get(_BASE + "/{loan_id}", response_model=LibraryLoanOut, summary="Get a loan")
def get_loan(org_id: UUID, loan_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    out = _many(db, org_id, [_get(db, org_id, loan_id)])[0]
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in([out]), "loans", out)


@router.post(_BASE + "/{loan_id}/renew", response_model=LibraryLoanOut, summary="Renew a loan")
def renew_loan(org_id: UUID, loan_id: UUID, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """Renew by the rules as they are now: due again by the policy, never
    earlier than before. An overdue loan is fined first, if its policy says
    so (``charged``)."""
    loan = _get(db, org_id, loan_id, lock=True)
    try:
        charge = library_loans.renew(
            db, org_id, loan, now=_now(), today=library_time.today(db, org_id), zone=library_time.zone(db, org_id),
            calendar=library_calendar.load(db, org_id), user_id=auth.user_id,
        )
    except library_loans.LoanRefused as exc:
        raise _refused(exc) from None
    charged = charge_out(charge, library_fines.terms(db, org_id).currency)
    db.commit()
    return _one(db, org_id, loan_id, charged=charged)


@router.post(_BASE + "/{loan_id}/check-in", response_model=LibraryLoanOut, summary="Check a loan in")
def check_in_loan(org_id: UUID, loan_id: UUID, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    return _close(db, org_id, loan_id, auth)


@router.post(_BASE + "/{loan_id}/lost", response_model=LibraryLoanOut, summary="Declare a loan lost")
def declare_lost(org_id: UUID, loan_id: UUID, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """The copy isn't coming back: the loan ends, the copy is lost, and the
    patron is fined for the time it was late and charged for the copy and
    processing as its fine policy says (``charged``, ``charged_lost``)."""
    loan = _get(db, org_id, loan_id, lock=True)
    try:
        declared = library_lost.declare(
            db, org_id, loan, user_id=auth.user_id, now=_now(),
            zone=library_time.zone(db, org_id), calendar=library_calendar.load(db, org_id),
        )
    except library_loans.LoanRefused as exc:
        raise _refused(exc) from None
    currency = library_fines.terms(db, org_id).currency
    charged, charged_lost = charge_out(declared.overdue, currency), lost_charges_out(declared.charges, currency)
    db.commit()
    return _one(db, org_id, loan_id, charged=charged, charged_lost=charged_lost)
