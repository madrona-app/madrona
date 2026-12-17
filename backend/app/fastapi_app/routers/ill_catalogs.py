"""Interlibrary loan (Library, FastAPI): the shared catalog.

Under /api/organizations/{org_id}/ill:

  GET   /catalogs               each library system's: whether it is in the
                                shared catalog, and works     ill.manage
  POST  /catalogs/{id}/copy     copy one as soon as may be    ill.manage
  POST  /catalogs/{id}/file     copy one from a file          ill.manage

How a catalog is copied is its connection's to say (connectors/core/
library_system.py); services/ill_harvest.py does it.
"""

from __future__ import annotations

import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.connectors.core import library_system
from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.routers.ill_libraries import _connection, _connections
from app.fastapi_app.schemas.ill import IllCatalog, IllCatalogList
from app.models import ConnectorInstance, IllHarvest, IllHarvestFile, IllLibrary
from app.permissions import Permission
from app.services import ill_harvest
from app.services.catalog_source import SourceError

router = APIRouter(prefix="/api/organizations/{org_id}/ill/catalogs", tags=["interlibrary loan"])

_MANAGE = require_app_permission("library", Permission.ILL_MANAGE)
# As much as the web server in front of this one lets through (nginx.conf).
MOST_BYTES = 30 * 1024 * 1024


def _out(db: Session, org_id: UUID, only: ConnectorInstance | None = None) -> list[dict]:
    libraries: dict[uuid.UUID, list[IllLibrary]] = {}
    for library in db.query(IllLibrary).filter(
        IllLibrary.organization_id == org_id, IllLibrary.connector_instance_id.isnot(None),
        IllLibrary.is_active, ~IllLibrary.outside,
    ).order_by(func.lower(IllLibrary.name)):
        libraries.setdefault(library.connector_instance_id, []).append(library)
    harvests = {h.connector_instance_id: h for h in db.query(IllHarvest).filter(IllHarvest.organization_id == org_id)}
    files: dict[uuid.UUID, list[str]] = {}
    for connection_id, name in db.query(IllHarvestFile.connector_instance_id, IllHarvestFile.name).filter(
        IllHarvestFile.organization_id == org_id).order_by(IllHarvestFile.created_at):
        files.setdefault(connection_id, []).append(name)
    out = []
    for c in [only] if only is not None else sorted(_connections(db, org_id).values(), key=lambda c: c.name.lower()):
        config, its = c.config or {}, libraries.get(c.connector_instance_id, [])
        h = harvests.get(c.connector_instance_id) or IllHarvest(
            status="off", read=0, records=0, without_copies=0)
        how = ill_harvest.how(config)
        waiting = files.get(c.connector_instance_id, []) if how == ill_harvest.UPLOAD else []
        out.append({
            "connector_instance_id": str(c.connector_instance_id), "name": c.name,
            "system_label": library_system.SYSTEMS.get(config.get("system") or "other", "Another system"),
            "is_active": c.status == "active", "libraries": [x.name for x in its],
            "divided": len(its) > 1 or any(x.branch_codes for x in its),
            "asked": library_system.is_asked(config), "harvest": how or "none",
            # What it will be, once that has been seen to.
            "status": "off" if how is None else "waiting" if h.status == "off" and how != ill_harvest.UPLOAD else h.status,
            "message": h.message if how else None, "read": h.read, "records": h.records if how else 0,
            "without_copies": h.without_copies if how else 0, "shared": how is not None and h.succeeded_at is not None,
            "finished_at": h.finished_at, "succeeded_at": h.succeeded_at, "next_at": h.next_at if how else None,
            "files": waiting, "works": h.works, "check_message": h.check_message, "checked_at": h.checked_at,
        })
    return out


@router.get("", response_model=IllCatalogList, summary="The catalogs of the libraries")
def catalogs(org_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    return {"items": _out(db, org_id)}


def _to_copy(db: Session, org_id: UUID, connection_id: UUID, *, from_file: bool) -> ConnectorInstance:
    connection = _connection(db, org_id, connection_id)
    if connection.status != "active":
        raise HTTPException(status_code=409, detail="This connection is off. Turn it on first")
    how = ill_harvest.how(connection.config)
    if how is None or (how == ill_harvest.UPLOAD) != from_file:
        raise HTTPException(status_code=409, detail=(
            "This catalog isn't copied from files" if from_file else "Upload a file of its records instead"
            if how else "This catalog isn't copied. Change its connection first"))
    return connection


@router.post("/{connection_id}/copy", response_model=IllCatalog, summary="Copy a catalog into the shared one now")
def copy(org_id: UUID, connection_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    connection = _to_copy(db, org_id, connection_id, from_file=False)
    ill_harvest.ask(db, connection)
    db.flush()
    out, = _out(db, org_id, connection)
    db.commit()
    return out


@router.post("/{connection_id}/file", response_model=IllCatalog, summary="Copy a catalog from a file of its records")
def copy_file(
    org_id: UUID, connection_id: UUID, file: UploadFile = File(..., description="MARC 21 or MARCXML, as it is, gzipped or zipped"),
    whole: bool = Form(True, description="It is the whole catalog: what isn't in it has gone"),
    auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    connection = _to_copy(db, org_id, connection_id, from_file=True)
    data = file.file.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        raise HTTPException(status_code=413, detail=(
            f"The file is larger than {MOST_BYTES // (1024 * 1024)} MB. Zip it, or upload it in parts"))
    try:
        ill_harvest.add_file(db, connection, file.filename or "records", data, whole=whole, user_id=auth.user_id)
    except SourceError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    db.flush()
    out, = _out(db, org_id, connection)
    db.commit()
    return out
