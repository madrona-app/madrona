"""Loans (FastAPI): lending copies, renewing and checking them in.

A loan says which patron borrowed which copy, so its routes take the
circulation permissions, and require the Library app:

  list, get                                -> library.circulation.view
  check out, renew, check in               -> library.circulation.edit

The patron is given by id or card number and the copy by id or barcode, so a
desk can scan both; checking in needs only the copy. What may be lent, for
how long and how often renewed comes from the circulation rules
(services/library_loans.py, services/library_circulation_rules.py).

Fines (services/library_fines.py): a loan checked in or renewed after it
was due is fined if its policy says so, and the response names the charge
(``charged``). An open overdue loan says what it would be fined if it came
back now (``fine_so_far``).

Holds (services/library_holds.py): lending a copy fills the patron's hold it
could fill, and a copy checked in is put aside for the next hold it can
fill, which the response names (``put_aside_for``): it goes to the hold
shelf, not back on the shelf.

Routes (all under /api/organizations/{org_id}/library/loans):
  GET    ""                  list (open, overdue, returned; patron, copy, q, pages)
  POST   ""                  check out
  POST   /check-in           check a copy in by barcode or id
  GET    /{loan_id}
  POST   /{loan_id}/renew
  POST   /{loan_id}/check-in
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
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
from app.fastapi_app.routers.library_holds import hold_out, shelving_out
from app.fastapi_app.schemas.library import (
    LibraryLoanCheckIn,
    LibraryLoanCreate,
    LibraryLoanListResponse,
    LibraryLoanOut,
)
from app.models import BibHolding, BibItem, BibRecord, LibraryCharge, LibraryLoan, LibraryLoanPolicy, LibraryPatron, User
from app.permissions import Permission
from app.services import library_calendar, library_fines, library_holds, library_loans, library_time
from app.services.api_security import escape_ilike
from app.services.library_locations import location_paths
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/loans"
_APP = "library"
_ON_LOAN = "This copy is on loan already; check it in first"

_VIEW = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)
_EDIT = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)

StatusFilter = Literal["open", "overdue", "returned", "all"]


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _loads():
    return (
        selectinload(LibraryLoan.patron).selectinload(LibraryPatron.blocks),
        selectinload(LibraryLoan.item).selectinload(BibItem.holding).selectinload(BibHolding.record),
        selectinload(LibraryLoan.loan_policy).selectinload(LibraryLoanPolicy.fine_policy),
    )


def _names(db: Session, loans: list[LibraryLoan]) -> dict:
    ids = {x for loan in loans for x in (loan.loaned_by_id, loan.returned_by_id)}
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
        "due_at": loan.due_at.isoformat(),
        "overdue": library_loans.is_overdue(loan, now),
        "renewals": loan.renewals,
        "last_renewed_at": _iso(loan.last_renewed_at),
        "returned_at": _iso(loan.returned_at),
        "returned_by": names.get(loan.returned_by_id),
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


def _shelf_terms(db: Session, org_id: UUID) -> dict:
    return {
        "today": library_time.today(db, org_id),
        "calendar": library_calendar.load(db, org_id),
        "days": library_holds.pickup_days(db, org_id),
    }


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
    returned ones most recent first."""
    query = db.query(LibraryLoan).filter(LibraryLoan.organization_id == org_id)
    now = _now()
    if status == "open":
        query = query.filter(LibraryLoan.returned_at.is_(None))
    elif status == "overdue":
        query = query.filter(LibraryLoan.returned_at.is_(None), LibraryLoan.due_at < now)
    elif status == "returned":
        query = query.filter(LibraryLoan.returned_at.isnot(None))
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
        (LibraryLoan.returned_at.desc(), LibraryLoan.loan_id) if status == "returned"
        else (LibraryLoan.returned_at.is_(None).desc(), LibraryLoan.due_at, LibraryLoan.loan_id)
    )
    loans = query.options(*_loads()).order_by(*order).offset(offset).limit(limit).all()
    return {"items": _many(db, org_id, loans), "total": total, "limit": limit, "offset": offset}


