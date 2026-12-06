"""Fines and charges (FastAPI): what patrons owe, and what brings it down.

Overdue fines are charged by circulation, when a late loan comes back or is
renewed (services/library_fines.py), and lost copies when a loan is
declared lost (services/library_lost.py). Here staff see the ledger, add
other charges, take payments, waive and cancel, give back what is owed
back or put it towards what is owed, and add up what came in and went out.

Every route requires the Library app:

  see charges and transactions          -> library.circulation.view
  add a charge, take a payment          -> library.circulation.edit
  waive, cancel a charge made in error,
  give money back, set it off           -> library.circulation.manage

Routes (all under /api/organizations/{org_id}/library/fines):
  GET    /charges                    the ledger (patron, owed, settled or owed back, kind, q, pages)
  POST   /charges                    charge a patron
  GET    /charges/{charge_id}
  POST   /charges/{charge_id}/cancel cancel a charge made in error
  POST   /pay                        a payment over a patron's charges, oldest first
  POST   /waive                      a waiver over a patron's charges, oldest first
  POST   /refund                     money owed back to a patron given back, oldest first
  POST   /set-off                    money owed back to a patron put towards what they owe
  GET    /transactions               what came in, was let go and went out between two days

Each step locks the charges it changes, so two desks can't take the same
money twice; the database refuses anything that would leave a charge owing
less than nothing.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.routers.library_requests import _patron_out
from app.fastapi_app.schemas.library import (
    ActionMethod,
    LibraryChargeBatchOut,
    LibraryChargeCancel,
    LibraryChargeCreate,
    LibraryChargeListResponse,
    LibraryChargeOut,
    LibraryChargePay,
    LibraryChargeRefund,
    LibraryChargeSetOff,
    LibraryChargeWaive,
    LibraryTransactionListResponse,
)
from app.models import (
    BibHolding,
    BibItem,
    LibraryCharge,
    LibraryChargeAction,
    LibraryPatron,
    User,
)
from app.permissions import Permission
from app.services import library_fines, library_reads, library_time
from app.services.api_security import escape_ilike
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/fines"
_APP = "library"
# The longest span the transactions report covers at once.
MAX_REPORT_DAYS = 366

_VIEW = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)
_EDIT = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_EDIT)
_MANAGE = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)

StatusFilter = Literal["owed", "settled", "refund_due", "all"]
KindFilter = Literal["overdue", "lost", "lost_processing", "manual"]


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _amount(value: Decimal) -> str:
    return str(library_fines.money(value))


def _loads():
    return (
        selectinload(LibraryCharge.patron).selectinload(LibraryPatron.blocks),
        selectinload(LibraryCharge.item).selectinload(BibItem.holding),
        selectinload(LibraryCharge.actions),
    )


def _names(db: Session, user_ids) -> dict:
    ids = {i for i in user_ids if i is not None}
    if not ids:
        return {}
    return {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    }


def _description(charge: LibraryCharge) -> str | None:
    if charge.kind == "overdue" and charge.overdue_units:
        return library_fines.describe_overdue(charge.overdue_units, charge.overdue_unit)
    return charge.description


def _action_out(action: LibraryChargeAction, names: dict) -> dict:
    return {
        "action_id": str(action.action_id),
        "kind": action.kind,
        "kind_label": library_fines.ACTION_LABELS.get(action.kind, action.kind),
        "amount": _amount(action.amount),
        "method": action.method,
        "method_label": library_fines.METHOD_LABELS.get(action.method) if action.method else None,
        "reference": action.reference,
        "note": action.note,
        "batch_id": str(action.batch_id),
        "created_at": action.created_at.isoformat(),
        "created_by": names.get(action.created_by_id),
    }


def _charge_out(charge: LibraryCharge, names: dict, today: date) -> dict:
    settled = library_fines.settled_by(charge)
    item = charge.item
    return {
        "charge_id": str(charge.charge_id),
        "kind": charge.kind,
        "kind_label": library_fines.KIND_LABELS.get(charge.kind, charge.kind),
        "description": _description(charge),
        "patron": _patron_out(charge.patron, today),
        "loan_id": _iso_id(charge.loan_id),
        "item_id": _iso_id(charge.item_id),
        "barcode": item.barcode if item is not None else None,
        "bib_record_id": _iso_id(item.holding.bib_record_id) if item is not None and item.holding else None,
        "title": charge.title,
        "item_label": charge.item_label,
        "amount": _amount(charge.amount),
        "outstanding": _amount(charge.outstanding),
        "paid": _amount(settled["payment"]),
        "waived": _amount(settled["waiver"]),
        "cancelled": _amount(settled["cancellation"]),
        "found": _amount(settled["found"]),
        "refund_due": _amount(charge.refund_due),
        "refunded": _amount(settled["refund"]),
        "status": "owed" if charge.outstanding > 0 else "settled",
        "due_at": _iso(charge.due_at),
        "overdue_until": _iso(charge.overdue_until),
        "overdue_units": charge.overdue_units,
        "overdue_unit": charge.overdue_unit,
        "created_at": charge.created_at.isoformat(),
        "created_by": names.get(charge.created_by_id),
        "actions": [_action_out(a, names) for a in charge.actions],
    }


def _iso_id(value) -> str | None:
    return str(value) if value is not None else None


def _many(db: Session, org_id: UUID, charges: list[LibraryCharge]) -> list[dict]:
    names = _names(
        db,
        [c.created_by_id for c in charges] + [a.created_by_id for c in charges for a in c.actions],
    )
    today = library_time.today(db, org_id)
    return [_charge_out(c, names, today) for c in charges]


def _refused(exc: library_fines.FineRefused) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


def _patron(db: Session, org_id: UUID, patron_id: str | None, card_number: str | None = None) -> LibraryPatron:
    patrons = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
    if patron_id is not None:
        patron = patrons.filter(LibraryPatron.patron_id == parse_uuid_or_raise(patron_id, "patron_id")).first()
        missing = "Patron not found"
    else:
        patron = patrons.filter(func.lower(LibraryPatron.card_number) == card_number.lower()).first()
        missing = "No patron in this library has that card number"
    if patron is None:
        raise HTTPException(status_code=400, detail=missing)
    return patron


def _get(db: Session, org_id: UUID, charge_id: UUID, *, lock: bool = False) -> LibraryCharge:
    query = db.query(LibraryCharge).filter(
        LibraryCharge.charge_id == charge_id, LibraryCharge.organization_id == org_id,
    )
    if lock:
        query = query.with_for_update(of=LibraryCharge)
    charge = query.options(*_loads()).first()
    if charge is None:
        raise HTTPException(status_code=404, detail="Charge not found")
    return charge


def _charge_ids(raw: list[str] | None) -> list[UUID] | None:
    if raw is None:
        return None
    if not raw:
        raise HTTPException(status_code=422, detail="Choose at least one charge")
    return [parse_uuid_or_raise(value, "charge_ids") for value in raw]


@router.get(_BASE + "/charges", response_model=LibraryChargeListResponse, summary="List charges")
def list_charges(
    org_id: UUID,
    status: StatusFilter = Query("owed"),
    kind: KindFilter | None = Query(None),
    patron_id: UUID | None = Query(None),
    q: str | None = Query(None, max_length=200, description="A patron's name or card number, a title, or a barcode"),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """Charges, oldest first while owed or owed back, newest first
    otherwise; with what is still owed, and owed back, on all of them, and,
    for one patron, their balance, the library's limit and what is owed
    back to them."""
    query = db.query(LibraryCharge).filter(LibraryCharge.organization_id == org_id)
    if status == "owed":
        query = query.filter(LibraryCharge.outstanding > 0)
    elif status == "settled":
        query = query.filter(LibraryCharge.outstanding == 0)
    elif status == "refund_due":
        query = query.filter(LibraryCharge.refund_due > 0)
    if kind is not None:
        query = query.filter(LibraryCharge.kind == kind)
    if patron_id is not None:
        query = query.filter(LibraryCharge.patron_id == patron_id)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = (
            query.outerjoin(LibraryPatron, LibraryPatron.patron_id == LibraryCharge.patron_id)
            .outerjoin(BibItem, BibItem.item_id == LibraryCharge.item_id)
            .filter(or_(
                func.concat_ws(" ", LibraryPatron.given_names, LibraryPatron.family_name).ilike(term, escape="\\"),
                func.concat_ws(", ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
                LibraryPatron.card_number.ilike(term, escape="\\"),
                LibraryCharge.title.ilike(term, escape="\\"),
                LibraryCharge.description.ilike(term, escape="\\"),
                BibItem.barcode.ilike(term, escape="\\"),
            ))
        )
    total = query.count()
    outstanding, owed_back = query.with_entities(
        func.coalesce(func.sum(LibraryCharge.outstanding), 0), func.coalesce(func.sum(LibraryCharge.refund_due), 0),
    ).one()
    order = (
        (LibraryCharge.created_at, LibraryCharge.charge_id) if status in ("owed", "refund_due")
        else (LibraryCharge.created_at.desc(), LibraryCharge.charge_id)
    )
    charges = query.options(*_loads()).order_by(*order).offset(offset).limit(limit).all()
    t = library_fines.terms(db, org_id)
    out = {
        "items": _many(db, org_id, charges),
        "total": total,
        "limit": limit,
        "offset": offset,
        "currency": t.currency,
        "outstanding_total": _amount(outstanding),
        "refund_due_total": _amount(owed_back),
        "fines_limit": _amount(t.limit) if t.limit is not None else None,
    }
    if patron_id is not None:
        out["balance"] = _amount(library_fines.balance(db, org_id, patron_id))
        out["refund_due"] = _amount(library_fines.refund_due(db, org_id, patron_id))
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(out["items"]), "charges", out)


@router.post(_BASE + "/charges", status_code=201, response_model=LibraryChargeOut, summary="Charge a patron")
def add_charge(org_id: UUID, body: LibraryChargeCreate, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """A charge for anything but an overdue fine: a lost card, a damaged
    copy, photocopies. It may name the copy it is about."""
    patron = _patron(db, org_id, body.patron_id, body.card_number)
    item = None
    if body.item_id is not None or body.barcode is not None:
        items = db.query(BibItem).filter(BibItem.organization_id == org_id).options(
            selectinload(BibItem.holding).selectinload(BibHolding.record),
        )
        if body.item_id is not None:
            item = items.filter(BibItem.item_id == parse_uuid_or_raise(body.item_id, "item_id")).first()
            missing = "Copy not found"
        else:
            item = items.filter(BibItem.barcode == body.barcode).first()
            missing = "No copy in this library has that barcode"
        if item is None:
            raise HTTPException(status_code=400, detail=missing)
    try:
        charge = library_fines.add_charge(
            db, org_id, patron, amount=body.amount, description=body.description, item=item,
            user_id=auth.user_id, now=_now(),
        )
    except library_fines.FineRefused as exc:
        raise _refused(exc) from None
    db.commit()
    db.expire_all()
    return _many(db, org_id, [_get(db, org_id, charge.charge_id)])[0]


@router.get(_BASE + "/charges/{charge_id}", response_model=LibraryChargeOut, summary="Get a charge")
def get_charge(org_id: UUID, charge_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    out = _many(db, org_id, [_get(db, org_id, charge_id)])[0]
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in([out]), "charges", out)


@router.post(_BASE + "/charges/{charge_id}/cancel", response_model=LibraryChargeOut, summary="Cancel a charge made in error")
def cancel_charge(
    org_id: UUID,
    charge_id: UUID,
    body: LibraryChargeCancel,
    auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    """Cancel what is still owed on a charge made in error. Refused once
    any of it has been paid: waive the rest instead."""
    charge = _get(db, org_id, charge_id, lock=True)
    try:
        library_fines.cancel(db, org_id, charge, reason=body.reason, user_id=auth.user_id, now=_now())
    except library_fines.FineRefused as exc:
        raise _refused(exc) from None
    db.commit()
    db.expire_all()
    return _many(db, org_id, [_get(db, org_id, charge_id)])[0]


def _batch_out(
    db: Session, org_id: UUID, patron_id: UUID, kind: str, actions: list[LibraryChargeAction],
    *, amount: Decimal | None = None,
) -> dict:
    """The batch ``actions`` were, and the charges they were on. ``amount``:
    the batch's, when not all its actions added up (a set-off's two sides)."""
    db.expire_all()
    ids = [a.charge_id for a in actions]
    charges = (
        db.query(LibraryCharge).filter(LibraryCharge.organization_id == org_id, LibraryCharge.charge_id.in_(ids))
        .options(*_loads()).order_by(LibraryCharge.created_at, LibraryCharge.charge_id).all()
    )
    return {
        "batch_id": str(actions[0].batch_id),
        "kind": kind,
        "amount": _amount(amount if amount is not None else sum((a.amount for a in actions), library_fines.ZERO)),
        "currency": library_fines.terms(db, org_id).currency,
        "charges": _many(db, org_id, charges),
        "balance": _amount(library_fines.balance(db, org_id, patron_id)),
        "refund_due": _amount(library_fines.refund_due(db, org_id, patron_id)),
    }


@router.post(_BASE + "/pay", status_code=201, response_model=LibraryChargeBatchOut, summary="Take a payment")
def pay(org_id: UUID, body: LibraryChargePay, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    """A payment towards a patron's charges (those chosen, or all they
    owe), oldest first. Never more than is owed on them: give change."""
    patron = _patron(db, org_id, body.patron_id)
    try:
        actions = library_fines.pay(
            db, org_id, patron.patron_id, amount=body.amount, method=body.method, reference=body.reference,
            note=body.note, charge_ids=_charge_ids(body.charge_ids), user_id=auth.user_id, now=_now(),
        )
    except library_fines.FineRefused as exc:
        raise _refused(exc) from None
    db.commit()
    return _batch_out(db, org_id, patron.patron_id, "payment", actions)


@router.post(_BASE + "/waive", status_code=201, response_model=LibraryChargeBatchOut, summary="Waive charges")
def waive(org_id: UUID, body: LibraryChargeWaive, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    """Forgive some or all (no amount) of a patron's charges (those chosen,
    or all they owe), oldest first, saying why."""
    patron = _patron(db, org_id, body.patron_id)
    try:
        actions = library_fines.waive(
            db, org_id, patron.patron_id, amount=body.amount, reason=body.reason,
            charge_ids=_charge_ids(body.charge_ids), user_id=auth.user_id, now=_now(),
        )
    except library_fines.FineRefused as exc:
        raise _refused(exc) from None
    db.commit()
    return _batch_out(db, org_id, patron.patron_id, "waiver", actions)


@router.post(_BASE + "/refund", status_code=201, response_model=LibraryChargeBatchOut, summary="Give money back")
def refund(org_id: UUID, body: LibraryChargeRefund, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    """Give back some or all (no amount) of what is owed back to a patron
    on their charges (those chosen, or all), oldest first, saying how."""
    patron = _patron(db, org_id, body.patron_id)
    try:
        actions = library_fines.refund(
            db, org_id, patron.patron_id, amount=body.amount, method=body.method, reference=body.reference,
            note=body.note, charge_ids=_charge_ids(body.charge_ids), user_id=auth.user_id, now=_now(),
        )
    except library_fines.FineRefused as exc:
        raise _refused(exc) from None
    db.commit()
    return _batch_out(db, org_id, patron.patron_id, "refund", actions)


@router.post(_BASE + "/set-off", status_code=201, response_model=LibraryChargeBatchOut, summary="Put money owed back towards what is owed")
def set_off(org_id: UUID, body: LibraryChargeSetOff, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    """Put some or all (no amount: as much as can be) of what the library
    owes a patron back towards what they owe (the charges chosen, or all),
    oldest first on each side. No money changes hands: a refund and a
    payment by set-off, one batch."""
    patron = _patron(db, org_id, body.patron_id)
    try:
        refunds, payments = library_fines.set_off(
            db, org_id, patron.patron_id, amount=body.amount, note=body.note,
            charge_ids=_charge_ids(body.charge_ids), user_id=auth.user_id, now=_now(),
        )
    except library_fines.FineRefused as exc:
        raise _refused(exc) from None
    db.commit()
    return _batch_out(
        db, org_id, patron.patron_id, "set_off", refunds + payments,
        amount=sum((a.amount for a in payments), library_fines.ZERO),
    )


@router.get(_BASE + "/transactions", response_model=LibraryTransactionListResponse, summary="Payments, waivers, cancellations and refunds")
def list_transactions(
    org_id: UUID,
    start: date | None = Query(None, description="First day, in the library's time zone (default: today)"),
    end: date | None = Query(None, description="Last day (default: the first)"),
    kind: Literal["payment", "waiver", "cancellation", "found", "refund"] | None = Query(None),
    method: ActionMethod | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """What came in, was let go and went out between two days, newest
    first, with totals: payments and refunds by method, for counting the
    till, waivers, cancellations, lost copies that came back, money owed
    back put towards what was owed, and what was charged in those days.
    Payments and refunds are money that changed hands, so set-offs are
    counted on their own."""
    today = library_time.today(db, org_id)
    start = start or today
    end = end or start
    if end < start:
        raise HTTPException(status_code=422, detail="The last day is before the first")
    if (end - start).days >= MAX_REPORT_DAYS:
        raise HTTPException(status_code=422, detail=f"Choose at most {MAX_REPORT_DAYS} days")
    since, until = library_fines.local_day_bounds(start, end, library_time.zone(db, org_id))
    in_range = (
        LibraryChargeAction.organization_id == org_id,
        LibraryChargeAction.created_at >= since,
        LibraryChargeAction.created_at < until,
    )
    query = db.query(LibraryChargeAction).filter(*in_range)
    if kind is not None:
        query = query.filter(LibraryChargeAction.kind == kind)
    if method is not None:
        query = query.filter(LibraryChargeAction.method == method)
    total = query.count()
    actions = (
        query.options(
            selectinload(LibraryChargeAction.charge).selectinload(LibraryCharge.patron)
            .selectinload(LibraryPatron.blocks),
        )
        .order_by(LibraryChargeAction.created_at.desc(), LibraryChargeAction.action_id)
        .offset(offset).limit(limit).all()
    )
    names = _names(db, [a.created_by_id for a in actions])
    items = []
    for a in actions:
        charge = a.charge
        items.append({
            **_action_out(a, names),
            "charge_id": str(charge.charge_id),
            "charge_kind": charge.kind,
            "charge_label": library_fines.KIND_LABELS.get(charge.kind, charge.kind),
            "charge_description": _description(charge),
            "title": charge.title,
            "patron": _patron_out(charge.patron, today),
        })

    # Totals over the whole range, whatever the filters page through.
    sums = dict(
        db.query(LibraryChargeAction.kind, func.sum(LibraryChargeAction.amount))
        .filter(*in_range, LibraryChargeAction.method.is_distinct_from(library_fines.SET_OFF))
        .group_by(LibraryChargeAction.kind).all()
    )
    def _by_method(kind: str) -> dict:
        return dict(
            db.query(LibraryChargeAction.method, func.sum(LibraryChargeAction.amount))
            .filter(*in_range, LibraryChargeAction.kind == kind).group_by(LibraryChargeAction.method).all()
        )

    by_method, refunds_by_method = _by_method("payment"), _by_method("refund")
    charged = db.query(func.coalesce(func.sum(LibraryCharge.amount), 0)).filter(
        LibraryCharge.organization_id == org_id, LibraryCharge.created_at >= since, LibraryCharge.created_at < until,
    ).scalar()
    zero = library_fines.ZERO
    out = {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "currency": library_fines.terms(db, org_id).currency,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "totals": {
            "payments": _amount(sums.get("payment", zero)),
            "waivers": _amount(sums.get("waiver", zero)),
            "cancellations": _amount(sums.get("cancellation", zero)),
            "found": _amount(sums.get("found", zero)),
            "refunds": _amount(sums.get("refund", zero)),
            "set_off": _amount(by_method.get(library_fines.SET_OFF, zero)),
            "by_method": {m: _amount(by_method.get(m, zero)) for m in library_fines.MONEY_METHODS},
            "refunds_by_method": {m: _amount(refunds_by_method.get(m, zero)) for m in library_fines.MONEY_METHODS},
            "charged": _amount(charged),
        },
    }
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(items), "charges", out)
