"""Interlibrary loan (Library, FastAPI): connections to other systems.

Under /api/organizations/{org_id}/ill, all for ill.manage:

  POST    /connections          connect a library's system, or a loan system
  GET     /connections/{id}
  PATCH   /connections/{id}     change it, or turn it off and on
  DELETE  /connections/{id}

There are two types: a library's own system, whose catalog is searched
(connectors/core/library_system.py), and another interlibrary loan system,
which loans are passed to (connectors/core/ill_system.py). They are kept as
Bridge keeps its connectors, but belong to the Library app: Bridge neither
lists nor changes them (routers/connectors.py). Those connected are listed, and
new ones tried out, in routers/ill_libraries.py and routers/ill_systems.py.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.connectors.core import ill_system, library_system
from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.routers.connectors import REDACTED, merge_config_preserving_secrets, redact_config
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.ill import IllConnectionCreate, IllConnectionOut, IllConnectionUpdate
from app.models import ConnectorDefinition, ConnectorInstance, IllSystemMessage
from app.permissions import Permission

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/organizations/{org_id}/ill/connections"
_MANAGE = require_app_permission("library", Permission.ILL_MANAGE)
_TYPES = {library_system.LIBRARY_SYSTEM_KEY: library_system, ill_system.ILL_SYSTEM_KEY: ill_system}


def _find(db: Session, org_id: UUID, connection_id: UUID) -> tuple[ConnectorInstance, str]:
    found = db.query(ConnectorInstance, ConnectorDefinition.key).join(
        ConnectorDefinition, ConnectorDefinition.connector_definition_id == ConnectorInstance.connector_definition_id,
    ).filter(
        ConnectorInstance.organization_id == org_id, ConnectorInstance.connector_instance_id == connection_id,
        ConnectorDefinition.key.in_(_TYPES),
    ).first()
    if found is None:
        raise HTTPException(status_code=404, detail="That connection isn't there")
    return found[0], found[1]


def _check(kind: str, config: dict) -> None:
    """A connection must be one that can be made."""
    try:
        _TYPES[kind].check_config(config)
    except library_system.LibrarySystemError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


def _refuse_to_move_a_password(kind: str, saved: dict, config: dict) -> None:
    """A saved password is for the server it was given for: sent to another, it
    would be given away."""
    for password, server in _TYPES[kind].PASSWORDS.items():
        moved = any(k in config and config[k] != saved.get(k) for k in server)
        if moved and saved.get(password) and config.get(password, REDACTED) == REDACTED:
            raise HTTPException(status_code=422, detail="The address changed. Give the password again, or clear it.")


def _out(connection: ConnectorInstance, kind: str) -> dict:
    return {
        "connector_instance_id": str(connection.connector_instance_id), "type": kind, "name": connection.name,
        "is_active": connection.status == "active", "config": redact_config(connection.config) or {},
    }


@router.post(_BASE, response_model=IllConnectionOut, status_code=201, summary="Connect a library system, or a loan system")
def create(org_id: UUID, body: IllConnectionCreate, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    _check(body.type, body.config)
    definition = db.query(ConnectorDefinition).filter(ConnectorDefinition.key == body.type).one()
    connection = ConnectorInstance(
        organization_id=org_id, connector_definition_id=definition.connector_definition_id, name=body.name,
        config=body.config,
    )
    db.add(connection)
    db.flush()
    out = _out(connection, body.type)
    db.commit()
    return out


@router.get(_BASE + "/{connection_id}", response_model=IllConnectionOut, summary="A connection")
def get(org_id: UUID, connection_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    return _out(*_find(db, org_id, connection_id))


@router.patch(_BASE + "/{connection_id}", response_model=IllConnectionOut, summary="Change a connection")
def update(
    org_id: UUID, connection_id: UUID, body: IllConnectionUpdate, auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    connection, kind = _find(db, org_id, connection_id)
    if body.name is not None:
        connection.name = body.name
    if body.is_active is not None:
        connection.status = "active" if body.is_active else "disabled"
    if body.config is not None:
        saved = connection.config or {}
        _refuse_to_move_a_password(kind, saved, body.config)
        config = merge_config_preserving_secrets(body.config, saved)
        _check(kind, config)
        connection.config = config
    db.flush()
    out = _out(connection, kind)
    db.commit()
    return out


@router.delete(_BASE + "/{connection_id}", response_model=MessageResponse, summary="Remove a connection")
def delete(org_id: UUID, connection_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    connection, _ = _find(db, org_id, connection_id)
    if db.query(IllSystemMessage.message_id).filter(
            IllSystemMessage.organization_id == org_id, IllSystemMessage.connector_instance_id == connection_id).first():
        raise HTTPException(status_code=409, detail="Loans have been passed to it. Turn it off instead")
    db.delete(connection)
    db.commit()
    return {"message": "Connection removed"}
