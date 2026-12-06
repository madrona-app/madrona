"""Library patrons (FastAPI): registering the people who use the library.

A patron is a researcher in the reading room now, and a borrower once
lending exists. Patrons are personal data, so their routes take their own
permissions, not the cataloguing ones, and require the Library app:

  list, get, see blocks          -> library.patrons.view
  register, change, renew, block,
  set, remove or unlock a PIN,
  load from a file, write to one -> library.patrons.edit
  delete                         -> library.patrons.delete

Patrons are not in the search index: staff find them here, by name, card
number or email. Each has an optional card number, unique in the library
whatever its case, and may have one of the library's patron categories
(routers/library_types.py). A registration runs from its start date to its
end date; a new one in a category with a registration period ends that many
months after it starts unless an end date is given, and renewing adds the
period again (services/library_patrons.py).

A block stops a patron placing requests or being handed anything while it is
in force: from its first day to its last, or until it is lifted. Its reason
is for staff; its message is what the patron is told. Lifting ends it at
once and keeps it as the patron's record; deleting it is for one put on by
mistake.

A PIN is what the patron types with their card number to sign in to the
public catalog or at a self-check machine (services/library_patron_pins.py).
Staff set one the patron chooses at the desk, remove it, or unlock it after
too many wrong ones; never see it. Setting or removing one signs the patron
out of the catalog.

Patrons may be loaded from a CSV file, matched by card number, after a
preview of what loading it would do (services/library_patron_load.py), and
written to one in the same columns. Writing every patron's details at once
takes the permission to change them, not only to see them.

Routes (all under /api/organizations/{org_id}/library):
  GET/POST          /patrons
  POST              /patrons/load      multipart: file, dry_run (default true), existing (update or skip)
  GET               /patrons/export    CSV, the patrons the list's filters find
  GET/PATCH/DELETE  /patrons/{patron_id}
  POST              /patrons/{patron_id}/renew
  PUT/DELETE        /patrons/{patron_id}/pin
  POST              /patrons/{patron_id}/pin/unlock
  DELETE            /patrons/{patron_id}/sign-in-service   unlink their account at the sign-in service
  GET/POST          /patrons/{patron_id}/blocks
  PATCH/DELETE      /patrons/{patron_id}/blocks/{block_id}
  POST              /patrons/{patron_id}/blocks/{block_id}/lift
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryPatronBlockCreate,
    LibraryPatronBlockLift,
    LibraryPatronBlockListResponse,
    LibraryPatronBlockOut,
    LibraryPatronBlockUpdate,
    LibraryPatronCreate,
    LibraryPatronListResponse,
    LibraryPatronLoadOut,
    LibraryPatronOut,
    LibraryPatronPinSet,
    LibraryPatronUpdate,
)
from app.models import LibraryPatron, LibraryPatronBlock, LibraryPatronCategory, User
from app.permissions import Permission
from app.services import (
    library_csv,
    library_fines,
    library_holds,
    library_loans,
    library_patron_load,
    library_patron_oidc,
    library_patron_pins,
    library_patron_sessions,
    library_patrons,
    library_reads,
    library_requests,
    library_sharing,
    library_time,
)
from app.services.api_security import escape_ilike
from app.services.validation_utils import parse_uuid_or_raise

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/patrons"
_APP = "library"
_CARD_TAKEN = "Another patron in this library already has that card number"


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _summary(patron: LibraryPatron, today: date) -> dict:
    category = patron.category
    return {
        "patron_id": str(patron.patron_id),
        "card_number": patron.card_number,
        "family_name": patron.family_name,
        "given_names": patron.given_names,
        "display_name": library_patrons.display_name(patron),
        "email": patron.email,
        "category_id": str(patron.category_id) if patron.category_id else None,
        "category_name": category.name if category else None,
        "registered_on": _iso(patron.registered_on),
        "expires_on": _iso(patron.expires_on),
        "status": library_patrons.status(patron, today),
        "blocked": library_patrons.block_in_force(patron, today) is not None,
    }


def _full(patron: LibraryPatron, today: date) -> dict:
    category = patron.category
    return {
        **_summary(patron, today),
        "phone": patron.phone,
        "address": patron.address,
        "affiliation": patron.affiliation,
        "research_topic": patron.research_topic,
        "identity_checked_on": _iso(patron.identity_checked_on),
        "rules_accepted_on": _iso(patron.rules_accepted_on),
        "notes": patron.notes,
        "category_registration_months": category.registration_months if category else None,
        "pin_set": patron.pin_hash is not None,
        "pin_set_at": _iso(patron.pin_set_at),
        "pin_locked_until": _iso(library_patron_pins.locked_until(patron, datetime.now(timezone.utc))),
        "sign_in_service": _identity_out(patron),
        "created_at": _iso(patron.created_at),
        "updated_at": _iso(patron.updated_at),
    }


def _identity_out(patron: LibraryPatron) -> dict | None:
    from sqlalchemy.orm import object_session

    db = object_session(patron)
    identity = library_patron_oidc.identity_of(db, patron) if db is not None else None
    if identity is None:
        return None
    return {"issuer": identity.issuer, "linked_at": _iso(identity.linked_at), "last_used_at": _iso(identity.last_used_at)}


def _get(db: Session, org_id: UUID, patron_id: UUID) -> LibraryPatron:
    patron = (
        db.query(LibraryPatron)
        .options(selectinload(LibraryPatron.category), selectinload(LibraryPatron.blocks))
        .filter(LibraryPatron.patron_id == patron_id, LibraryPatron.organization_id == org_id)
        .first()
    )
    if patron is None:
        raise HTTPException(status_code=404, detail="Patron not found")
    return patron


def _category(db: Session, org_id: UUID, value: str | None) -> LibraryPatronCategory | None:
    """A patron's category must be this library's."""
    if not value:
        return None
    category_id = parse_uuid_or_raise(value, "category_id")
    category = db.query(LibraryPatronCategory).filter(
        LibraryPatronCategory.patron_category_id == category_id,
        LibraryPatronCategory.organization_id == org_id,
    ).first()
    if category is None:
        raise HTTPException(status_code=400, detail="Patron category not found")
    return category


def _check_card(db: Session, org_id: UUID, card_number: str | None, own_id: UUID | None = None) -> None:
    """Card numbers are unique in a library whatever their case. Said here so
    the refusal is plain; the database holds it too."""
    if not card_number:
        return
    query = db.query(LibraryPatron.patron_id).filter(
        LibraryPatron.organization_id == org_id,
        func.lower(LibraryPatron.card_number) == card_number.lower(),
    )
    if own_id is not None:
        query = query.filter(LibraryPatron.patron_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_CARD_TAKEN)


def _check_dates(patron: LibraryPatron) -> None:
    if patron.expires_on is not None and patron.expires_on < patron.registered_on:
        raise HTTPException(status_code=422, detail="The registration cannot end before it starts")


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _CARD_TAKEN) from None


def _touch(patron: LibraryPatron, auth: AuthContext) -> None:
    patron.updated_by_id = auth.user_id
    patron.updated_at = datetime.now(timezone.utc)


@router.get(_BASE, response_model=LibraryPatronListResponse, summary="List patrons")
def list_patrons(
    org_id: UUID,
    q: str | None = Query(None, max_length=200, description="Name, card number or email"),
    category_id: UUID | None = Query(None),
    status: Literal["current", "expired", "blocked"] | None = Query(
        None, description="current or expired registration, or a block in force today",
    ),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_VIEW)),
    db: Session = Depends(get_db),
):
    """Patrons by name. ``q`` finds a name in either order ("Jane Smith",
    "Smith, Jane"), part of a card number or an email address."""
    today = library_time.today(db, org_id)
    query = _filtered(db, org_id, q, category_id, status, today)
    total = query.count()
    patrons = _by_name(query).offset(offset).limit(limit).all()
    out = {"items": [_summary(p, today) for p in patrons], "total": total, "limit": limit, "offset": offset}
    return library_reads.shown(db, org_id, auth.user_id, [p.patron_id for p in patrons], "list", out)


def _filtered(db: Session, org_id: UUID, q: str | None, category_id: UUID | None, status: str | None, today: date):
    """The library's patrons the list's filters find."""
    query = db.query(LibraryPatron).filter(LibraryPatron.organization_id == org_id)
    if q and q.strip():
        term = f"%{escape_ilike(q.strip())}%"
        query = query.filter(or_(
            func.concat_ws(" ", LibraryPatron.given_names, LibraryPatron.family_name).ilike(term, escape="\\"),
            func.concat_ws(" ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
            func.concat_ws(", ", LibraryPatron.family_name, LibraryPatron.given_names).ilike(term, escape="\\"),
            LibraryPatron.card_number.ilike(term, escape="\\"),
            LibraryPatron.email.ilike(term, escape="\\"),
        ))
    if category_id is not None:
        query = query.filter(LibraryPatron.category_id == category_id)
    if status == "expired":
        query = query.filter(LibraryPatron.expires_on < today)
    elif status == "current":
        query = query.filter(or_(LibraryPatron.expires_on.is_(None), LibraryPatron.expires_on >= today))
    elif status == "blocked":
        query = query.filter(LibraryPatron.patron_id.in_(
            db.query(LibraryPatronBlock.patron_id).filter(
                LibraryPatronBlock.organization_id == org_id, library_patrons.in_force_clause(today),
            )
        ))
    return query


def _by_name(query):
    return query.options(selectinload(LibraryPatron.category), selectinload(LibraryPatron.blocks)).order_by(
        func.lower(LibraryPatron.family_name),
        func.lower(func.coalesce(LibraryPatron.given_names, "")),
        LibraryPatron.patron_id,
    )


@router.get(_BASE + "/export", summary="Write patrons to a CSV file")
def export_patrons(
    org_id: UUID,
    q: str | None = Query(None, max_length=200, description="Name, card number or email"),
    category_id: UUID | None = Query(None),
    status: Literal["current", "expired", "blocked"] | None = Query(None),
    for_recipient: UUID | None = Query(None, description="Made for this organization: only the patrons who "
                                                          "consent to it"),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """The patrons the list's filters find (all of them, without), by name, as
    a CSV file in the columns the loader reads, so it can be changed and
    loaded back. In UTF-8 with a byte-order mark, which spreadsheets need to
    read it as UTF-8.

    Each download is logged (services/library_sharing.py). One made for
    another organization (``for_recipient``) holds only the patrons who
    consent to their data going to it, and is logged for each of them. Who
    downloaded it is in each patron's log of staff shown their details
    (services/library_reads.py)."""
    today = library_time.today(db, org_id)
    query = _filtered(db, org_id, q, category_id, status, today)
    recipient = None
    if for_recipient is not None:
        recipient = library_sharing.recipient(db, org_id, for_recipient)
        if recipient is None:
            raise HTTPException(status_code=422, detail="That organization isn't on the library's list")
        if not recipient.is_active:
            raise HTTPException(status_code=422, detail=f"Nothing goes to {recipient.name} now")
        query = query.filter(library_sharing.consented_clause(recipient.recipient_id))
    patrons = _by_name(query).all()
    content = library_csv.BOM + library_patron_load.write(patrons)
    library_sharing.log_export(
        db, org_id, what="Patrons file (CSV)", user_id=auth.user_id, now=library_time.now(), patrons=len(patrons),
        recipient_id=recipient.recipient_id if recipient is not None else None,
        patron_ids=[p.patron_id for p in patrons],
    )
    library_reads.shown(db, org_id, auth.user_id, [p.patron_id for p in patrons], "list", None)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="patrons-{today.isoformat()}.csv"'},
    )


@router.post(_BASE + "/load", response_model=LibraryPatronLoadOut, summary="Load patrons from a file (preview first)")
async def load_patrons(
    org_id: UUID,
    file: UploadFile = File(...),
    dry_run: bool = Form(True),
    existing: Literal["update", "skip"] = Form("update"),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Preview (dry_run, the default) or load a CSV file of patrons, matched by
    card number: new ones registered; those already patrons changed by the
    cells filled in (``existing`` update) or left alone (skip). If any row is
    wrong nothing is loaded; the preview lists every problem by line."""
    data = await file.read(library_patron_load.MAX_BYTES + 1)
    try:
        plan = library_patron_load.plan(db, org_id, data, existing=existing)
        if dry_run:
            return {"dry_run": True, **plan.out()}
        library_patron_load.load(db, org_id, plan, auth.user_id)
    except library_patron_load.LoadRefused as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _commit(db)
    return {"dry_run": False, **plan.out()}


