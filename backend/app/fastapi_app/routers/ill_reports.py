"""Interlibrary loan (Library, FastAPI): its reports.

Under /api/organizations/{org_id}/ill:

  GET  /reports          what there are                      ill.view
  GET  /reports/{key}    one: the first 500 rows, or a file  ill.view

Someone who runs interlibrary loan gets every library's, or one's; anyone
else, of the libraries they work for. The reports: services/ill_reports.py.
"""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.ill_requests import IllReportList, IllReportOut
from app.permissions import Permission
from app.services import ill_libraries, ill_reports, library_time
from app.services.ill_reports import REPORTS, Report, Scope

router = APIRouter(tags=["interlibrary loan"])

_BASE = "/api/organizations/{org_id}/ill"
_VIEW = require_app_permission("library", Permission.ILL_VIEW)
LONGEST_YEARS = 11


def _about(report: Report) -> dict:
    return {"key": report.key, "title": report.title, "about": report.about, "period": report.period}


@router.get(_BASE + "/reports", response_model=IllReportList, summary="Interlibrary loan's reports")
def list_reports(org_id: UUID, auth: AuthContext = Depends(_VIEW)):
    return {"items": [_about(r) for r in REPORTS.values()]}


@router.get(_BASE + "/reports/{key}", response_model=IllReportOut, summary="An interlibrary loan report",
            responses={200: {"content": {"text/csv": {}}}})
def run_report(
    org_id: UUID, key: str,
    start: date | None = Query(None, description="The first day: 30 days ago, unless said"),
    end: date | None = Query(None, description="The last day: today, unless said"),
    library: UUID | None = Query(None, description="Only of this library"),
    format: Literal["json", "csv"] = Query("json"),
    auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    report = REPORTS.get(key)
    if report is None:
        raise HTTPException(status_code=404, detail="There's no such report")
    today = library_time.today(db, org_id)
    end = end or today
    start = start or date.fromordinal(end.toordinal() - 30)
    if start > end:
        raise HTTPException(status_code=422, detail="The last day is before the first")
    if end.year - start.year > LONGEST_YEARS or start.year < 1900 or end.year > 2200:
        raise HTTPException(status_code=422, detail=f"Choose at most {LONGEST_YEARS - 1} years")
    access = ill_libraries.access(db, org_id, auth.user_id)
    libraries = None if access.everything else access.works_for
    if library is not None:
        if ill_libraries.library(db, org_id, library) is None:
            raise HTTPException(status_code=404, detail="That library isn't in the directory")
        if not access.may_act_for(library):
            raise HTTPException(status_code=403, detail="That library isn't one of yours")
        libraries = {library}
    table = report.run(Scope(db, org_id, libraries, start, end))
    if format == "csv":
        days = f"{start.isoformat()}-to-{end.isoformat()}" if report.period else today.isoformat()
        return Response(content=ill_reports.to_csv(report, table), media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="interlibrary-loan-{report.key}-{days}.csv"'})
    return {
        **_about(report), "start": start, "end": end,
        "columns": [{"key": c.key, "label": c.label, "kind": c.kind} for c in report.columns],
        "rows": table.rows[:ill_reports.SHOWN], "totals": table.totals, "count": table.count,
    }
