"""Staff shown patrons' details (FastAPI): the log of who saw whose, and what.

Under /api/organizations/{org_id}/library, for the library's administrators
(library.manage):

  GET  /patron-reads         newest day first; ?format=csv for a file
  GET  /patron-reads/staff   the staff the log names, for its filter

What is logged and why: services/library_reads.py. Seeing the log names
patrons too, so it is logged ("reads"); a file of it is also logged as
patron data downloaded (services/library_sharing.py).
"""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import LibraryPatronReadList, LibraryPatronReadStaffList
from app.models import LIBRARY_PATRON_READ_WHAT, LibraryPatron, LibraryPatronRead, User
from app.permissions import Permission
from app.services import library_csv, library_patrons, library_reads, library_sharing, library_time

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/patron-reads"
_MANAGE = require_app_permission(_APP, Permission.LIBRARY_MANAGE)
# The most rows a file of the log holds.
MAX_FILE_ROWS = 50_000


def _filtered(db: Session, org_id: UUID, patron_id, user_id, what, start, end):
    R = LibraryPatronRead
    query = db.query(R).filter(R.organization_id == org_id)
    if patron_id is not None:
        query = query.filter(R.patron_id == patron_id)
    if user_id is not None:
        query = query.filter(R.user_id == user_id)
    if what is not None:
        query = query.filter(R.what == what)
    if start is not None:
        query = query.filter(R.day >= start)
    if end is not None:
        query = query.filter(R.day <= end)
    return query


def _rows(db: Session, rows: list[LibraryPatronRead]) -> list[dict]:
    user_ids = {r.user_id for r in rows if r.user_id is not None}
    names = {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(user_ids))
    } if user_ids else {}
    patron_ids = {r.patron_id for r in rows if r.patron_id is not None}
    patrons = {
        p.patron_id: p for p in db.query(LibraryPatron).filter(LibraryPatron.patron_id.in_(patron_ids))
    } if patron_ids else {}
    out = []
    for r in rows:
        patron = patrons.get(r.patron_id)
        out.append({
            "read_id": str(r.read_id), "day": r.day,
            "user_id": str(r.user_id) if r.user_id else None, "by": names.get(r.user_id),
            "patron_id": str(r.patron_id) if r.patron_id else None,
            "patron": library_patrons.display_name(patron) if patron is not None else None,
            "card_number": patron.card_number if patron is not None else None,
            "what": r.what, "what_label": library_reads.LABELS[r.what], "times": r.times,
        })
    return out


def _csv(rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["Day", "Staff member", "Patron", "Card number", "What", "Times"])
    for r in rows:
        writer.writerow([
            r["day"].isoformat(),
            library_csv.escape(r["by"] or "A deleted user"),
            library_csv.escape(r["patron"] or "A deleted patron"),
            library_csv.escape(r["card_number"] or ""),
            r["what_label"],
            r["times"],
        ])
    return library_csv.BOM + buffer.getvalue()


@router.get(_BASE, response_model=LibraryPatronReadList, summary="Who saw patrons' details")
def list_patron_reads(
    org_id: UUID,
    patron_id: UUID | None = Query(None),
    user_id: UUID | None = Query(None, description="The member of staff"),
    what: str | None = Query(None, max_length=20, description="One of: " + ", ".join(LIBRARY_PATRON_READ_WHAT)),
    start: date | None = Query(None, description="From this day of the library's"),
    end: date | None = Query(None, description="To this day"),
    format: Literal["json", "csv"] = Query("json"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    """Newest day first: each member of staff shown a patron's details, what
    of them, and how many times that day. ``format=csv``: every row the
    filters find, up to 50,000, as a file."""
    if what is not None and what not in LIBRARY_PATRON_READ_WHAT:
        raise HTTPException(status_code=422, detail="Not something of a patron's the log records")
    if start is not None and end is not None and end < start:
        raise HTTPException(status_code=422, detail="The last day is before the first")
    R = LibraryPatronRead
    query = _filtered(db, org_id, patron_id, user_id, what, start, end)
    ordered = query.order_by(R.day.desc(), R.patron_id, R.what, R.read_id)
    if format == "csv":
        stamp = library_time.today(db, org_id).isoformat()
        rows = _rows(db, ordered.limit(MAX_FILE_ROWS).all())
        content = _csv(rows)
        patron_ids = library_reads.named_in(rows)
        # A file naming patrons leaves the library (services/library_sharing.py).
        library_sharing.log_export(
            db, org_id, what="Log of staff shown patrons' details (CSV)", user_id=auth.user_id,
            now=library_time.now(), patrons=len(set(patron_ids)),
        )
        library_reads.shown(db, org_id, auth.user_id, patron_ids, "reads", None)
        return Response(
            content=content, media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="patron-reads-{stamp}.csv"'},
        )
    total = query.count()
    rows = _rows(db, ordered.limit(limit).offset(offset).all())
    out = {"items": rows, "total": total, "kept_days": library_reads.kept_days(db, org_id)}
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(rows), "reads", out)


@router.get(_BASE + "/staff", response_model=LibraryPatronReadStaffList, summary="The staff the log names")
def list_patron_read_staff(org_id: UUID, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db)):
    R = LibraryPatronRead
    users = (
        db.query(User.user_id, User.display_name, User.email)
        .filter(User.user_id.in_(
            db.query(R.user_id).filter(R.organization_id == org_id, R.user_id.isnot(None)).distinct()
        ))
        .order_by(func.lower(func.coalesce(User.display_name, User.email)), User.user_id)
        .all()
    )
    return {"items": [{"user_id": str(u.user_id), "name": u.display_name or u.email} for u in users]}