@router.post(_BASE, status_code=201, response_model=LibraryPatronOut, summary="Register patron")
def create_patron(
    org_id: UUID,
    body: LibraryPatronCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Register a patron. Unless an end date is given, a registration in a
    category with a registration period ends that many months after it starts."""
    values = body.model_dump(exclude={"category_id"})
    category = _category(db, org_id, body.category_id)
    _check_card(db, org_id, values["card_number"])
    values["registered_on"] = values["registered_on"] or library_time.today(db, org_id)
    if "expires_on" not in body.model_fields_set and category is not None and category.registration_months:
        values["expires_on"] = library_patrons.add_months(values["registered_on"], category.registration_months)
    patron = LibraryPatron(
        organization_id=org_id,
        category_id=category.patron_category_id if category else None,
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
        **values,
    )
    _check_dates(patron)
    db.add(patron)
    _commit(db)
    return _full(_get(db, org_id, patron.patron_id), library_time.today(db, org_id))


@router.get(_BASE + "/{patron_id}", response_model=LibraryPatronOut, summary="Get patron")
def get_patron(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_VIEW)),
    db: Session = Depends(get_db),
):
    out = _full(_get(db, org_id, patron_id), library_time.today(db, org_id))
    return library_reads.shown(db, org_id, auth.user_id, [patron_id], "record", out)


@router.patch(_BASE + "/{patron_id}", response_model=LibraryPatronOut, summary="Update patron")
def update_patron(
    org_id: UUID,
    patron_id: UUID,
    body: LibraryPatronUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Change a patron: only the fields sent. Changing the category does not
    change the end date; changing the email signs the patron out of the
    public catalog."""
    patron = _get(db, org_id, patron_id)
    changes = body.model_dump(exclude_unset=True)
    for required, label in (("family_name", "Family name"), ("registered_on", "Registered on")):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{label} is required")
    if "category_id" in changes:
        category = _category(db, org_id, changes.pop("category_id"))
        patron.category_id = category.patron_category_id if category else None
    if "card_number" in changes:
        _check_card(db, org_id, changes["card_number"], own_id=patron_id)
    # A new address: sessions in the public catalog, signed in through the old
    # one, end (services/library_patron_sessions.py).
    if "email" in changes and (changes["email"] or "").lower() != (patron.email or "").lower():
        library_patron_sessions.end_sessions(patron)
    for key, value in changes.items():
        setattr(patron, key, value)
    _check_dates(patron)
    _touch(patron, auth)
    _commit(db)
    db.expire_all()
    return _full(_get(db, org_id, patron_id), library_time.today(db, org_id))


@router.post(_BASE + "/{patron_id}/renew", response_model=LibraryPatronOut, summary="Renew patron registration")
def renew_patron(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Add the patron's category's registration period to the end date, or
    to today if that has passed."""
    patron = _get(db, org_id, patron_id)
    if patron.expires_on is None:
        raise HTTPException(status_code=409, detail="This registration does not end, so there is nothing to renew")
    category = patron.category
    if category is None or not category.registration_months:
        raise HTTPException(
            status_code=409,
            detail=(
                "The patron's category has no registration period. Give the category one, "
                "or change the end date by hand."
                if category is not None
                else "The patron has no category to renew by. Give them one, or change the end date by hand."
            ),
        )
    patron.expires_on = library_patrons.renewed_until(patron, category.registration_months, library_time.today(db, org_id))
    _touch(patron, auth)
    _commit(db)
    db.expire_all()
    return _full(_get(db, org_id, patron_id), library_time.today(db, org_id))


@router.put(_BASE + "/{patron_id}/pin", response_model=LibraryPatronOut, summary="Set a patron's PIN")
def set_patron_pin(
    org_id: UUID,
    patron_id: UUID,
    body: LibraryPatronPinSet,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Give the patron the PIN they chose, in place of any they had. It
    unlocks the PIN, and signs them out of the public catalog."""
    patron = _get(db, org_id, patron_id)
    problem = library_patron_pins.pin_problem(body.pin)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    library_patron_pins.set_pin(patron, body.pin, datetime.now(timezone.utc))
    _touch(patron, auth)
    _commit(db)
    db.expire_all()
    return _full(_get(db, org_id, patron_id), library_time.today(db, org_id))


@router.delete(_BASE + "/{patron_id}/pin", response_model=LibraryPatronOut, summary="Remove a patron's PIN")
def remove_patron_pin(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Take the patron's PIN away, and sign them out of the public catalog.
    Until they have another, they sign in there by link only."""
    patron = _get(db, org_id, patron_id)
    if patron.pin_hash is None:
        raise HTTPException(status_code=409, detail="This patron has no PIN")
    library_patron_pins.clear_pin(patron)
    _touch(patron, auth)
    _commit(db)
    db.expire_all()
    return _full(_get(db, org_id, patron_id), library_time.today(db, org_id))


@router.post(_BASE + "/{patron_id}/pin/unlock", response_model=LibraryPatronOut, summary="Unlock a patron's PIN")
def unlock_patron_pin(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Let the patron try their PIN again now, after too many wrong ones."""
    patron = _get(db, org_id, patron_id)
    library_patron_pins.unlock(patron)
    _commit(db)
    db.expire_all()
    return _full(_get(db, org_id, patron_id), library_time.today(db, org_id))


@router.delete(_BASE + "/{patron_id}/sign-in-service", response_model=LibraryPatronOut,
               summary="Unlink a patron's account at the sign-in service")
def unlink_patron_sign_in_service(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Their account at the library's sign-in service no longer signs them
    in (a lost or shared account, say), and their catalog sessions end.
    They can link it, or another, again once signed in another way."""
    patron = _get(db, org_id, patron_id)
    identity = library_patron_oidc.identity_of(db, patron)
    if identity is not None:
        db.delete(identity)
        library_patron_sessions.end_sessions(patron)
        _touch(patron, auth)
        _commit(db)
        logger.info("Library patron %s in org %s unlinked from the sign-in service by user %s",
                    patron_id, org_id, auth.user_id)
        db.expire_all()
    return _full(_get(db, org_id, patron_id), library_time.today(db, org_id))


@router.delete(_BASE + "/{patron_id}", response_model=MessageResponse, summary="Delete patron")
def delete_patron(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_DELETE)),
    db: Session = Depends(get_db),
):
    """Delete a patron and everything kept about them. Their history keeps
    only that they were registered and changed, by whom and when, and their
    past reading-room requests stay, without them, for the statistics. A
    patron with open requests or holds, or copies on loan, is not deleted
    until those are closed, nor one who owes the library anything until it
    is paid or waived, nor one the library owes money back until it is
    given back. Their past charges stay, without them, in the ledger."""
    patron = _get(db, org_id, patron_id)
    open_requests = library_requests.open_requests_of(db, org_id, patron_id)
    if open_requests:
        raise HTTPException(status_code=409, detail=(
            f"This patron has {open_requests} open request{'s' if open_requests != 1 else ''}; "
            "finish or cancel them first"
        ))
    open_loans = library_loans.open_loans_of(db, org_id, patron_id)
    if open_loans:
        copies = "copy" if open_loans == 1 else "copies"
        raise HTTPException(status_code=409, detail=f"This patron has {open_loans} {copies} on loan; check them in first")
    open_holds = library_holds.open_holds_of(db, org_id, patron_id)
    if open_holds:
        raise HTTPException(status_code=409, detail=(
            f"This patron has {open_holds} open hold{'s' if open_holds != 1 else ''}; cancel them first"
        ))
    owed = library_fines.balance(db, org_id, patron_id)
    if owed > 0:
        currency = library_fines.terms(db, org_id).currency
        raise HTTPException(status_code=409, detail=(
            f"This patron owes {library_fines.format_money(owed, currency)}; it must be paid or waived first"
        ))
    owed_back = library_fines.refund_due(db, org_id, patron_id)
    if owed_back > 0:
        currency = library_fines.terms(db, org_id).currency
        raise HTTPException(status_code=409, detail=(
            f"The library owes this patron {library_fines.format_money(owed_back, currency)} back; "
            "give it back first"
        ))
    db.delete(patron)
    db.commit()
    return {"message": "Patron deleted"}


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------

_BLOCKS = _BASE + "/{patron_id}/blocks"


def _block_out(block: LibraryPatronBlock, names: dict, today: date) -> dict:
    return {
        "block_id": str(block.block_id),
        "patron_id": str(block.patron_id),
        "reason": block.reason,
        "message": block.message,
        "starts_on": block.starts_on.isoformat(),
        "ends_on": _iso(block.ends_on),
        "state": library_patrons.block_state(block, today),
        "lifted_at": _iso(block.lifted_at),
        "lifted_by": names.get(block.lifted_by_id),
        "lift_reason": block.lift_reason,
        "created_at": _iso(block.created_at),
        "created_by": names.get(block.created_by_id),
        "updated_at": _iso(block.updated_at),
    }


def _blocks_out(db: Session, blocks: list[LibraryPatronBlock], today: date) -> list[dict]:
    """Newest first: those in force or to come, then the rest."""
    ids = {b.created_by_id for b in blocks} | {b.lifted_by_id for b in blocks}
    ids.discard(None)
    names = {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    } if ids else {}
    newest_first = sorted(blocks, key=lambda b: (b.starts_on, b.created_at), reverse=True)
    # A stable sort keeps newest first within each group.
    ordered = sorted(
        newest_first, key=lambda b: library_patrons.block_state(b, today) not in ("in_force", "upcoming"),
    )
    return [_block_out(b, names, today) for b in ordered]


def _get_block(db: Session, org_id: UUID, patron_id: UUID, block_id: UUID) -> LibraryPatronBlock:
    block = db.query(LibraryPatronBlock).filter(
        LibraryPatronBlock.block_id == block_id,
        LibraryPatronBlock.patron_id == patron_id,
        LibraryPatronBlock.organization_id == org_id,
    ).first()
    if block is None:
        raise HTTPException(status_code=404, detail="Block not found")
    return block


def _one_block(db: Session, org_id: UUID, patron_id: UUID, block_id: UUID) -> dict:
    db.expire_all()
    return _blocks_out(db, [_get_block(db, org_id, patron_id, block_id)], library_time.today(db, org_id))[0]


@router.get(_BLOCKS, response_model=LibraryPatronBlockListResponse, summary="List a patron's blocks")
def list_patron_blocks(
    org_id: UUID,
    patron_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_VIEW)),
    db: Session = Depends(get_db),
):
    """Every block the patron has: those in force or still to come first,
    then those that ended or were lifted, newest first in each."""
    patron = _get(db, org_id, patron_id)
    out = {"items": _blocks_out(db, list(patron.blocks), library_time.today(db, org_id))}
    return library_reads.shown(db, org_id, auth.user_id, [patron_id], "blocks", out)


@router.post(_BLOCKS, status_code=201, response_model=LibraryPatronBlockOut, summary="Block a patron")
def create_patron_block(
    org_id: UUID,
    patron_id: UUID,
    body: LibraryPatronBlockCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Block the patron from today, or from ``starts_on``, until ``ends_on``
    or until it is lifted. What they already have can still be taken back."""
    _get(db, org_id, patron_id)
    block = LibraryPatronBlock(
        organization_id=org_id,
        patron_id=patron_id,
        reason=body.reason,
        message=body.message,
        starts_on=body.starts_on or library_time.today(db, org_id),
        ends_on=body.ends_on,
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
    )
    if block.ends_on is not None and block.ends_on < block.starts_on:
        raise HTTPException(status_code=422, detail="The block cannot end before it starts")
    db.add(block)
    db.commit()
    return _one_block(db, org_id, patron_id, block.block_id)


@router.patch(_BLOCKS + "/{block_id}", response_model=LibraryPatronBlockOut, summary="Change a patron block")
def update_patron_block(
    org_id: UUID,
    patron_id: UUID,
    block_id: UUID,
    body: LibraryPatronBlockUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Change a block's reason, message or days: only the fields sent. A
    lifted block stays as it was lifted."""
    block = _get_block(db, org_id, patron_id, block_id)
    if block.lifted_at is not None:
        raise HTTPException(status_code=409, detail="This block was lifted, so it can't be changed")
    changes = body.model_dump(exclude_unset=True)
    for required, label in (("reason", "The reason"), ("starts_on", "The first day")):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"{label} is required")
    for key, value in changes.items():
        setattr(block, key, value)
    if block.ends_on is not None and block.ends_on < block.starts_on:
        raise HTTPException(status_code=422, detail="The block cannot end before it starts")
    block.updated_by_id = auth.user_id
    block.updated_at = datetime.now(timezone.utc)
    db.commit()
    return _one_block(db, org_id, patron_id, block_id)


@router.post(_BLOCKS + "/{block_id}/lift", response_model=LibraryPatronBlockOut, summary="Lift a patron block")
def lift_patron_block(
    org_id: UUID,
    patron_id: UUID,
    block_id: UUID,
    body: LibraryPatronBlockLift,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """End a block now, or call off one still to come. It stays as the
    patron's record, with who lifted it, when, and why."""
    block = _get_block(db, org_id, patron_id, block_id)
    state = library_patrons.block_state(block, library_time.today(db, org_id))
    if state == "lifted":
        raise HTTPException(status_code=409, detail="This block was lifted already")
    if state == "ended":
        raise HTTPException(
            status_code=409, detail=f"This block ended on {block.ends_on.isoformat()}; there is nothing to lift",
        )
    now = datetime.now(timezone.utc)
    block.lifted_at = now
    block.lifted_by_id = auth.user_id
    block.lift_reason = body.reason
    block.updated_by_id = auth.user_id
    block.updated_at = now
    db.commit()
    return _one_block(db, org_id, patron_id, block_id)


@router.delete(_BLOCKS + "/{block_id}", response_model=MessageResponse, summary="Delete a patron block")
def delete_patron_block(
    org_id: UUID,
    patron_id: UUID,
    block_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)),
    db: Session = Depends(get_db),
):
    """Delete a block put on by mistake. Lift a block that was meant, so the
    patron's record keeps it. Their history keeps only that a block was
    added and removed, by whom and when."""
    db.delete(_get_block(db, org_id, patron_id, block_id))
    db.commit()
    return {"message": "Block deleted"}
