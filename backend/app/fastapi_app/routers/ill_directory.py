"""Interlibrary loan (Library, FastAPI): the directory as a spreadsheet.

Under /api/organizations/{org_id}/ill/directory:

  GET   /export    every library, as a CSV file           ill.manage
  POST  /load      libraries from such a file             ill.manage

A file is loaded all or nothing. With dry_run (the default) it isn't: what
loading it would do is said, and what is wrong with it, line by line. What
and why: services/ill_directory.py.
"""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.ill import IllDirectoryLoad
from app.permissions import Permission
from app.services import ill_directory, library_csv, library_time

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/organizations/{org_id}/ill/directory", tags=["interlibrary loan"])

_MANAGE = require_app_permission("library", Permission.ILL_MANAGE)


@router.get("/export", response_class=Response, summary="The libraries, as a spreadsheet",
            responses={200: {"content": {"text/csv": {}}}})
def export_directory(org_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    today = library_time.today(db, org_id)
    return Response(
        content=library_csv.BOM + ill_directory.write(db, org_id), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="libraries-{today.isoformat()}.csv"'})


@router.post("/load", response_model=IllDirectoryLoad, summary="Add and change libraries from a spreadsheet (preview first)")
async def load_directory(
    org_id: UUID, file: UploadFile = File(...), dry_run: bool = Form(True), auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    data = await file.read(ill_directory.MAX_BYTES + 1)

    def load() -> dict:
        try:
            out = ill_directory.load(db, org_id, data, auth.user_id, dry_run=dry_run)
            if dry_run or out["problems"]:
                db.rollback()
            else:
                db.commit()
            return out
        except library_csv.FileRefused as refused:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(refused)) from None
        except IntegrityError as exc:
            db.rollback()
            raise integrity_http_error(
                exc, "One of these libraries was added or changed here meanwhile. Check the file again") from None

    out = await run_in_threadpool(load)
    if not dry_run:
        if out["problems"]:
            raise HTTPException(status_code=422, detail="Something in the file is wrong, so nothing was changed. Check it first")
        logger.info("Interlibrary loan directory loaded for org %s by user %s: %s added, %s changed", org_id, auth.user_id,
                    out["add"], out["change"])
    return out
