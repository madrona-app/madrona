"""Brief records made at the loan desk (FastAPI).

  POST /api/organizations/{org_id}/library/fast-add     library.create
  GET  /api/organizations/{org_id}/library/to-catalog   library.view

POST makes a brief record, its holding and the copy for a barcode no copy
has, hidden from the public catalog and waiting to be catalogued; the desk
then lends it as any copy. GET lists the brief records still waiting,
oldest first. A cataloguer finishes one through the record's own edit,
clearing ``needs_cataloging`` (routers/library.py).
What and why: services/library_fast_add.py.
"""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.library import LibraryFastAdd, LibraryFastAdded, LibraryToCatalogList
from app.models import User
from app.permissions import Permission
from app.services import library_fast_add
from app.services.library_fast_add import FastAddRefused

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library"


def _uuid(value: str | None, what: str) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        raise FastAddRefused(f"That {what} isn't this library's.") from None


@router.post(_BASE + "/fast-add", status_code=201, response_model=LibraryFastAdded,
             summary="Add a brief record for a copy at the desk")
def fast_add(
    org_id: UUID,
    body: LibraryFastAdd,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    try:
        item = library_fast_add.fast_add(
            db, org_id, barcode=body.barcode, title=body.title, author=body.author, call_number=body.call_number,
            record_type=body.record_type, location_id=_uuid(body.location_id, "shelving location"),
            material_type_id=_uuid(body.material_type_id, "material type"),
            loan_type_id=_uuid(body.loan_type_id, "loan type"), user_id=auth.user_id,
        )
        out = {
            "bib_record_id": str(item.holding.bib_record_id), "holding_id": str(item.holding_id),
            "item_id": str(item.item_id), "barcode": item.barcode, "title": item.holding.record.title,
        }
        db.commit()
    except FastAddRefused as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except IntegrityError as exc:
        # The same barcode added at another desk at the same moment.
        db.rollback()
        raise integrity_http_error(exc, f"A copy already has the barcode {body.barcode.strip()}.") from None
    logger.info("Library fast add for org %s by user %s: record %s", org_id, auth.user_id, out["bib_record_id"])
    return out


@router.get(_BASE + "/to-catalog", response_model=LibraryToCatalogList, summary="Brief records to catalog")
def to_catalog(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    records, total = library_fast_add.to_catalog(db, org_id)
    ids = {r.created_by_id for r in records} - {None}
    names = {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    } if ids else {}
    return {
        "items": [
            {
                "bib_record_id": str(r.bib_record_id),
                "title": r.title,
                "statement_of_responsibility": r.statement_of_responsibility,
                "record_type": r.record_type,
                "barcodes": sorted(i.barcode for h in r.holdings for i in h.items if i.barcode),
                "created_at": r.created_at,
                "created_by": names.get(r.created_by_id),
            }
            for r in records
        ],
        "total": total,
    }
