"""Loan policies, fine policies and circulation rules (FastAPI): how the
library lends.

A loan policy says how a copy may be lent: for how long, how often it can
be renewed, how many a patron may have at once, or that copies under it are
for use in the library only. Circulation rules choose a policy by shelving
location, patron category, loan type and material type, the most specific
rule winning (services/library_circulation_rules.py). With no rule, nothing
is lent. A loan policy may name a fine policy: what loans under it are fined
while overdue (services/library_fines.py), and charged when declared lost
(services/library_lost.py).

Every route requires the Library app:

  see policies and rules, test a rule  -> library.circulation.view
  change policies and rules            -> library.circulation.manage

Routes (all under /api/organizations/{org_id}/library):
  GET/POST          /loan-policies
  GET/PATCH/DELETE  /loan-policies/{loan_policy_id}
  GET/POST          /fine-policies
  GET/PATCH/DELETE  /fine-policies/{fine_policy_id}
  GET/POST          /circulation-rules
  GET               /circulation-rules/match   which rule applies to a copy for a patron
  PATCH/DELETE      /circulation-rules/{rule_id}
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryCirculationMatchOut,
    LibraryCirculationRuleCreate,
    LibraryCirculationRuleListResponse,
    LibraryCirculationRuleOut,
    LibraryCirculationRuleUpdate,
    LibraryFinePolicyCreate,
    LibraryFinePolicyListResponse,
    LibraryFinePolicyOut,
    LibraryFinePolicyUpdate,
    LibraryLoanPolicyCreate,
    LibraryLoanPolicyListResponse,
    LibraryLoanPolicyOut,
    LibraryLoanPolicyUpdate,
)
from app.models import (
    BibHolding,
    BibItem,
    LibraryCirculationRule,
    LibraryFinePolicy,
    LibraryLoanPolicy,
    LibraryLoanType,
    LibraryMaterialType,
    LibraryPatron,
    LibraryPatronCategory,
    ShelvingLocation,
)
from app.permissions import Permission
from app.services import library_circulation_rules as rules_service
from app.services import (
    library_calendar,
    library_fines,
    library_holdings,
    library_items,
    library_patrons,
    library_reads,
    library_time,
)
from app.services.library_locations import location_paths
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library"
_APP = "library"
_POLICY_TAKEN = "Another loan policy in this library already has that name"
_FINE_TAKEN = "Another fine policy in this library already has that name"
_RULE_TAKEN = "A rule for exactly that location, patron category, loan type and material type exists already"

_VIEW = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)
_MANAGE = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _commit(db: Session, taken: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, taken) from None


# =============================================================================
# Loan policies
# =============================================================================


def _rule_counts(db: Session, org_id: UUID) -> dict:
    return dict(
        db.query(LibraryCirculationRule.loan_policy_id, func.count())
        .filter(LibraryCirculationRule.organization_id == org_id)
        .group_by(LibraryCirculationRule.loan_policy_id).all()
    )


def _policy_out(p: LibraryLoanPolicy, counts: dict) -> dict:
    return {
        "loan_policy_id": str(p.loan_policy_id),
        "name": p.name,
        "description": p.description,
        "loanable": p.loanable,
        "loan_period": p.loan_period,
        "loan_period_unit": p.loan_period_unit,
        "max_renewals": p.max_renewals,
        "max_loans": p.max_loans,
        "closed_day_due": p.closed_day_due,
        "holds_allowed": p.holds_allowed,
        "fine_policy": {"id": str(p.fine_policy.fine_policy_id), "name": p.fine_policy.name}
        if p.fine_policy is not None else None,
        "rule_count": counts.get(p.loan_policy_id, 0),
        "created_at": _iso(p.created_at),
        "updated_at": _iso(p.updated_at),
    }


def _get_policy(db: Session, org_id: UUID, policy_id: UUID) -> LibraryLoanPolicy:
    p = db.query(LibraryLoanPolicy).filter(
        LibraryLoanPolicy.loan_policy_id == policy_id, LibraryLoanPolicy.organization_id == org_id,
    ).first()
    if p is None:
        raise HTTPException(status_code=404, detail="Loan policy not found")
    return p


def _check_policy_name(db: Session, org_id: UUID, name: str, own_id: UUID | None = None) -> None:
    query = db.query(LibraryLoanPolicy.loan_policy_id).filter(
        LibraryLoanPolicy.organization_id == org_id, func.lower(LibraryLoanPolicy.name) == name.lower(),
    )
    if own_id is not None:
        query = query.filter(LibraryLoanPolicy.loan_policy_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_POLICY_TAKEN)


def _check_fine_policy(db: Session, org_id: UUID, fine_policy_id: str | None) -> UUID | None:
    if fine_policy_id is None:
        return None
    found = db.query(LibraryFinePolicy.fine_policy_id).filter(
        LibraryFinePolicy.fine_policy_id == parse_uuid_or_raise(fine_policy_id, "fine_policy_id"),
        LibraryFinePolicy.organization_id == org_id,
    ).scalar()
    if found is None:
        raise HTTPException(status_code=422, detail="Fine policy not found")
    return found


def _settle_period(p: LibraryLoanPolicy) -> None:
    """A loanable policy says how long; one that is not, says nothing of loans."""
    if p.loanable:
        if p.loan_period is None or p.loan_period_unit is None:
            raise HTTPException(status_code=422, detail="Say how long a loan lasts: a number and hours, days, weeks or months")
    else:
        p.loan_period = None
        p.loan_period_unit = None
        p.max_renewals = 0
        p.max_loans = None


@router.get(_BASE + "/loan-policies", response_model=LibraryLoanPolicyListResponse, summary="List loan policies")
def list_loan_policies(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    policies = (
        db.query(LibraryLoanPolicy).filter(LibraryLoanPolicy.organization_id == org_id)
        .options(selectinload(LibraryLoanPolicy.fine_policy))
        .order_by(func.lower(LibraryLoanPolicy.name), LibraryLoanPolicy.loan_policy_id).all()
    )
    counts = _rule_counts(db, org_id)
    return {"items": [_policy_out(p, counts) for p in policies]}


@router.post(_BASE + "/loan-policies", status_code=201, response_model=LibraryLoanPolicyOut, summary="Add a loan policy")
def create_loan_policy(
    org_id: UUID, body: LibraryLoanPolicyCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    _check_policy_name(db, org_id, body.name)
    fields = body.model_dump()
    fields["fine_policy_id"] = _check_fine_policy(db, org_id, fields.get("fine_policy_id"))
    p = LibraryLoanPolicy(organization_id=org_id, created_by_id=auth.user_id, updated_by_id=auth.user_id, **fields)
    _settle_period(p)
    db.add(p)
    _commit(db, _POLICY_TAKEN)
    db.refresh(p)
    return _policy_out(p, {})


@router.get(_BASE + "/loan-policies/{loan_policy_id}", response_model=LibraryLoanPolicyOut, summary="Get a loan policy")
def get_loan_policy(org_id: UUID, loan_policy_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    return _policy_out(_get_policy(db, org_id, loan_policy_id), _rule_counts(db, org_id))


@router.patch(_BASE + "/loan-policies/{loan_policy_id}", response_model=LibraryLoanPolicyOut, summary="Change a loan policy")
def update_loan_policy(
    org_id: UUID,
    loan_policy_id: UUID,
    body: LibraryLoanPolicyUpdate,
    auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    """Change a policy: only the fields sent. The rules choosing it then lend
    by the new terms."""
    p = _get_policy(db, org_id, loan_policy_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("name", "loanable", "max_renewals", "closed_day_due", "holds_allowed"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{required.replace('_', ' ').capitalize()} is required")
    if "name" in changes:
        _check_policy_name(db, org_id, changes["name"], own_id=loan_policy_id)
    if "fine_policy_id" in changes:
        changes["fine_policy_id"] = _check_fine_policy(db, org_id, changes["fine_policy_id"])
    for key, value in changes.items():
        setattr(p, key, value)
    _settle_period(p)
    p.updated_by_id = auth.user_id
    p.updated_at = _now()
    _commit(db, _POLICY_TAKEN)
    db.refresh(p)
    return _policy_out(p, _rule_counts(db, org_id))


@router.delete(_BASE + "/loan-policies/{loan_policy_id}", response_model=MessageResponse, summary="Delete a loan policy")
def delete_loan_policy(org_id: UUID, loan_policy_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    """Refused while a rule chooses the policy."""
    p = _get_policy(db, org_id, loan_policy_id)
    used = _rule_counts(db, org_id).get(p.loan_policy_id, 0)
    if used:
        rules = f"{used} circulation rule{'s' if used != 1 else ''} choose{'s' if used == 1 else ''}"
        raise HTTPException(status_code=409, detail=f"{p.name} cannot be deleted: {rules} it. Change them first.")
    db.delete(p)
    _commit(db, f"{p.name} is in use; it cannot be deleted")
    return {"message": "Loan policy deleted"}


# =============================================================================
# Fine policies
# =============================================================================


def _naming_counts(db: Session, org_id: UUID) -> dict:
    """How many loan policies name each fine policy."""
    return dict(
        db.query(LibraryLoanPolicy.fine_policy_id, func.count())
        .filter(LibraryLoanPolicy.organization_id == org_id, LibraryLoanPolicy.fine_policy_id.isnot(None))
        .group_by(LibraryLoanPolicy.fine_policy_id).all()
    )


def _money_out(value) -> str | None:
    return str(library_fines.money(value)) if value is not None else None


def _fine_out(f: LibraryFinePolicy, counts: dict) -> dict:
    return {
        "fine_policy_id": str(f.fine_policy_id),
        "name": f.name,
        "description": f.description,
        "overdue_fine": _money_out(f.overdue_fine),
        "overdue_fine_unit": f.overdue_fine_unit,
        "grace_period": f.grace_period,
        "max_overdue_fine": _money_out(f.max_overdue_fine),
        "count_closed_days": f.count_closed_days,
        "charge_replacement_cost": f.charge_replacement_cost,
        "lost_item_fee": _money_out(f.lost_item_fee),
        "lost_processing_fee": _money_out(f.lost_processing_fee),
        "refund_lost_fee": f.refund_lost_fee,
        "refund_processing_fee": f.refund_processing_fee,
        "lost_refund_days": f.lost_refund_days,
        "lost_after_days": f.lost_after_days,
        "loan_policy_count": counts.get(f.fine_policy_id, 0),
        "created_at": _iso(f.created_at),
        "updated_at": _iso(f.updated_at),
    }


def _get_fine_policy(db: Session, org_id: UUID, fine_policy_id: UUID) -> LibraryFinePolicy:
    f = db.query(LibraryFinePolicy).filter(
        LibraryFinePolicy.fine_policy_id == fine_policy_id, LibraryFinePolicy.organization_id == org_id,
    ).first()
    if f is None:
        raise HTTPException(status_code=404, detail="Fine policy not found")
    return f


def _check_charges_something(f: LibraryFinePolicy) -> None:
    """A fine policy charges for being late or for a lost copy, or declares
    loans lost automatically."""
    if (f.overdue_fine is None and not f.charge_replacement_cost and f.lost_item_fee is None
            and f.lost_processing_fee is None and f.lost_after_days is None):
        raise HTTPException(
            status_code=422,
            detail=(
                "This policy would do nothing: give a fine for being late, say what a lost copy is charged, "
                "or when loans are counted as lost"
            ),
        )


def _check_fine_name(db: Session, org_id: UUID, name: str, own_id: UUID | None = None) -> None:
    query = db.query(LibraryFinePolicy.fine_policy_id).filter(
        LibraryFinePolicy.organization_id == org_id, func.lower(LibraryFinePolicy.name) == name.lower(),
    )
    if own_id is not None:
        query = query.filter(LibraryFinePolicy.fine_policy_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_FINE_TAKEN)


@router.get(_BASE + "/fine-policies", response_model=LibraryFinePolicyListResponse, summary="List fine policies")
def list_fine_policies(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    policies = (
        db.query(LibraryFinePolicy).filter(LibraryFinePolicy.organization_id == org_id)
        .order_by(func.lower(LibraryFinePolicy.name), LibraryFinePolicy.fine_policy_id).all()
    )
    counts = _naming_counts(db, org_id)
    return {"items": [_fine_out(f, counts) for f in policies], "currency": library_fines.terms(db, org_id).currency}


@router.post(_BASE + "/fine-policies", status_code=201, response_model=LibraryFinePolicyOut, summary="Add a fine policy")
def create_fine_policy(
    org_id: UUID, body: LibraryFinePolicyCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    _check_fine_name(db, org_id, body.name)
    f = LibraryFinePolicy(
        organization_id=org_id, created_by_id=auth.user_id, updated_by_id=auth.user_id, **body.model_dump(),
    )
    _check_charges_something(f)
    db.add(f)
    _commit(db, _FINE_TAKEN)
    return _fine_out(f, {})


@router.get(_BASE + "/fine-policies/{fine_policy_id}", response_model=LibraryFinePolicyOut, summary="Get a fine policy")
def get_fine_policy(org_id: UUID, fine_policy_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    return _fine_out(_get_fine_policy(db, org_id, fine_policy_id), _naming_counts(db, org_id))


@router.patch(_BASE + "/fine-policies/{fine_policy_id}", response_model=LibraryFinePolicyOut, summary="Change a fine policy")
def update_fine_policy(
    org_id: UUID,
    fine_policy_id: UUID,
    body: LibraryFinePolicyUpdate,
    auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    """Change a policy: only the fields sent; an empty maximum means no
    limit, an empty overdue fine none for being late. Charges already made
    keep their amounts; later ones follow the new terms, and so do refunds
    for copies that come back after."""
    f = _get_fine_policy(db, org_id, fine_policy_id)
    changes = body.model_dump(exclude_unset=True)
    for required in (
        "name", "overdue_fine_unit", "grace_period", "count_closed_days",
        "charge_replacement_cost", "refund_lost_fee", "refund_processing_fee",
    ):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{required.replace('_', ' ').capitalize()} is required")
    if "name" in changes:
        _check_fine_name(db, org_id, changes["name"], own_id=fine_policy_id)
    for key, value in changes.items():
        setattr(f, key, value)
    _check_charges_something(f)
    f.updated_by_id = auth.user_id
    f.updated_at = _now()
    _commit(db, _FINE_TAKEN)
    return _fine_out(f, _naming_counts(db, org_id))


@router.delete(_BASE + "/fine-policies/{fine_policy_id}", response_model=MessageResponse, summary="Delete a fine policy")
def delete_fine_policy(org_id: UUID, fine_policy_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    """Refused while a loan policy names it. Fines it charged stay."""
    f = _get_fine_policy(db, org_id, fine_policy_id)
    used = _naming_counts(db, org_id).get(f.fine_policy_id, 0)
    if used:
        named = f"{used} loan polic{'ies name' if used != 1 else 'y names'}"
        raise HTTPException(status_code=409, detail=f"{f.name} cannot be deleted: {named} it. Change them first.")
    db.delete(f)
    _commit(db, f"{f.name} is in use; it cannot be deleted")
    return {"message": "Fine policy deleted"}


# =============================================================================
# Circulation rules
# =============================================================================

_MATCHERS = (
    ("location_id", ShelvingLocation, ShelvingLocation.location_id, "Shelving location not found"),
    ("patron_category_id", LibraryPatronCategory, LibraryPatronCategory.patron_category_id, "Patron category not found"),
    ("loan_type_id", LibraryLoanType, LibraryLoanType.loan_type_id, "Loan type not found"),
    ("material_type_id", LibraryMaterialType, LibraryMaterialType.material_type_id, "Material type not found"),
    ("loan_policy_id", LibraryLoanPolicy, LibraryLoanPolicy.loan_policy_id, "Loan policy not found"),
)


class _Names:
    """The names a rule's ids stand for, read once per response."""

    def __init__(self, db: Session, org_id: UUID):
        paths = location_paths(db, org_id)
        self.locations = {k: v.path for k, v in paths.items()}
        self.depths = {k: v.depth for k, v in paths.items()}

        def names(model, key):
            return dict(db.query(key, model.name).filter(model.organization_id == org_id).all())

        self.categories = names(LibraryPatronCategory, LibraryPatronCategory.patron_category_id)
        self.loan_types = names(LibraryLoanType, LibraryLoanType.loan_type_id)
        self.material_types = names(LibraryMaterialType, LibraryMaterialType.material_type_id)
        self.policies = names(LibraryLoanPolicy, LibraryLoanPolicy.loan_policy_id)

    @staticmethod
    def named(value, table: dict) -> dict | None:
        return {"id": str(value), "name": table.get(value, "")} if value is not None else None


