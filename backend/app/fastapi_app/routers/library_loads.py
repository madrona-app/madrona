"""Copies and open loans loaded from another system (FastAPI).

  POST /api/organizations/{org_id}/library/items/load   library.create
  POST /api/organizations/{org_id}/library/loans/load   library.circulation.manage
  POST /api/organizations/{org_id}/library/loans/history/load   library.circulation.manage

Each takes a CSV file (multipart: file, dry_run default true). With dry_run
it says what loading the file would do and what is wrong with it, line by
line, for a whole export at once; without, it loads, all or nothing, a part
of at most 5,000 rows at a time (MAX_LOAD). A library moving here loads its
records (MARC), its patrons (/patrons/load), then its copies, then its open
loans, and, if it wants its statistics to reach back, its past loans (in
parts of at most 20,000 rows). What and why: services/library_copy_load.py,
services/library_loan_load.py, services/library_history_load.py.
"""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.library import LibraryCopyLoadOut, LibraryHistoryLoadOut, LibraryLoanLoadOut
from app.permissions import Permission
from app.services import library_copy_load, library_history_load, library_loan_load
from app.services.library_csv import FileRefused

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library"


def _run(db: Session, org_id: UUID, data: bytes, dry_run: bool, user_id: UUID | None, service, what: str) -> dict:
    try:
        plan = service.plan(db, org_id, data)
        if dry_run:
            return {"dry_run": True, **plan.out()}
        service.load(db, org_id, plan, user_id)
        # Before the commit, which ends the request's organization scope.
        out = {"dry_run": False, **plan.out()}
        db.commit()
    except FileRefused as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except IntegrityError as exc:
        # The same copies or loans loaded at the same moment from elsewhere.
        db.rollback()
        raise integrity_http_error(
            exc, f"Some of these {what} were added here meanwhile: preview the file again.",
        ) from None
    logger.info("Library %s load for org %s by user %s: %s added", what, org_id, user_id, out["create"])
    return out


@router.post(_BASE + "/items/load", response_model=LibraryCopyLoadOut,
             summary="Load copies from another system's file (preview first)")
async def load_copies(
    org_id: UUID,
    file: UploadFile = File(...),
    dry_run: bool = Form(True),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    """Preview (dry_run, the default) or load a CSV file of copies, each
    matched to a record already here by its record number, ISBN, LCCN or
    OCLC number. A barcode a copy here has is left alone. If any row is
    wrong nothing is loaded; the preview lists every problem by line."""
    data = await file.read(library_copy_load.MAX_BYTES + 1)
    return _run(db, org_id, data, dry_run, auth.user_id, library_copy_load, "copies")


@router.post(_BASE + "/loans/load", response_model=LibraryLoanLoadOut,
             summary="Load open loans from another system's file (preview first)")
async def load_loans(
    org_id: UUID,
    file: UploadFile = File(...),
    dry_run: bool = Form(True),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)),
    db: Session = Depends(get_db),
):
    """Preview (dry_run, the default) or load a CSV file of open loans: a
    patron's card number, a copy's barcode, when it was lent and when it is
    due. If any row is wrong nothing is loaded; the preview lists every
    problem by line, and warns of loans no circulation rule covers."""
    data = await file.read(library_loan_load.MAX_BYTES + 1)
    return _run(db, org_id, data, dry_run, auth.user_id, library_loan_load, "loans")


@router.post(_BASE + "/loans/history/load", response_model=LibraryHistoryLoadOut,
             summary="Load past loans from another system's file (preview first)")
async def load_loan_history(
    org_id: UUID,
    file: UploadFile = File(...),
    dry_run: bool = Form(True),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)),
    db: Session = Depends(get_db),
):
    """Preview (dry_run, the default) or load a CSV file of loans that had
    ended in the old system: a copy's barcode, when it was lent and when it
    came back, and if the file has them when it was due, the patron's card
    number, their category and how often it was renewed. They come in
    already anonymized: no patron is kept. If any row is wrong nothing is
    loaded; the preview lists every problem by line, and the loans of
    copies not here, which are skipped."""
    data = await file.read(library_history_load.MAX_BYTES + 1)
    return _run(db, org_id, data, dry_run, auth.user_id, library_history_load, "past loans")
