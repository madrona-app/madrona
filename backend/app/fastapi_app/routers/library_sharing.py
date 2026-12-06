"""Patron data going to other organizations (FastAPI): the organizations it
may go to, patrons' consents, and the log of what went.

Under /api/organizations/{org_id}/library:

  GET     /recipients                                   library.patrons.view
  POST    /recipients                                   library.circulation.manage
  PATCH   /recipients/{id}                              library.circulation.manage
  DELETE  /recipients/{id}  (only if nothing names it)  library.circulation.manage
  GET     /patrons/{id}/sharing                         library.patrons.view
  POST    /patrons/{id}/consents                        library.patrons.edit
  POST    /patrons/{id}/consents/{cid}/withdraw         library.patrons.edit
  GET     /disclosures                                  library.patrons.view

What and why: services/library_sharing.py. A SIP2 account another
organization runs names its recipient (routers/library_self_check.py).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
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
    LibraryConsentGive,
    LibraryConsentWithdraw,
    LibraryDisclosureList,
    LibraryPatronSharing,
    LibraryRecipientCreate,
    LibraryRecipientList,
    LibraryRecipientOut,
    LibraryRecipientUpdate,
)
from app.models import (
    LibraryDataRecipient,
    LibraryDisclosure,
    LibraryPatron,
    LibraryPatronConsent,
    LibrarySelfCheckAccount,
    User,
)
from app.permissions import Permission
from app.services import library_patrons, library_reads, library_sharing, library_time
from app.services.library_sharing import METHOD_LABELS, SharingRefused

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library"
_VIEW = require_app_permission(_APP, Permission.LIBRARY_PATRONS_VIEW)
_EDIT = require_app_permission(_APP, Permission.LIBRARY_PATRONS_EDIT)
_MANAGE = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)
_NAME_TAKEN = "Another organization on the list has that name"
# The latest disclosures shown with a patron.
_PATRON_LOG = 50


def _names(db: Session, user_ids) -> dict:
    ids = {i for i in user_ids if i is not None}
    if not ids:
        return {}
    return {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    }


def _recipient(db: Session, org_id: UUID, recipient_id: UUID) -> LibraryDataRecipient:
    found = library_sharing.recipient(db, org_id, recipient_id)
    if found is None:
        raise HTTPException(status_code=404, detail="That organization isn't on the library's list")
    return found


def _recipients_out(db: Session, org_id: UUID, recipients: list[LibraryDataRecipient]) -> list[dict]:
    ids = [r.recipient_id for r in recipients]
    consenting = dict(
        db.query(LibraryPatronConsent.recipient_id, func.count())
        .filter(LibraryPatronConsent.organization_id == org_id, LibraryPatronConsent.recipient_id.in_(ids),
                LibraryPatronConsent.withdrawn_at.is_(None))
        .group_by(LibraryPatronConsent.recipient_id).all()
    ) if ids else {}
    accounts: dict = {}
    for recipient_id, name in (
        db.query(LibrarySelfCheckAccount.recipient_id, LibrarySelfCheckAccount.name)
        .filter(LibrarySelfCheckAccount.organization_id == org_id, LibrarySelfCheckAccount.recipient_id.in_(ids))
        .order_by(func.lower(LibrarySelfCheckAccount.name))
    ) if ids else ():
        accounts.setdefault(recipient_id, []).append(name)
    out = []
    for r in recipients:
        out.append({
            "recipient_id": str(r.recipient_id), "name": r.name, "purpose": r.purpose, "contact": r.contact,
            "is_active": r.is_active, "consenting": consenting.get(r.recipient_id, 0),
            "accounts": accounts.get(r.recipient_id, []), "in_use": library_sharing.in_use(db, r).any,
            "created_at": r.created_at, "updated_at": r.updated_at,
        })
    return out


def _check_name(db: Session, org_id: UUID, name: str, own_id: UUID | None = None) -> None:
    query = db.query(LibraryDataRecipient.recipient_id).filter(
        LibraryDataRecipient.organization_id == org_id, func.lower(LibraryDataRecipient.name) == name.lower(),
    )
    if own_id is not None:
        query = query.filter(LibraryDataRecipient.recipient_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_NAME_TAKEN)


@router.get(_BASE + "/recipients", response_model=LibraryRecipientList,
            summary="The organizations patron data may go to")
def list_recipients(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    recipients = db.query(LibraryDataRecipient).filter(
        LibraryDataRecipient.organization_id == org_id,
    ).order_by(LibraryDataRecipient.is_active.desc(), func.lower(LibraryDataRecipient.name)).all()
    return {"items": _recipients_out(db, org_id, recipients)}


@router.post(_BASE + "/recipients", status_code=201, response_model=LibraryRecipientOut,
             summary="Add an organization patron data may go to")
def create_recipient(
    org_id: UUID, body: LibraryRecipientCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    _check_name(db, org_id, body.name)
    recipient = LibraryDataRecipient(
        organization_id=org_id, name=body.name, purpose=body.purpose, contact=body.contact,
        is_active=body.is_active if body.is_active is not None else True,
        created_by_id=auth.user_id, updated_by_id=auth.user_id,
    )
    db.add(recipient)
    try:
        db.flush()
        out = _recipients_out(db, org_id, [recipient])[0]
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _NAME_TAKEN) from None
    return out


@router.patch(_BASE + "/recipients/{recipient_id}", response_model=LibraryRecipientOut,
              summary="Change an organization patron data may go to")
def update_recipient(
    org_id: UUID, recipient_id: UUID, body: LibraryRecipientUpdate,
    auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    """Its name, purpose, contact; or take it out of use (is_active false),
    after which nothing goes to it, whatever patrons agreed."""
    recipient = _recipient(db, org_id, recipient_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("name", "purpose", "is_active"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail="Give its name and what it gets patron data for")
    if "name" in changes:
        _check_name(db, org_id, changes["name"], own_id=recipient_id)
    for key, value in changes.items():
        setattr(recipient, key, value)
    recipient.updated_by_id = auth.user_id
    recipient.updated_at = datetime.now(timezone.utc)
    try:
        db.flush()
        out = _recipients_out(db, org_id, [recipient])[0]
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _NAME_TAKEN) from None
    return out


@router.delete(_BASE + "/recipients/{recipient_id}", response_model=MessageResponse,
               summary="Remove an organization nothing names")
def delete_recipient(
    org_id: UUID, recipient_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    """Only one no consent, SIP2 account or log entry names: the record of
    what was agreed and what went stays. Take it out of use instead."""
    recipient = _recipient(db, org_id, recipient_id)
    used = library_sharing.in_use(db, recipient)
    if used.any:
        raise HTTPException(status_code=409, detail=(
            f"{recipient.name} is named by patrons' consents, a SIP2 account or the log of what went to it, "
            "so it stays on the list: take it out of use instead."
        ))
    db.delete(recipient)
    db.commit()
    return {"message": "Removed"}


# ---------------------------------------------------------------------------
# A patron's consents
# ---------------------------------------------------------------------------

def _patron(db: Session, org_id: UUID, patron_id: UUID) -> LibraryPatron:
    patron = db.query(LibraryPatron).filter(
        LibraryPatron.organization_id == org_id, LibraryPatron.patron_id == patron_id,
    ).one_or_none()
    if patron is None:
        raise HTTPException(status_code=404, detail="Patron not found")
    return patron


def _consent_out(consent: LibraryPatronConsent, names: dict) -> dict:
    return {
        "consent_id": str(consent.consent_id), "recipient_id": str(consent.recipient_id),
        "recipient": consent.recipient.name, "given_at": consent.given_at,
        "given_by": names.get(consent.given_by_id), "given_how": consent.given_how,
        "given_how_label": METHOD_LABELS[consent.given_how], "note": consent.note,
        "withdrawn_at": consent.withdrawn_at, "withdrawn_by": names.get(consent.withdrawn_by_id),
        "withdrawn_how": consent.withdrawn_how,
        "withdrawn_how_label": METHOD_LABELS[consent.withdrawn_how] if consent.withdrawn_how else None,
    }


def _disclosures_out(db: Session, rows: list[LibraryDisclosure]) -> list[dict]:
    names = _names(db, [d.user_id for d in rows])
    patrons = {
        p.patron_id: p
        for p in db.query(LibraryPatron).filter(
            LibraryPatron.patron_id.in_({d.patron_id for d in rows if d.patron_id is not None}),
        )
    } if any(d.patron_id for d in rows) else {}
    # SIP2 disclosures are logged by the library's day (services/library_sharing.py).
    zone = library_time.zone(db, rows[0].organization_id) if any(d.channel == "sip2" for d in rows) else None
    out = []
    for d in rows:
        patron = patrons.get(d.patron_id)
        out.append({
            "disclosure_id": str(d.disclosure_id), "at": d.at, "channel": d.channel,
            "on": d.at.astimezone(zone).date() if d.channel == "sip2" else None,
            "recipient_id": str(d.recipient_id) if d.recipient_id else None,
            "recipient": d.recipient.name if d.recipient is not None else None,
            "account": d.self_check_account.name if d.self_check_account is not None else None,
            "by": names.get(d.user_id),
            "patron_id": str(d.patron_id) if d.patron_id else None,
            "patron": library_patrons.display_name(patron) if patron is not None else None,
            "card_number": patron.card_number if patron is not None else None,
            "patrons": d.patrons, "what": d.what,
        })
    return out


def _sharing(db: Session, org_id: UUID, patron: LibraryPatron) -> dict:
    consents = db.query(LibraryPatronConsent).options(selectinload(LibraryPatronConsent.recipient)).filter(
        LibraryPatronConsent.patron_id == patron.patron_id,
    ).order_by(LibraryPatronConsent.given_at.desc(), LibraryPatronConsent.consent_id).all()
    names = _names(db, [c.given_by_id for c in consents] + [c.withdrawn_by_id for c in consents])
    current = {c.recipient_id: c for c in consents if c.withdrawn_at is None}
    recipients = db.query(LibraryDataRecipient).filter(
        LibraryDataRecipient.organization_id == org_id,
    ).order_by(LibraryDataRecipient.is_active.desc(), func.lower(LibraryDataRecipient.name)).all()
    log = db.query(LibraryDisclosure).options(
        selectinload(LibraryDisclosure.recipient), selectinload(LibraryDisclosure.self_check_account),
    ).filter(LibraryDisclosure.organization_id == org_id, LibraryDisclosure.patron_id == patron.patron_id)
    return {
        "recipients": [
            {"recipient_id": str(r.recipient_id), "name": r.name, "purpose": r.purpose, "is_active": r.is_active,
             "consent": _consent_out(current[r.recipient_id], names) if r.recipient_id in current else None}
            # One out of use is listed only while a consent to it stands.
            for r in recipients if r.is_active or r.recipient_id in current
        ],
        "history": [_consent_out(c, names) for c in consents],
        "disclosures": _disclosures_out(
            db, log.order_by(LibraryDisclosure.at.desc(), LibraryDisclosure.disclosure_id).limit(_PATRON_LOG).all(),
        ),
        "disclosures_total": log.count(),
    }


@router.get(_BASE + "/patrons/{patron_id}/sharing", response_model=LibraryPatronSharing,
            summary="A patron's consents, and what of their data went where")
def patron_sharing(org_id: UUID, patron_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    out = _sharing(db, org_id, _patron(db, org_id, patron_id))
    return library_reads.shown(db, org_id, auth.user_id, [patron_id], "sharing", out)


@router.post(_BASE + "/patrons/{patron_id}/consents", status_code=201, response_model=LibraryPatronSharing,
             summary="Record a patron's consent to their data going to an organization")
def give_consent(
    org_id: UUID, patron_id: UUID, body: LibraryConsentGive,
    auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db),
):
    patron = _patron(db, org_id, patron_id)
    try:
        recipient = _recipient(db, org_id, UUID(body.recipient_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="That organization isn't on the library's list") from None
    try:
        library_sharing.give(db, org_id, patron, recipient, how=body.how, note=body.note, user_id=auth.user_id,
                             now=library_time.now())
        out = _sharing(db, org_id, patron)
        db.commit()
    except SharingRefused as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except IntegrityError as exc:
        # Recorded at another desk at the same moment.
        db.rollback()
        raise integrity_http_error(exc, f"The patron has agreed to {recipient.name} already.") from None
    return out


@router.post(_BASE + "/patrons/{patron_id}/consents/{consent_id}/withdraw", response_model=LibraryPatronSharing,
             summary="Record that a patron withdrew a consent")
def withdraw_consent(
    org_id: UUID, patron_id: UUID, consent_id: UUID, body: LibraryConsentWithdraw,
    auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db),
):
    patron = _patron(db, org_id, patron_id)
    consent = db.query(LibraryPatronConsent).filter(
        LibraryPatronConsent.organization_id == org_id, LibraryPatronConsent.patron_id == patron_id,
        LibraryPatronConsent.consent_id == consent_id,
    ).with_for_update().one_or_none()
    if consent is None:
        raise HTTPException(status_code=404, detail="Consent not found")
    try:
        library_sharing.withdraw(db, consent, how=body.how, user_id=auth.user_id, now=library_time.now())
        out = _sharing(db, org_id, patron)
        db.commit()
    except SharingRefused as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return out


# ---------------------------------------------------------------------------
# The log
# ---------------------------------------------------------------------------

@router.get(_BASE + "/disclosures", response_model=LibraryDisclosureList, summary="What patron data went where")
def list_disclosures(
    org_id: UUID,
    patron_id: UUID | None = Query(None),
    recipient_id: UUID | None = Query(None),
    channel: Literal["sip2", "export"] | None = Query(None),
    own_use: bool = Query(False, description="Only downloads for the library's own use"),
    start: date | None = Query(None, description="From this day, in the library's time zone"),
    end: date | None = Query(None, description="To this day"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    """Newest first: each time a SIP2 account another organization runs was
    told about a patron, and each download of patron data."""
    D = LibraryDisclosure
    query = db.query(D).filter(D.organization_id == org_id)
    if patron_id is not None:
        query = query.filter(D.patron_id == patron_id)
    if recipient_id is not None:
        query = query.filter(D.recipient_id == recipient_id)
    if own_use:
        query = query.filter(D.recipient_id.is_(None))
    if channel is not None:
        query = query.filter(D.channel == channel)
    zone = library_time.zone(db, org_id)
    if start is not None:
        query = query.filter(D.at >= datetime.combine(start, time(0), tzinfo=zone))
    if end is not None:
        query = query.filter(D.at < datetime.combine(end + timedelta(days=1), time(0), tzinfo=zone))
    total = query.count()
    rows = query.options(selectinload(D.recipient), selectinload(D.self_check_account)).order_by(
        D.at.desc(), D.disclosure_id,
    ).limit(limit).offset(offset).all()
    out = {"items": _disclosures_out(db, rows), "total": total}
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(out["items"]), "sharing", out)
