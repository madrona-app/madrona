"""Interlibrary loan (Library, FastAPI): what it prints.

Under /api/organizations/{org_id}/ill:

  GET   /print/sheets    the sheets of address labels       ill.view
  POST  /print           a PDF of some requests             ill.view

The list of what to find is for the library lending them; straps and labels
for either. A strap names the reader only for the borrowing library's own
staff. Printing changes nothing. What each looks like: services/ill_print.py.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.ill_requests import IllPrint, IllSheetList
from app.models import IllAttempt, IllRequest
from app.permissions import Permission
from app.services import ill_libraries, ill_print, ill_requests, library_time
from app.services.ill_print import LabelsRefused, Slip
from app.services.ill_requests import LENDER
from app.services.ill_search import FORMATS

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/organizations/{org_id}/ill"
_VIEW = require_app_permission("library", Permission.ILL_VIEW)


@router.get(_BASE + "/print/sheets", response_model=IllSheetList, summary="Sheets of address labels")
def sheets(org_id: UUID, auth: AuthContext = Depends(_VIEW)):
    return {"items": [{"key": s.key, "name": s.name, "per_sheet": s.per_sheet} for s in ill_print.SHEETS.values()]}


@router.post(_BASE + "/print", response_class=Response, summary="Print interlibrary loans",
             responses={200: {"content": {"application/pdf": {}}}})
def make_pdf(org_id: UUID, body: IllPrint, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    access = ill_libraries.access(db, org_id, auth.user_id)
    ids = list(dict.fromkeys(body.requests))
    found = {r.request_id: r for r in db.query(IllRequest).options(
        selectinload(IllRequest.borrower), selectinload(IllRequest.lender),
    ).filter(IllRequest.organization_id == org_id, IllRequest.request_id.in_(ids))
        if ill_requests.sides(r, access)}
    if len(found) < len(ids):
        raise HTTPException(status_code=404, detail="One of those requests isn't one of your libraries'")
    attempts = {(a.request_id, a.library_id): a for a in db.query(IllAttempt).filter(IllAttempt.request_id.in_(ids))}
    today = library_time.today(db, org_id)
    loan_days = ill_requests.settings_of(db, org_id).loan_days

    def slip(r: IllRequest) -> Slip:
        mine = ill_requests.sides(r, access)
        if r.lender is None:
            raise HTTPException(status_code=422, detail=f"No library is being asked for request {r.number} now")
        if body.kind == "list" and LENDER not in mine:
            raise HTTPException(status_code=422, detail=f"Request {r.number} isn't for your library to find")
        attempt = attempts.get((r.request_id, r.lender_id))
        return Slip(
            number=r.number, title=r.title, author=r.author, format=FORMATS.get(r.format, r.format),
            borrower=ill_print.place_of(r.borrower), lender=ill_print.place_of(r.lender),
            call_number=r.call_number, location=attempt.location if attempt else None,
            # Printed as it is sent: when it will be due.
            due_on=r.due_on or today + timedelta(days=r.lender.loan_days or loan_days),
            respond_by=attempt.respond_by if attempt is not None and attempt.status == "asked" else None,
            note=r.note, back=r.status in ("received", "returned"),
            # Only for its own staff: not for whoever runs interlibrary loan.
            reader=r.patron_name if body.reader and access.may_see_readers_of(r.borrower_id) else None,
        )

    slips = [slip(found[i]) for i in ids]
    db.commit()
    try:
        if body.kind == "list":
            pdf = ill_print.pick_list(slips, body.paper, today)
        elif body.kind == "straps":
            pdf = ill_print.straps(slips, body.paper)
        else:
            sheet = ill_print.SHEETS.get(body.sheet or "")
            if sheet is None:
                raise LabelsRefused("Choose a sheet of labels")
            pdf = ill_print.labels(slips, sheet, body.start_at)
    except LabelsRefused as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="interlibrary-loan-{body.kind}-{today.isoformat()}.pdf"'})
