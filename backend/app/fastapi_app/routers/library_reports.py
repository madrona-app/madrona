"""The library's ready-made reports (FastAPI).

  GET /api/organizations/{org_id}/library/reports          library.view
      The reports, each with what it takes and the permission it needs.
  GET /api/organizations/{org_id}/library/reports/{key}    the report's permission
      format=json (default: the first 500 rows and how many there are), csv,
      excel, pdf or html (an accessible web page), with all the rows; start
      and end (a period), location_id (that location and those within it),
      min_days, kinds (missing, lost, damaged, withdrawn), as the report takes.

What each report is: services/library_reports.py; the files, every row and
column: services/library_report_files.py. Each route takes its own report's
permission, so a report about loans or patrons needs
library.circulation.view, and one about copies library.view.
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
from app.fastapi_app.schemas.library import LibraryReportListResponse, LibraryReportOut
from app.models import Organization
from app.permissions import Permission
from app.services import library_reads, library_report_files, library_reports, library_sharing, library_time
from app.services.report_export import FORMAT_INFO

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/reports"


@router.get(_BASE, response_model=LibraryReportListResponse, summary="The library's reports")
def list_reports(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
):
    return {"items": [
        {"key": d.key, "title": d.title, "description": d.description, "permission": d.permission.value,
         "params": list(d.params)}
        for d in library_reports.REPORTS.values()
    ]}


def _file(db: Session, org_id: UUID, report: library_reports.Report, format: str) -> bytes:
    library = db.query(Organization.name).filter(Organization.organization_id == org_id).scalar() or "Library"
    if format == "csv":
        return library_report_files.to_csv(report)
    if format == "excel":
        return library_report_files.to_xlsx(report, library)
    if format == "pdf":
        return library_report_files.to_pdf(report, library)
    from app.services.report_accessible import build_tabular_document, render_html

    described = " ".join(x for x in (report.subtitle, report.note) if x)
    return render_html(build_tabular_document(report.rows, report.columns, f"{library}: {report.title}", described))


def _handler(definition: library_reports.Definition):
    def run_report(
        org_id: UUID,
        format: Literal["json", "csv", "excel", "pdf", "html"] = Query("json"),
        start: date | None = Query(None, description="First day of the period (default: the month's first)"),
        end: date | None = Query(None, description="Last day of the period (default: today)"),
        location_id: UUID | None = Query(None, description="This location and those within it"),
        min_days: int | None = Query(None, ge=1, le=3650, description="Overdue at least this many days"),
        kinds: list[Literal["missing", "lost", "damaged", "withdrawn"]] | None = Query(None),
        auth: AuthContext = Depends(require_app_permission(_APP, definition.permission)),
        db: Session = Depends(get_db),
    ):
        params = library_reports.Params(start=start, end=end, location_id=location_id, min_days=min_days,
                                        kinds=list(kinds or []))
        try:
            report = library_reports.run(db, org_id, definition.key, params)
        except library_reports.ReportRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        pid = library_reports.PATRON_ID
        if format == "json":
            shown = report.rows[:library_reports.SHOWN]
            out = {
                "key": definition.key, "title": report.title, "subtitle": report.subtitle,
                "columns": report.columns, "rows": [{k: v for k, v in r.items() if k != pid} for r in shown],
                "total": len(report.rows), "note": report.note,
            }
            return library_reads.shown(db, org_id, auth.user_id, [r.get(pid) for r in shown], "reports", out)
        stamp = library_time.today(db, org_id).isoformat()
        ext, media_type = FORMAT_INFO[format]
        content = _file(db, org_id, report, format)
        if any(c["field"] == "card_number" for c in report.columns):
            # A file naming patrons leaves the library: logged
            # (services/library_sharing.py), and who was given it
            # (services/library_reads.py).
            library_sharing.log_export(
                db, org_id, what=f"Report: {report.title} ({ext.upper()})", user_id=auth.user_id,
                now=library_time.now(), patrons=len({r["card_number"] for r in report.rows if r.get("card_number")}),
            )
            library_reads.shown(db, org_id, auth.user_id, [r.get(pid) for r in report.rows], "reports", None)
        return Response(
            content=content, media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{definition.key}-{stamp}.{ext}"'},
        )

    run_report.__name__ = f"library_report_{definition.key.replace('-', '_')}"
    return run_report


for _definition in library_reports.REPORTS.values():
    router.add_api_route(
        f"{_BASE}/{_definition.key}", _handler(_definition), methods=["GET"],
        response_model=LibraryReportOut, summary=_definition.title,
    )
