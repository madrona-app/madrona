"""Covers for the Library's records, found by ISBN (FastAPI).

  GET  /api/organizations/{org_id}/library/covers                       library.view
  POST /api/organizations/{org_id}/library/covers/fetch                 library.edit
  POST /api/organizations/{org_id}/library/records/{record_id}/cover    library.edit

GET says whether covers by ISBN are on and how far the catalog has got:
records with an ISBN, with a cover, still to look up. POST .../fetch starts
a run in the background through the records still without one; POST
.../cover looks up one record's now. How: services/library_covers.py.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import LibraryCoverFound, LibraryCoversOut, LibraryCoversQueued
from app.models import BibRecord
from app.permissions import Permission
from app.services import library_covers
from app.services.library_covers import CoverSourceUnavailable
from app.services.uploads import StorageLimitExceeded

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library"
_VIEW = require_app_permission(_APP, Permission.LIBRARY_VIEW)
_EDIT = require_app_permission(_APP, Permission.LIBRARY_EDIT)

_OFF = "Covers by ISBN are turned off on this server (LIBRARY_COVERS_SOURCE)."


@router.get(_BASE + "/covers", response_model=LibraryCoversOut, summary="Covers by ISBN")
def covers(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    return {
        "enabled": library_covers.enabled(),
        "source": library_covers.SOURCE_NAME,
        "per_run": library_covers.PER_RUN,
        **library_covers.counts(db, org_id),
    }


@router.post(_BASE + "/covers/fetch", status_code=202, response_model=LibraryCoversQueued,
             summary="Look up covers for records without one")
def fetch_covers(org_id: UUID, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db)):
    if not library_covers.enabled():
        raise HTTPException(status_code=409, detail=_OFF)
    to_check = library_covers.counts(db, org_id)["to_check"]
    if not to_check:
        return {"queued": False, "to_check": 0}
    from app.tasks.library import fetch_library_covers_task

    fetch_library_covers_task.delay(str(org_id), str(auth.user_id) if auth.user_id else None)
    return {"queued": True, "to_check": to_check}


@router.post(_BASE + "/records/{record_id}/cover", response_model=LibraryCoverFound,
             summary="Look up one record's cover by ISBN")
def fetch_record_cover(
    org_id: UUID, record_id: UUID, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db),
):
    record = db.query(BibRecord).filter(
        BibRecord.organization_id == org_id, BibRecord.bib_record_id == record_id,
    ).with_for_update().first()
    if record is None:
        raise HTTPException(status_code=404, detail="Record not found")
    if not library_covers.enabled():
        raise HTTPException(status_code=409, detail=_OFF)
    try:
        found = library_covers.add_cover(db, org_id, record, user_id=auth.user_id)
    except CoverSourceUnavailable as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except StorageLimitExceeded:
        db.rollback()
        raise HTTPException(status_code=413, detail="The library's media storage is full.") from None
    media_id = found.media_id
    db.commit()
    if found.result == "added":
        library_covers.process(media_id, org_id)
    return {"result": found.result, "media_id": str(media_id) if media_id else None}
