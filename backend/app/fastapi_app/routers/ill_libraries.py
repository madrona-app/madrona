"""Interlibrary loan (Bridge, FastAPI): the directory of libraries.

Under /api/organizations/{org_id}/ill:

  GET     /me                          who you act for             ill.view
  GET     /libraries                                               ill.view
  POST    /libraries                                               ill.manage
  GET     /libraries/{id}                                          ill.view
  PATCH   /libraries/{id}              ill.manage, or its manager (not all of it)
  DELETE  /libraries/{id}                                          ill.manage
  PUT     /libraries/{id}/staff                                    ill.manage
  POST    /libraries/{id}/closures     ill.manage, or its manager
  POST    /closures                    every library's             ill.manage
  DELETE  /closures/{id}               ill.manage, or its library's manager
  GET     /people                      who may be put on a staff   ill.manage
  GET     /connections                 library systems connected   ill.manage
  POST    /connections/try             try one out                 connectors.edit

What and why: models/ill.py, services/ill_libraries.py,
connectors/core/library_system.py.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import exists, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.connectors.core import library_system
from app.connectors.core.ill_system import ISO18626
from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.ill import (
    IllClosureCreate,
    IllClosureOut,
    IllConnectionList,
    IllLibraryCreate,
    IllLibraryList,
    IllLibraryOut,
    IllLibraryUpdate,
    IllMe,
    IllPeople,
    IllStaffSet,
    IllTryConnection,
    IllTryResult,
)
from app.models import (
    ConnectorDefinition,
    ConnectorInstance,
    IllAttempt,
    IllClosure,
    IllLibrary,
    IllLibraryStaff,
    IllRequest,
    OrganizationMembership,
    User,
)
from app.permissions import Permission
from app.services import ill_libraries, ill_outside, library_time

router = APIRouter(tags=["interlibrary loan"])

_APP = "bridge"
_BASE = "/api/organizations/{org_id}/ill"
_VIEW = require_app_permission(_APP, Permission.ILL_VIEW)
_MANAGE = require_app_permission(_APP, Permission.ILL_MANAGE)
_CONNECT = require_app_permission(_APP, Permission.CONNECTORS_EDIT)
_TAKEN = "Another library has that name or code"
_SYMBOL_TAKEN = "Another library has that symbol"
_HAS_LOANS = "It has requests, which would be lost. Take it out of the group instead"

# What a library's own manager may not change: who it is to the others, and
# how its catalog is reached.
_RUN_BY_MANAGERS_OF_ALL = frozenset({
    "name", "code", "kind", "connector_instance_id", "branch_codes", "is_active", "admin_note", "outside", "system_id",
    "symbol",
})
# Closures over a while ago aren't listed.
_KEEP_CLOSURES = timedelta(days=30)


def _library(db: Session, org_id: UUID, library_id: UUID) -> IllLibrary:
    found = ill_libraries.library(db, org_id, library_id)
    if found is None:
        raise HTTPException(status_code=404, detail="That library isn't in the directory")
    return found


def _connection(db: Session, org_id: UUID, connection_id: UUID) -> ConnectorInstance:
    found = (
        db.query(ConnectorInstance)
        .join(ConnectorDefinition,
              ConnectorDefinition.connector_definition_id == ConnectorInstance.connector_definition_id)
        .filter(ConnectorInstance.organization_id == org_id,
                ConnectorInstance.connector_instance_id == connection_id,
                ConnectorDefinition.key == library_system.LIBRARY_SYSTEM_KEY)
        .first()
    )
    if found is None:
        raise HTTPException(status_code=404, detail="That isn't a connection to a library system")
    return found


def _connections(db: Session, org_id: UUID) -> dict[uuid.UUID, ConnectorInstance]:
    return {
        c.connector_instance_id: c
        for c in db.query(ConnectorInstance)
        .join(ConnectorDefinition,
              ConnectorDefinition.connector_definition_id == ConnectorInstance.connector_definition_id)
        .filter(ConnectorInstance.organization_id == org_id,
                ConnectorDefinition.key == library_system.LIBRARY_SYSTEM_KEY)
    }


def _closure_out(closure: IllClosure) -> dict:
    return {
        "closure_id": str(closure.closure_id),
        "library_id": str(closure.library_id) if closure.library_id else None,
        "starts_on": closure.starts_on, "ends_on": closure.ends_on, "reason": closure.reason,
    }


def _summary(library: IllLibrary, connections: dict, today: date, closures: list[IllClosure]) -> dict:
    connection = connections.get(library.connector_instance_id)
    return {
        "library_id": str(library.library_id), "name": library.name, "code": library.code, "kind": library.kind,
        "city": library.city, "state": library.state, "lends": library.lends, "borrows": library.borrows,
        "is_active": library.is_active, "outside": library.outside,
        "closed_until": ill_libraries.closed_until(library.library_id, today, closures),
        "searched": connection is not None and connection.status == "active",
        "contact_name": library.contact_name, "email": library.email, "phone": library.phone,
        "courier_stop": library.courier_stop,
    }


def _out(db: Session, org_id: UUID, library: IllLibrary, access: ill_libraries.Access) -> dict:
    today = library_time.today(db, org_id)
    connections = _connections(db, org_id)
    closures = ill_libraries.closures_of(db, org_id, library.library_id, today - _KEEP_CLOSURES)
    may_edit = access.may_change(library.library_id)
    staff = []
    if may_edit:
        staff = [
            {"user_id": str(user.user_id), "name": user.display_name or user.email, "email": user.email,
             "is_manager": member.is_manager}
            for member, user in db.query(IllLibraryStaff, User).join(User, User.user_id == IllLibraryStaff.user_id)
            .filter(IllLibraryStaff.library_id == library.library_id).order_by(func.lower(User.email))
        ]
    connection = connections.get(library.connector_instance_id)
    return {
        **_summary(library, connections, today, closures),
        "connector_instance_id": str(library.connector_instance_id) if library.connector_instance_id else None,
        "connection_name": connection.name if connection else None,
        "branch_codes": library.branch_codes or [],
        "system_id": str(library.system_id) if library.system_id else None,
        "system_name": ill_outside.connections(db, org_id).filter(
            ConnectorInstance.connector_instance_id == library.system_id).with_entities(ConnectorInstance.name).scalar()
        if library.system_id else None,
        "symbol": library.symbol, "website": library.website, "street": library.street,
        "postal_code": library.postal_code, "delivery_note": library.delivery_note, "hours": library.hours or {},
        "lending_policy": library.lending_policy, "loan_days": library.loan_days,
        "max_renewals": library.max_renewals, "renewal_days": library.renewal_days,
        "lend_at_once": library.lend_at_once, "reader_limit": library.reader_limit,
        "formats_not_lent": library.formats_not_lent or [], "notify": library.notify,
        "reader_requests": library.reader_requests, "email_readers": library.email_readers,
        "checks_cards": connection is not None and connection.status == "active"
        and library_system.card_target_of(connection.config) is not None,
        "closures": [_closure_out(c) for c in closures], "staff": staff,
        "admin_note": library.admin_note if access.everything else None,
        "may_edit": may_edit, "may_manage": access.everything,
        "created_at": library.created_at, "updated_at": library.updated_at,
    }


def _check_taken(db: Session, org_id: UUID, fields: dict, own_id: UUID | None = None) -> None:
    for names, problem in ((("name", "code"), _TAKEN), (("symbol",), _SYMBOL_TAKEN)):
        same = [func.lower(getattr(IllLibrary, x)) == fields[x].lower() for x in names if fields.get(x)]
        if same and db.query(IllLibrary.library_id).filter(
            IllLibrary.organization_id == org_id, or_(*same),
            *([IllLibrary.library_id != own_id] if own_id is not None else []),
        ).first() is not None:
            raise HTTPException(status_code=409, detail=problem)


def _apply(db: Session, org_id: UUID, library: IllLibrary, fields: dict) -> None:
    if fields.get("connector_instance_id") is not None:
        _connection(db, org_id, fields["connector_instance_id"])
    for name, value in fields.items():
        if name in ("name", "code") and not value:
            raise HTTPException(status_code=422, detail="Give the library's name and its code")
        if value is None:
            # Not a value these can have: left as they are.
            if name in ("kind", "lends", "borrows", "is_active", "notify", "outside"):
                continue
            if name in ("branch_codes", "formats_not_lent"):
                value = []
            if name == "hours":
                value = {}
        setattr(library, name, value)
    if library.outside:
        # Its catalog isn't searched.
        library.connector_instance_id, library.branch_codes = None, []
    else:
        library.system_id = None
    if library.system_id is not None:
        system = ill_outside.connections(db, org_id).filter(
            ConnectorInstance.connector_instance_id == library.system_id).first()
        if system is None:
            raise HTTPException(status_code=404, detail="That isn't a connection to an interlibrary loan system")
        if ill_outside.System.of(system).kind == ISO18626 and not library.symbol:
            raise HTTPException(status_code=422, detail="Give the symbol the system knows the library by, such as ISIL:US-MB")


@router.get(_BASE + "/me", response_model=IllMe, summary="The libraries you act for")
def me(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    access = ill_libraries.access(db, org_id, auth.user_id)
    mine = db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.library_id.in_(access.works_for), IllLibrary.is_active,
    ).order_by(func.lower(IllLibrary.name)).all() if access.works_for else []
    return {
        "everything": access.everything,
        "libraries": [{"library_id": str(lib.library_id), "name": lib.name, "code": lib.code,
                       "is_manager": lib.library_id in access.manages} for lib in mine],
    }


@router.get(_BASE + "/libraries", response_model=IllLibraryList, summary="The directory of libraries")
def list_libraries(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    today = library_time.today(db, org_id)
    connections = _connections(db, org_id)
    # Enough to see a closure out that follows on from one now.
    closures = ill_libraries.closures_now(db, org_id, today, days=366)
    libraries = db.query(IllLibrary).filter(IllLibrary.organization_id == org_id).order_by(
        IllLibrary.is_active.desc(), func.lower(IllLibrary.name)).all()
    return {
        "items": [_summary(lib, connections, today, closures) for lib in libraries],
        "closures": [_closure_out(c) for c in closures if c.library_id is None],
    }


@router.post(_BASE + "/libraries", status_code=201, response_model=IllLibraryOut, summary="Add a library")
def create_library(
    org_id: UUID, body: IllLibraryCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    _check_taken(db, org_id, body.model_dump())
    library = IllLibrary(organization_id=org_id, created_by_id=auth.user_id, updated_by_id=auth.user_id)
    _apply(db, org_id, library, body.model_dump(exclude_unset=True))
    db.add(library)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _TAKEN) from None
    db.refresh(library)
    out = _out(db, org_id, library, ill_libraries.access(db, org_id, auth.user_id))
    db.commit()
    return out


@router.get(_BASE + "/libraries/{library_id}", response_model=IllLibraryOut, summary="One library")
def get_library(
    org_id: UUID, library_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    return _out(db, org_id, _library(db, org_id, library_id), ill_libraries.access(db, org_id, auth.user_id))


@router.patch(_BASE + "/libraries/{library_id}", response_model=IllLibraryOut, summary="Change a library's entry")
def update_library(
    org_id: UUID, library_id: UUID, body: IllLibraryUpdate, auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    library = _library(db, org_id, library_id)
    access = ill_libraries.access(db, org_id, auth.user_id)
    if not access.may_change(library_id):
        raise HTTPException(status_code=403, detail="Only the library's managers can change its entry")
    fields = body.model_dump(exclude_unset=True)
    if not access.everything and set(fields) & _RUN_BY_MANAGERS_OF_ALL:
        raise HTTPException(status_code=403, detail="Only those who run interlibrary loan can change that")
    _check_taken(db, org_id, fields, library_id)
    try:
        _apply(db, org_id, library, fields)
    except HTTPException:
        db.rollback()
        raise
    library.updated_by_id = auth.user_id
    library.updated_at = func.now()
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _TAKEN) from None
    db.refresh(library)
    out = _out(db, org_id, library, access)
    db.commit()
    return out


@router.delete(_BASE + "/libraries/{library_id}", response_model=MessageResponse, summary="Delete a library")
def delete_library(
    org_id: UUID, library_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    library = _library(db, org_id, library_id)
    if db.query(or_(
        exists().where(or_(IllRequest.borrower_id == library_id, IllRequest.lender_id == library_id)),
        exists().where(IllAttempt.library_id == library_id),
    )).scalar():
        raise HTTPException(status_code=409, detail=_HAS_LOANS)
    db.delete(library)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _HAS_LOANS) from None
    return {"message": "Removed"}


@router.put(_BASE + "/libraries/{library_id}/staff", response_model=IllLibraryOut, summary="Set who works for a library")
def set_staff(
    org_id: UUID, library_id: UUID, body: IllStaffSet, auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    library = _library(db, org_id, library_id)
    wanted = {m.user_id: m.is_manager for m in body.staff}
    current = {m.user_id: m for m in library.staff}
    added = set(wanted) - set(current)
    members = {u for (u,) in db.query(OrganizationMembership.user_id).filter(
        OrganizationMembership.organization_id == org_id, OrganizationMembership.status == "active",
        OrganizationMembership.user_id.in_(added))} if added else set()
    if added - members:
        raise HTTPException(status_code=422, detail="Someone on the list isn't in the organization")
    for user_id, member in current.items():
        if user_id not in wanted:
            library.staff.remove(member)
        else:
            member.is_manager = wanted[user_id]
    for user_id in added:
        library.staff.append(IllLibraryStaff(organization_id=org_id, user_id=user_id, is_manager=wanted[user_id]))
    db.flush()
    out = _out(db, org_id, library, ill_libraries.access(db, org_id, auth.user_id))
    db.commit()
    return out


def _add_closure(db: Session, org_id: UUID, library_id: UUID | None, body: IllClosureCreate, user_id: UUID) -> dict:
    closure = IllClosure(organization_id=org_id, library_id=library_id, starts_on=body.starts_on, ends_on=body.ends_on,
                         reason=body.reason, created_by_id=user_id)
    db.add(closure)
    db.flush()
    out = _closure_out(closure)
    db.commit()
    return out


@router.post(_BASE + "/libraries/{library_id}/closures", status_code=201, response_model=IllClosureOut,
             summary="Say when a library is closed")
def add_library_closure(
    org_id: UUID, library_id: UUID, body: IllClosureCreate, auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    _library(db, org_id, library_id)
    if not ill_libraries.access(db, org_id, auth.user_id).may_change(library_id):
        raise HTTPException(status_code=403, detail="Only the library's managers can say when it is closed")
    return _add_closure(db, org_id, library_id, body, auth.user_id)


@router.post(_BASE + "/closures", status_code=201, response_model=IllClosureOut,
             summary="Say when every library is closed")
def add_closure(
    org_id: UUID, body: IllClosureCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    return _add_closure(db, org_id, None, body, auth.user_id)


@router.delete(_BASE + "/closures/{closure_id}", response_model=MessageResponse, summary="Remove a closure")
def delete_closure(
    org_id: UUID, closure_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    closure = db.query(IllClosure).filter(
        IllClosure.organization_id == org_id, IllClosure.closure_id == closure_id).first()
    if closure is None:
        raise HTTPException(status_code=404, detail="That closure isn't there any more")
    if not ill_libraries.access(db, org_id, auth.user_id).may_change(closure.library_id):
        raise HTTPException(status_code=403, detail="Only the library's managers can change when it is closed")
    db.delete(closure)
    db.commit()
    return {"message": "Removed"}


@router.get(_BASE + "/people", response_model=IllPeople, summary="People who may be put on a library's staff")
def people(
    org_id: UUID, q: str = Query("", max_length=200), auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    query = db.query(User).join(OrganizationMembership, OrganizationMembership.user_id == User.user_id).filter(
        OrganizationMembership.organization_id == org_id, OrganizationMembership.status == "active",
        User.status == "active")
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.filter(or_(User.email.ilike(like), User.display_name.ilike(like)))
    found = query.order_by(func.lower(func.coalesce(User.display_name, User.email))).limit(50).all()
    return {"items": [{"user_id": str(u.user_id), "name": u.display_name or u.email, "email": u.email} for u in found]}


@router.get(_BASE + "/connections", response_model=IllConnectionList, summary="Library systems connected")
def connections(org_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    names: dict[uuid.UUID, list[str]] = {}
    for library in db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.connector_instance_id.isnot(None),
    ).order_by(func.lower(IllLibrary.name)):
        names.setdefault(library.connector_instance_id, []).append(library.name)
    found = sorted(_connections(db, org_id).values(), key=lambda c: c.name.lower())
    return {"items": [
        {
            "connector_instance_id": str(c.connector_instance_id), "name": c.name,
            "system": (c.config or {}).get("system") or "other",
            "system_label": library_system.SYSTEMS.get((c.config or {}).get("system") or "other", "Another system"),
            "is_active": c.status == "active", "libraries": names.get(c.connector_instance_id, []),
        }
        for c in found
    ]}


@router.post(_BASE + "/connections/try", response_model=IllTryResult, summary="Try a connection to a library system")
async def try_connection(
    org_id: UUID, body: IllTryConnection, auth: AuthContext = Depends(_CONNECT), db: Session = Depends(get_db),
):
    from app.fastapi_app.routers.connectors import merge_config_preserving_secrets

    config = body.config
    if body.connector_instance_id is not None:
        saved = await run_in_threadpool(_connection, db, org_id, body.connector_instance_id)
        kept = saved.config or {}
        # A password is for the server it was given for: sent to another, it
        # would be given away.
        moved = {password for password, server in library_system.PASSWORDS.items()
                 if any(config.get(k) != kept.get(k) for k in server)}
        kept = {k: v for k, v in kept.items() if k not in moved}
        config = merge_config_preserving_secrets(config, kept)
    return await library_system.try_connection(config)
