"""Interlibrary loan (Bridge, FastAPI): other systems that loans are passed to,
or come from, for libraries outside the group.

Under /api/organizations/{org_id}/ill:

  GET   /systems                                    those connected    ill.manage
  POST  /systems/try                                whether one answers  connectors.edit
  POST  /requests/{id}/unsent/{message_id}/again    try again to tell one  ill.request
  POST  /requests/{id}/unsent/{message_id}/drop     no need to             ill.request

And, for the systems themselves:

  POST  /api/ill/iso18626/{connection_id}/{key}     an ISO 18626 message

That last is anonymous, on ``get_admin_db`` (BYPASSRLS): whoever has a
connection's address, which has its key in it (services/ill_outside.py
key_of), is the system it is for. It is told nothing but whether its message
was understood, and can do only what a library reached through that connection
could (services/ill_outside_in.py). To anyone else, or with the connection or
Bridge off, the address doesn't exist.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_admin_db, get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.routers.ill_requests import _MANAGE, _REQUEST, _find, _out
from app.fastapi_app.schemas.ill import IllSystemList, IllSystemTried, IllTryConnection
from app.fastapi_app.schemas.ill_requests import IllRequestOut
from app.models import ConnectorInstance, IllLibrary, IllSystemMessage
from app.permissions import Permission
from app.services import ill_libraries, ill_mail, ill_outside, ill_outside_in, iso18626, library_time
from app.services.ill_outside import System
from app.services.rate_limiter import RateLimiter

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/organizations/{org_id}/ill"
_CONNECT = require_app_permission("bridge", Permission.CONNECTORS_EDIT)
# By connection: a system passing on a whole state's loans is well within it.
_limit = RateLimiter(max_requests=1000, window_seconds=300)


@router.get(_BASE + "/systems", response_model=IllSystemList, summary="Interlibrary loan systems connected")
def systems(org_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    names: dict[UUID, list[str]] = {}
    for library in db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.system_id.isnot(None),
    ).order_by(func.lower(IllLibrary.name)):
        names.setdefault(library.system_id, []).append(library.name)
    unsent = {(system, status): n for system, status, n in db.query(
        IllSystemMessage.connector_instance_id, IllSystemMessage.status, func.count(),
    ).filter(IllSystemMessage.organization_id == org_id, IllSystemMessage.status.in_(("waiting", "failed"))).group_by(
        IllSystemMessage.connector_instance_id, IllSystemMessage.status)}
    found = ill_outside.connections(db, org_id).order_by(func.lower(ConnectorInstance.name)).all()
    return {"items": [{
        "connector_instance_id": str(c.connector_instance_id), "name": c.name, "kind": System.of(c).kind,
        "is_active": c.status == "active", "libraries": names.get(c.connector_instance_id, []),
        "address": ill_outside.address_of(c.connector_instance_id)
        if System.of(c).kind == ill_outside.ISO18626 else None,
        "waiting": unsent.get((c.connector_instance_id, "waiting"), 0),
        "failed": unsent.get((c.connector_instance_id, "failed"), 0),
    } for c in found]}


@router.post(_BASE + "/systems/try", response_model=IllSystemTried, summary="Try a connection to an interlibrary loan system")
def try_system(
    org_id: UUID, body: IllTryConnection, auth: AuthContext = Depends(_CONNECT), db: Session = Depends(get_db),
):
    from app.connectors.core import ill_system
    from app.fastapi_app.routers.connectors import merge_config_preserving_secrets

    config = body.config
    if body.connector_instance_id is not None:
        saved = ill_outside.connections(db, org_id).filter(
            ConnectorInstance.connector_instance_id == body.connector_instance_id).first()
        if saved is None:
            raise HTTPException(status_code=404, detail="That isn't a connection to an interlibrary loan system")
        kept = saved.config or {}
        # A password is for the server it was given for: sent to another, it
        # would be given away.
        moved = {password for password, server in ill_system.PASSWORDS.items()
                 if any(config.get(k) != kept.get(k) for k in server)}
        config = merge_config_preserving_secrets(config, {k: v for k, v in kept.items() if k not in moved})
    # It may take seconds, and others want the database.
    db.commit()
    return ill_outside.try_connection(config)


@router.post(_BASE + "/requests/{request_id}/unsent/{message_id}/{what}", response_model=IllRequestOut,
             summary="Try again to tell another system something, or don't")
def unsent(
    org_id: UUID, request_id: UUID, message_id: UUID, what: Literal["again", "drop"],
    auth: AuthContext = Depends(_REQUEST), db: Session = Depends(get_db),
):
    access = ill_libraries.access(db, org_id, auth.user_id)
    request = _find(db, org_id, request_id, access, lock=True)
    message = db.query(IllSystemMessage).filter(
        IllSystemMessage.organization_id == org_id, IllSystemMessage.request_id == request_id,
        IllSystemMessage.message_id == message_id, IllSystemMessage.status.in_(("waiting", "failed")),
    ).with_for_update().first()
    if message is None:
        raise HTTPException(status_code=404, detail="That has been sent, or there is no need to send it")
    message.status = "waiting" if what == "again" else "dropped"
    if what == "again":
        message.tries, message.next_try_at = 0, library_time.now()
    db.commit()
    if what == "again":
        # Whoever asked is waiting to see whether it works.
        ill_outside.deliver(db, org_id, request_id)
    db.expire_all()
    out = _out(db, org_id, _find(db, org_id, request_id, access), access)
    db.commit()
    return out


# ---------------------------------------------------------------------------
# From the systems
# ---------------------------------------------------------------------------

async def _body(request: Request) -> bytes:
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > iso18626.MOST_BYTES:
            raise HTTPException(status_code=413, detail="Too long to be an ISO 18626 message")
    return data


@router.post("/api/ill/iso18626/{connection_id}/{key}", summary="Send an ISO 18626 message", response_class=Response,
             responses={200: {"content": {iso18626.MEDIA_TYPE: {}}, "description": "Its confirmation"}})
async def receive(
    connection_id: UUID, key: str, request: Request, background: BackgroundTasks, db: Session = Depends(get_admin_db),
):
    # Before anything is read: nobody without the key is worth the trouble.
    if not ill_outside.is_key(connection_id, key):
        raise HTTPException(status_code=404, detail="Not found")
    if not _limit.allow(str(connection_id), "ill_iso18626"):
        raise HTTPException(status_code=429, detail="Too many messages", headers={"Retry-After": "300"})
    data = await _body(request)
    answer = await run_in_threadpool(_receive, db, connection_id, data, background)
    return Response(answer, media_type=iso18626.MEDIA_TYPE, headers={"Cache-Control": "no-store"}, background=background)


def _receive(db: Session, connection_id: UUID, data: bytes, background: BackgroundTasks) -> str:
    from app.services.discovery_service import public_app_on

    connection = db.query(ConnectorInstance).filter(
        ConnectorInstance.connector_instance_id == connection_id, ConnectorInstance.status == "active").first()
    if connection is None or not public_app_on(db, connection.organization_id, "bridge") or ill_outside.connections(
            db, connection.organization_id).filter(
            ConnectorInstance.connector_instance_id == connection_id).first() is None or (
            System.of(connection).kind != ill_outside.ISO18626):
        raise HTTPException(status_code=404, detail="Not found")
    org_id = connection.organization_id
    answer, work, request_id = ill_outside_in.receive(db, connection, data)
    if work is None:
        db.rollback()
        return answer
    db.commit()
    if work.mail:
        background.add_task(ill_mail.send, work.mail)
    if work.telling:
        background.add_task(ill_outside.deliver_soon, org_id, request_id)
    return answer