@router.post(_BASE, status_code=201, response_model=LibraryLoanOut, summary="Check a copy out")
def check_out(org_id: UUID, body: LibraryLoanCreate, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """Lend a copy to a patron, due by the policy the circulation rules choose."""
    patrons = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
    if body.patron_id is not None:
        patron = patrons.filter(LibraryPatron.patron_id == parse_uuid_or_raise(body.patron_id, "patron_id")).first()
        missing = "Patron not found"
    else:
        patron = patrons.filter(func.lower(LibraryPatron.card_number) == body.card_number.lower()).first()
        missing = "No patron in this library has that card number"
    if patron is None:
        raise HTTPException(status_code=400, detail=missing)
    item = _find_item(db, org_id, body.item_id, body.barcode)
    # Two desks lending one copy: the second waits here, then finds it out.
    db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    db.refresh(item)
    # Limits count this patron's loans: one desk at a time per patron.
    db.query(LibraryPatron.patron_id).filter(LibraryPatron.patron_id == patron.patron_id).with_for_update().one()
    if library_loans.item_on_loan(db, org_id, item.item_id):
        raise HTTPException(status_code=409, detail=_ON_LOAN)
    now = _now()
    terms = _shelf_terms(db, org_id)
    try:
        loan = library_loans.check_out(
            db, org_id, patron, item, user_id=auth.user_id, now=now,
            today=terms["today"], zone=library_time.zone(db, org_id), calendar=terms["calendar"],
        )
    except library_loans.LoanRefused as exc:
        raise _refused(exc) from None
    db.add(loan)
    item.updated_by_id = auth.user_id
    item.updated_at = now
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _ON_LOAN) from None
    _, other = library_holds.fill(db, org_id, patron, item, loan, user_id=auth.user_id, now=now, **terms)
    if other is not None:
        other.item.updated_by_id = auth.user_id
        other.item.updated_at = now
    db.commit()
    return _one(db, org_id, loan.loan_id, other_copy_now=shelving_out(db, org_id, other) if other else None)


@router.post(_BASE + "/check-in", response_model=LibraryLoanOut, summary="Check a copy in")
def check_in_copy(org_id: UUID, body: LibraryLoanCheckIn, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """Check in the copy scanned: its open loan closes and it is on the shelf again."""
    item = _find_item(db, org_id, body.item_id, body.barcode)
    loan_id = db.query(LibraryLoan.loan_id).filter(
        LibraryLoan.organization_id == org_id, LibraryLoan.item_id == item.item_id, LibraryLoan.returned_at.is_(None),
    ).scalar()
    if loan_id is None:
        raise HTTPException(status_code=409, detail="This copy isn't on loan")
    return _close(db, org_id, loan_id, auth)


def _close(db: Session, org_id: UUID, loan_id: UUID, auth: AuthContext) -> dict:
    loan = _get(db, org_id, loan_id, lock=True)
    if loan.item is not None:
        db.query(BibItem.item_id).filter(BibItem.item_id == loan.item_id).with_for_update().one()
    now = _now()
    try:
        charge = library_loans.check_in(
            db, org_id, loan, user_id=auth.user_id, now=now,
            zone=library_time.zone(db, org_id), calendar=library_calendar.load(db, org_id),
        )
    except library_loans.LoanRefused as exc:
        raise _refused(exc) from None
    charged = charge_out(charge, library_fines.terms(db, org_id).currency)
    hold = None
    if loan.item is not None:
        loan.item.updated_by_id = auth.user_id
        loan.item.updated_at = now
        hold = library_holds.put_aside(db, org_id, loan.item, user_id=auth.user_id, now=now, **_shelf_terms(db, org_id))
    db.commit()
    return _one(
        db, org_id, loan_id, put_aside_for=hold_out(db, org_id, hold.hold_id) if hold else None, charged=charged,
    )


@router.get(_BASE + "/{loan_id}", response_model=LibraryLoanOut, summary="Get a loan")
def get_loan(org_id: UUID, loan_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    return _many(db, org_id, [_get(db, org_id, loan_id)])[0]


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