def _rule_out(r: LibraryCirculationRule, n: _Names) -> dict:
    return {
        "rule_id": str(r.rule_id),
        "location": n.named(r.location_id, n.locations),
        "patron_category": n.named(r.patron_category_id, n.categories),
        "loan_type": n.named(r.loan_type_id, n.loan_types),
        "material_type": n.named(r.material_type_id, n.material_types),
        "loan_policy": n.named(r.loan_policy_id, n.policies),
        "notes": r.notes,
        "created_at": _iso(r.created_at),
        "updated_at": _iso(r.updated_at),
    }


def _strength(r: LibraryCirculationRule, n: _Names) -> tuple:
    """How strongly a rule weighs, as matching does: the most named, then a
    loan type, a deeper location, a patron category, a material type."""
    named = sum(x is not None for x in (r.location_id, r.patron_category_id, r.loan_type_id, r.material_type_id))
    return (
        named,
        r.loan_type_id is not None,
        n.depths.get(r.location_id, -1) if r.location_id is not None else -1,
        r.patron_category_id is not None,
        r.material_type_id is not None,
    )


def _get_rule(db: Session, org_id: UUID, rule_id: UUID) -> LibraryCirculationRule:
    r = db.query(LibraryCirculationRule).filter(
        LibraryCirculationRule.rule_id == rule_id, LibraryCirculationRule.organization_id == org_id,
    ).first()
    if r is None:
        raise HTTPException(status_code=404, detail="Circulation rule not found")
    return r


