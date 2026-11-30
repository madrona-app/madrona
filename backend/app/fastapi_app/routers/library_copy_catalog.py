"""Copy cataloging for Library (FastAPI).

  GET  /api/organizations/{org_id}/library/copy-catalog/sources   library.create
      The catalogs this server searches, in order.

  GET  /api/organizations/{org_id}/library/copy-catalog/search    library.create
      source=, and isbn= or lccn=. One source per request, so the page shows
      a fast source's records without waiting for a slow one. 502 with code
      source_unavailable when the source cannot be reached.

  POST /api/organizations/{org_id}/library/copy-catalog/records   library.create
      {"marc": <a record from search>, "allow_duplicate": false}. Adds it to
      the library; 409 with code duplicate when the library already has a
      record with the same ISBN, LCCN or OCLC number, unless allowed.

See services/copy_catalog.py for what is searched and what is copied.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.permissions import Permission

router = APIRouter(tags=["library"])

_APP = "library"
_ENTITY = "bib_record"
_BASE = "/api/organizations/{org_id}/library/copy-catalog"


class CopyRecordIn(BaseModel):
    marc: dict = Field(..., description="A MARC-in-JSON record, as a search returned it")
    allow_duplicate: bool = False


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "copy_catalog_error", "message": str(exc)})


@router.get(_BASE + "/sources", response_model=dict, summary="Catalogs to copy records from")
def copy_catalog_sources(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
):
    from app.services.copy_catalog import enabled_sources

    return {"sources": [{"key": s.key, "label": s.label, "note": s.note} for s in enabled_sources()]}


@router.get(_BASE + "/search", response_model=dict, summary="Find records to copy by ISBN or LCCN")
def copy_catalog_search(
    org_id: UUID,
    source: str = Query(..., max_length=40),
    isbn: str | None = Query(None, max_length=40),
    lccn: str | None = Query(None, max_length=40),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    from app.services import copy_catalog as cc

    try:
        return cc.search(db, org_id, source, isbn=(isbn or "").strip() or None, lccn=(lccn or "").strip() or None)
    except cc.CopyCatalogError as exc:
        raise _bad_request(exc) from None
    except cc.SourceUnavailable as exc:
        raise HTTPException(status_code=502, detail={"code": "source_unavailable", "message": str(exc)}) from None


@router.post(_BASE + "/records", status_code=201, response_model=dict, summary="Add a copied record to the library")
def copy_catalog_add(
    org_id: UUID,
    body: CopyRecordIn,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    from app.services import copy_catalog as cc
    from app.services import marc_crosswalk as mc
    from app.services import marc_import
    from app.services.field_access_service import get_write_restricted_fields

    try:
        record = cc.record_from_json(body.marc)
    except cc.CopyCatalogError as exc:
        raise _bad_request(exc) from None
    if not body.allow_duplicate:
        existing = cc.existing_records(db, org_id, record, mc.to_library(record))
        if existing:
            first = existing[0]
            raise HTTPException(status_code=409, detail={
                "code": "duplicate",
                "message": f"The library already has “{first['title']}” with the same {first['matched_on']}.",
                "details": {"existing": existing},
            })
    restricted = get_write_restricted_fields(
        _ENTITY, str(org_id), str(auth.user_id), session=db, role_override=auth.role_override, app_key=_APP,
    )
    try:
        bib, summary = marc_import.create_record(db, org_id, record, auth.user_id, write_restricted=set(restricted))
    except mc.MARCError as exc:
        db.rollback()
        raise _bad_request(exc) from None
    # Read before committing: after the commit the row-level security scope is
    # gone, and touching the expired instance would reload it outside it.
    result = {"bib_record_id": str(bib.bib_record_id), "title": bib.title, **summary}
    db.commit()
    return result
