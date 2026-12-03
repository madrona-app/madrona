"""Self-check machines (FastAPI): the accounts self-check machines, payment
kiosks and proxy servers sign in to the SIP2 server with (app/sip2/).

All under /api/organizations/{org_id}/library/self-check, and all
library.circulation.manage:

  GET     /                     the accounts, and where machines connect
  POST    /                     add one; the answer has its password, once
  PATCH   /{id}                 change what it may do, its name, networks, who runs it
  POST    /{id}/password        a new password, once; the old one stops working
  DELETE  /{id}                 remove it; loans made at it keep that they were

Madrona makes each account's login and password
(services/library_self_check.py). A machine signed in already is
disconnected at its next message once its account is taken out of use or
removed, or the Library app is turned off. A new password, or a change to
the networks it may sign in from, counts from its next sign-in.

An account another organization runs names it (``recipient_id``, one of the
library's data recipients, routers/library_sharing.py), and is then told
about a patron only with their consent, each time logged
(services/library_sharing.py).
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibrarySelfCheckCreate,
    LibrarySelfCheckCreated,
    LibrarySelfCheckListResponse,
    LibrarySelfCheckOut,
    LibrarySelfCheckPassword,
    LibrarySelfCheckUpdate,
)
from app.models import LibrarySelfCheckAccount
from app.permissions import Permission
from app.services import library_self_check, library_sharing

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/self-check"
_MANAGE = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)
_NAME_TAKEN = "Another self-check account in this library has that name"
_FLAGS = ("may_lend", "may_take_returns", "may_take_payments", "requires_pin", "shares_contact", "is_active")


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _out(db: Session, account: LibrarySelfCheckAccount) -> dict:
    return {
        "self_check_account_id": str(account.self_check_account_id),
        "name": account.name,
        "login": account.login,
        "institution_id": account.institution_id,
        "institution_sent": library_self_check.institution_id(db, account),
        **{flag: bool(getattr(account, flag)) for flag in _FLAGS},
        "encoding": account.encoding,
        "allowed_networks": list(account.allowed_networks or []),
        "recipient_id": str(account.recipient_id) if account.recipient_id else None,
        "recipient_name": account.recipient.name if account.recipient is not None else None,
        "last_signed_in_at": _iso(account.last_signed_in_at),
        "last_signed_in_from": account.last_signed_in_from,
        "created_at": _iso(account.created_at),
        "updated_at": _iso(account.updated_at),
    }


def _get(db: Session, org_id: UUID, account_id: UUID) -> LibrarySelfCheckAccount:
    account = db.query(LibrarySelfCheckAccount).filter(
        LibrarySelfCheckAccount.self_check_account_id == account_id,
        LibrarySelfCheckAccount.organization_id == org_id,
    ).first()
    if account is None:
        raise HTTPException(status_code=404, detail="Self-check account not found")
    return account


def _check_name(db: Session, org_id: UUID, name: str, own_id: UUID | None = None) -> None:
    query = db.query(LibrarySelfCheckAccount.self_check_account_id).filter(
        LibrarySelfCheckAccount.organization_id == org_id,
        func.lower(LibrarySelfCheckAccount.name) == name.lower(),
    )
    if own_id is not None:
        query = query.filter(LibrarySelfCheckAccount.self_check_account_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_NAME_TAKEN)


def _recipient(db: Session, org_id: UUID, value: str | None) -> UUID | None:
    """The recipient an account is to name; None: the library's own."""
    if value is None:
        return None
    try:
        found = library_sharing.recipient(db, org_id, UUID(value))
    except ValueError:
        found = None
    if found is None:
        raise HTTPException(status_code=422, detail="That isn't an organization this library gives patron data to")
    if not found.is_active:
        raise HTTPException(status_code=422, detail=f"Nothing goes to {found.name} now: put it back in use first")
    return found.recipient_id


def _networks(values: list[str] | None) -> list[str]:
    try:
        return library_self_check.parse_networks(values)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _NAME_TAKEN) from None


@router.get(_BASE, response_model=LibrarySelfCheckListResponse, summary="List self-check accounts")
def list_self_check_accounts(org_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    accounts = db.query(LibrarySelfCheckAccount).filter(
        LibrarySelfCheckAccount.organization_id == org_id,
    ).order_by(func.lower(LibrarySelfCheckAccount.name)).all()
    settings = get_settings()
    return {
        "items": [_out(db, a) for a in accounts],
        "server": {
            "address": settings.sip2_public_address or None,
            "port": settings.sip2_port,
            "tls": bool(settings.sip2_tls_cert_file and settings.sip2_tls_key_file),
        },
    }


@router.post(_BASE, status_code=201, response_model=LibrarySelfCheckCreated, summary="Add a self-check account")
def create_self_check_account(
    org_id: UUID, body: LibrarySelfCheckCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    """Add an account. Its login and password are made here; the password is
    in this answer and never again."""
    values = body.model_dump(exclude_unset=True)
    _check_name(db, org_id, body.name)
    account = LibrarySelfCheckAccount(
        organization_id=org_id,
        name=body.name,
        login=library_self_check.new_login(db),
        institution_id=values.get("institution_id"),
        allowed_networks=_networks(values.get("allowed_networks")),
        recipient_id=_recipient(db, org_id, values.get("recipient_id")),
        created_by_id=auth.user_id,
        updated_by_id=auth.user_id,
    )
    for flag in _FLAGS:
        if values.get(flag) is not None:
            setattr(account, flag, values[flag])
    if values.get("encoding") is not None:
        account.encoding = values["encoding"]
    password = library_self_check.set_new_password(account)
    db.add(account)
    _commit(db)
    db.refresh(account)
    return {**_out(db, account), "password": password}


@router.patch(_BASE + "/{account_id}", response_model=LibrarySelfCheckOut, summary="Change a self-check account")
def update_self_check_account(
    org_id: UUID, account_id: UUID, body: LibrarySelfCheckUpdate,
    auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    account = _get(db, org_id, account_id)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="Give the account a name")
        _check_name(db, org_id, changes["name"], own_id=account_id)
    for required in (*_FLAGS, "encoding"):
        if required in changes and changes[required] is None:
            raise HTTPException(status_code=422, detail=f"Say what {required.replace('_', ' ')} is")
    if "allowed_networks" in changes:
        changes["allowed_networks"] = _networks(changes["allowed_networks"])
    if "recipient_id" in changes:
        changes["recipient_id"] = _recipient(db, org_id, changes["recipient_id"])
    for key, value in changes.items():
        setattr(account, key, value)
    account.updated_by_id = auth.user_id
    account.updated_at = datetime.now(timezone.utc)
    _commit(db)
    db.refresh(account)
    return _out(db, account)


@router.post(_BASE + "/{account_id}/password", response_model=LibrarySelfCheckPassword,
             summary="Give a self-check account a new password")
def new_self_check_password(
    org_id: UUID, account_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    """A new password, in this answer and never again. The old one stops
    working at once."""
    account = _get(db, org_id, account_id)
    password = library_self_check.set_new_password(account)
    account.updated_by_id = auth.user_id
    account.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"login": account.login, "password": password}


@router.delete(_BASE + "/{account_id}", response_model=MessageResponse, summary="Remove a self-check account")
def delete_self_check_account(
    org_id: UUID, account_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    account = _get(db, org_id, account_id)
    db.delete(account)
    db.commit()
    return {"message": "Self-check account removed"}