def _check_refs(db: Session, org_id: UUID, values: dict) -> dict:
    """Each id a rule names must be this library's."""
    out = {}
    for field, model, key, missing in _MATCHERS:
        if field not in values:
            continue
        value = values[field]
        if value is None:
            out[field] = None
            continue
        ref = parse_uuid_or_raise(value, field)
        if db.query(key).filter(key == ref, model.organization_id == org_id).first() is None:
            raise HTTPException(status_code=400, detail=missing)
        out[field] = ref
    return out


def _check_unique_rule(db: Session, org_id: UUID, r: LibraryCirculationRule, own_id: UUID | None = None) -> None:
    R = LibraryCirculationRule
    query = db.query(R.rule_id).filter(R.organization_id == org_id)
    for column, value in (
        (R.location_id, r.location_id), (R.patron_category_id, r.patron_category_id),
        (R.loan_type_id, r.loan_type_id), (R.material_type_id, r.material_type_id),
    ):
        query = query.filter(column.is_(None) if value is None else column == value)
    if own_id is not None:
        query = query.filter(R.rule_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_RULE_TAKEN)


@router.get(_BASE + "/circulation-rules", response_model=LibraryCirculationRuleListResponse, summary="List circulation rules")
def list_circulation_rules(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    """Strongest first: the order rules are weighed in."""
    rules = db.query(LibraryCirculationRule).filter(LibraryCirculationRule.organization_id == org_id).all()
    n = _Names(db, org_id)
    ordered = sorted(
        rules,
        key=lambda r: (_strength(r, n), n.locations.get(r.location_id, ""), str(r.rule_id)),
        reverse=True,
    )
    return {"items": [_rule_out(r, n) for r in ordered]}


@router.post(_BASE + "/circulation-rules", status_code=201, response_model=LibraryCirculationRuleOut, summary="Add a circulation rule")
def create_circulation_rule(
    org_id: UUID, body: LibraryCirculationRuleCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    values = body.model_dump()
    refs = _check_refs(db, org_id, values)
    r = LibraryCirculationRule(
        organization_id=org_id, notes=values["notes"], created_by_id=auth.user_id, updated_by_id=auth.user_id, **refs,
    )
    _check_unique_rule(db, org_id, r)
    db.add(r)
    _commit(db, _RULE_TAKEN)
    return _rule_out(r, _Names(db, org_id))


@router.get(_BASE + "/circulation-rules/match", response_model=LibraryCirculationMatchOut, summary="Which rule applies")
def match_circulation_rule(
    org_id: UUID,
    item_id: UUID | None = Query(None),
    barcode: str | None = Query(None, max_length=100),
    patron_id: UUID | None = Query(None),
    card_number: str | None = Query(None, max_length=64),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """Which rule and policy would apply to lending a copy (by id or
    barcode) to a patron (by id or card number; none: a patron in no
    category), whether it can be lent, and when a loan made now would be
    due. Every matching rule is listed, strongest first."""
    if (item_id is None) == (not barcode):
        raise HTTPException(status_code=422, detail="Give the copy or its barcode")
    if patron_id is not None and card_number:
        raise HTTPException(status_code=422, detail="Give the patron or their card number, not both")
    items = db.query(BibItem).options(
        selectinload(BibItem.holding).selectinload(BibHolding.record),
        selectinload(BibItem.loan_type), selectinload(BibItem.temporary_loan_type),
    ).filter(BibItem.organization_id == org_id)
    item = (items.filter(BibItem.item_id == item_id) if item_id is not None else items.filter(BibItem.barcode == barcode.strip())).first()
    if item is None:
        raise HTTPException(status_code=404, detail="No copy in this library has that barcode" if barcode else "Copy not found")
    patron = None
    if patron_id is not None or card_number:
        patrons = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
        patron = (
            patrons.filter(LibraryPatron.patron_id == patron_id) if patron_id is not None
            else patrons.filter(func.lower(LibraryPatron.card_number) == card_number.strip().lower())
        ).first()
        if patron is None:
            raise HTTPException(status_code=404, detail="Patron not found" if patron_id else "No patron in this library has that card number")

    resolution = rules_service.resolve(db, org_id, item, patron)
    holding = item.holding
    loan_type = library_items.effective_loan_type(item)
    location_id = library_holdings.effective_location_id(item, holding)
    n = _Names(db, org_id)
    matched = rules_service.matching_rules(
        db, org_id, location_id=location_id,
        patron_category_id=patron.category_id if patron else None,
        loan_type_id=loan_type.loan_type_id if loan_type else None,
        material_type_id=item.material_type_id,
    )
    due = None
    if resolution.loanable:
        due = rules_service.due_at(
            resolution.policy, _now(), library_time.zone(db, org_id), library_calendar.load(db, org_id),
        ).isoformat()
    out = {
        "item_id": str(item.item_id),
        "barcode": item.barcode,
        "title": holding.record.title,
        "patron_id": str(patron.patron_id) if patron else None,
        "patron_name": library_patrons.display_name(patron) if patron else None,
        "location": n.named(location_id, n.locations),
        "patron_category": n.named(patron.category_id if patron else None, n.categories),
        "loan_type": n.named(loan_type.loan_type_id if loan_type else None, n.loan_types),
        "material_type": n.named(item.material_type_id, n.material_types),
        "rule": _rule_out(resolution.rule, n) if resolution.rule else None,
        "loan_policy": _policy_out(resolution.policy, _rule_counts(db, org_id)) if resolution.policy else None,
        "loanable": resolution.loanable,
        "reason": resolution.reason,
        "due_at": due,
        "also_matched": [_rule_out(r, n) for r in matched],
    }
    # Their name and category: from their record.
    return library_reads.shown(db, org_id, auth.user_id, [patron.patron_id] if patron else [], "record", out)


@router.patch(_BASE + "/circulation-rules/{rule_id}", response_model=LibraryCirculationRuleOut, summary="Change a circulation rule")
def update_circulation_rule(
    org_id: UUID,
    rule_id: UUID,
    body: LibraryCirculationRuleUpdate,
    auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    """Change a rule: only the fields sent; an empty matcher means any."""
    r = _get_rule(db, org_id, rule_id)
    changes = body.model_dump(exclude_unset=True)
    if "loan_policy_id" in changes and changes["loan_policy_id"] is None:
        raise HTTPException(status_code=422, detail="Choose the loan policy the rule applies")
    for key, value in _check_refs(db, org_id, changes).items():
        setattr(r, key, value)
    if "notes" in changes:
        r.notes = changes["notes"]
    _check_unique_rule(db, org_id, r, own_id=rule_id)
    r.updated_by_id = auth.user_id
    r.updated_at = _now()
    _commit(db, _RULE_TAKEN)
    return _rule_out(r, _Names(db, org_id))


@router.delete(_BASE + "/circulation-rules/{rule_id}", response_model=MessageResponse, summary="Delete a circulation rule")
def delete_circulation_rule(org_id: UUID, rule_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    db.delete(_get_rule(db, org_id, rule_id))
    db.commit()
    return {"message": "Circulation rule deleted"}
