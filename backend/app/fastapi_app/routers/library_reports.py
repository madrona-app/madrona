"""The library's ready-made reports, and its saved reports (FastAPI).

  GET /api/organizations/{org_id}/library/reports          library.view
      The reports, each with what it takes and the permission it needs.
  GET /api/organizations/{org_id}/library/reports/{key}    the report's permission
      format=json (default: the first 500 rows and how many there are), csv,
      excel, pdf or html (an accessible web page), with all the rows; start
      and end (a period), location_id (that location and those within it),
      min_days, kinds (missing, lost, damaged, withdrawn), as the report takes;
      period (this_month, last_month, ...: worked out on the library's day,
      instead of start and end); view (JSON: columns, sort, descending,
      filters), the library's view of it.

  Saved reports, under /api/organizations/{org_id}/library/saved-reports:
  GET               the saved reports of the reports the user may run
  POST              save one                   its report's permission
  PATCH/DELETE /{id}                           its report's permission
  GET  /{id}/run    run it, format as above     its report's permission

What each report is: services/library_reports.py; the files, every row and
column: services/library_report_files.py; views and saved reports:
services/library_report_views.py. Each route takes its own report's
permission, so a report about loans or patrons needs
library.circulation.view, and one about copies library.view.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.integrity_errors import integrity_http_error
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import (
    LibraryReportListResponse,
    LibraryReportOut,
    LibrarySavedReportCreate,
    LibrarySavedReportList,
    LibrarySavedReportOut,
    LibrarySavedReportUpdate,
)
from app.models import LibrarySavedReport, Organization, ShelvingLocation, User
from app.permissions import Permission
from app.services import (
    library_reads,
    library_report_files,
    library_report_views,
    library_reports,
    library_sharing,
    library_time,
)
from app.services.library_locations import location_paths
from app.services.library_reports import ReportRefused
from app.services.report_export import FORMAT_INFO

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/reports"
_SAVED = "/api/organizations/{org_id}/library/saved-reports"
_NAME_TAKEN = "Another saved report in this library has that name"
Format = Literal["json", "csv", "excel", "pdf", "html"]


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


def _answer(db: Session, org_id: UUID, auth: AuthContext, key: str, full: library_reports.Report,
            view: library_report_views.View, format: str, stem: str):
    """The report, as ``view`` has it, on screen or as a file; logged where
    it shows patrons (services/library_report_views.py)."""
    try:
        report = library_report_views.apply(full, view)
    except ReportRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    pid = library_reports.PATRON_ID
    shows_patrons = library_report_views.names_patrons(report)
    if format == "json":
        shown = report.rows[:library_reports.SHOWN]
        out = {
            "key": key, "title": report.title, "subtitle": report.subtitle,
            "columns": report.columns, "rows": [{k: v for k, v in r.items() if k != pid} for r in shown],
            "total": len(report.rows), "note": report.note, "all_columns": full.columns,
        }
        patrons = [r.get(pid) for r in shown] if shows_patrons else []
        return library_reads.shown(db, org_id, auth.user_id, patrons, "reports", out)
    stamp = library_time.today(db, org_id).isoformat()
    ext, media_type = FORMAT_INFO[format]
    content = _file(db, org_id, report, format)
    if shows_patrons:
        # A file naming patrons leaves the library: logged
        # (services/library_sharing.py), and who was given it
        # (services/library_reads.py).
        library_sharing.log_export(
            db, org_id, what=f"Report: {report.title} ({ext.upper()})", user_id=auth.user_id,
            now=library_time.now(), patrons=len({r.get(pid) for r in report.rows if r.get(pid)}),
        )
        library_reads.shown(db, org_id, auth.user_id, [r.get(pid) for r in report.rows], "reports", None)
    return Response(
        content=content, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{stem}-{stamp}.{ext}"'},
    )


def _view(raw: str | None) -> library_report_views.View:
    if not raw:
        return library_report_views.View()
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail="The view isn't JSON.") from None
    try:
        return library_report_views.view_from(data)
    except ReportRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _handler(definition: library_reports.Definition):
    def run_report(
        org_id: UUID,
        format: Format = Query("json"),
        start: date | None = Query(None, description="First day of the period (default: the month's first)"),
        end: date | None = Query(None, description="Last day of the period (default: today)"),
        location_id: UUID | None = Query(None, description="This location and those within it"),
        min_days: int | None = Query(None, ge=1, le=3650, description="Overdue at least this many days"),
        kinds: list[Literal["missing", "lost", "damaged", "withdrawn"]] | None = Query(None),
        period: Literal["this_month", "last_month", "this_year", "last_year", "last_30_days",
                        "last_12_months"] | None = Query(None, description="A moving period, instead of start and end"),
        view: str | None = Query(None, max_length=8000, description="JSON: columns, sort, descending, filters"),
        auth: AuthContext = Depends(require_app_permission(_APP, definition.permission)),
        db: Session = Depends(get_db),
    ):
        if period is not None:
            start, end = library_report_views.period_dates(period, library_time.today(db, org_id))
        params = library_reports.Params(start=start, end=end, location_id=location_id, min_days=min_days,
                                        kinds=list(kinds or []))
        chosen = _view(view)
        try:
            report = library_reports.run(db, org_id, definition.key, params)
        except ReportRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return _answer(db, org_id, auth, definition.key, report, chosen, format, definition.key)

    run_report.__name__ = f"library_report_{definition.key.replace('-', '_')}"
    return run_report


for _definition in library_reports.REPORTS.values():
    router.add_api_route(
        f"{_BASE}/{_definition.key}", _handler(_definition), methods=["GET"],
        response_model=LibraryReportOut, summary=_definition.title,
    )


# ---------------------------------------------------------------------------
# Saved reports
# ---------------------------------------------------------------------------

def _granted(db: Session, auth: AuthContext, org_id: UUID):
    """Whether the user may run a report needing a permission, as the
    report's own route would decide."""
    from app.services.rbac_service import get_user_permissions, is_platform_admin, with_app_roles

    if is_platform_admin(auth.user_id, session=db) and not auth.role_override:
        return lambda permission: True
    keys = with_app_roles(get_user_permissions(auth.user_id, org_id, session=db), auth.user_id, org_id, session=db)
    return lambda permission: permission.value in keys


def _definition(key: str) -> library_reports.Definition:
    definition = library_reports.REPORTS.get(key)
    if definition is None:
        raise HTTPException(status_code=422, detail="There is no such report.")
    return definition


def _may(db: Session, auth: AuthContext, org_id: UUID, definition: library_reports.Definition) -> None:
    if not _granted(db, auth, org_id)(definition.permission):
        raise HTTPException(status_code=403, detail={
            "code": "forbidden", "message": f"This report requires {definition.permission.value}",
        })


def _saved(db: Session, org_id: UUID, saved_id: UUID, *, lock: bool = False) -> LibrarySavedReport:
    query = db.query(LibrarySavedReport).filter(
        LibrarySavedReport.organization_id == org_id, LibrarySavedReport.saved_report_id == saved_id,
    )
    found = (query.with_for_update() if lock else query).first()
    if found is None:
        raise HTTPException(status_code=404, detail="Saved report not found")
    return found


def _params(db: Session, org_id: UUID, s: LibrarySavedReport) -> library_reports.Params:
    """The report's options as the saved report has them, its period worked
    out on the library's day."""
    start = end = None
    if s.period is not None:
        start, end = library_report_views.period_dates(s.period, library_time.today(db, org_id), s.start_on, s.end_on)
    return library_reports.Params(start=start, end=end, location_id=s.location_id, min_days=s.min_days,
                                  kinds=list(s.kinds or []))


def _view_of(s: LibrarySavedReport) -> library_report_views.View:
    return library_report_views.View(
        columns=list(s.columns or []), sort=s.sort, descending=bool(s.descending), filters=list(s.filters or []),
    )


def _out(db: Session, org_id: UUID, rows: list[LibrarySavedReport]) -> list[dict]:
    users = {u for s in rows for u in (s.created_by, s.updated_by) if u}
    names = {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(users))
    } if users else {}
    paths = location_paths(db, org_id) if any(s.location_id for s in rows) else {}
    out = []
    for s in rows:
        definition = library_reports.REPORTS.get(s.report_key)
        out.append({
            "saved_report_id": str(s.saved_report_id), "name": s.name, "report_key": s.report_key,
            "report_title": definition.title if definition else s.report_key,
            "period": s.period, "period_label": library_report_views.PERIODS.get(s.period) if s.period else None,
            "start": s.start_on, "end": s.end_on,
            "location_id": str(s.location_id) if s.location_id else None,
            "location": paths[s.location_id].path if s.location_id in paths else None,
            "min_days": s.min_days, "kinds": list(s.kinds or []),
            "view": {"columns": list(s.columns or []), "sort": s.sort, "descending": bool(s.descending),
                     "filters": list(s.filters or [])},
            "created_at": s.created_at, "created_by": names.get(s.created_by),
            "updated_at": s.updated_at, "updated_by": names.get(s.updated_by),
        })
    return out


def _settle(db: Session, org_id: UUID, s: LibrarySavedReport, definition: library_reports.Definition) -> None:
    """Make the saved report's options fit its report, and check its view
    against the report's columns by running it once."""
    takes = set(definition.params)
    if "period" in takes:
        if s.period is None:
            s.period = "this_month"
        if s.period != "dates":
            s.start_on = s.end_on = None
        elif s.start_on is None or s.end_on is None or s.end_on < s.start_on:
            raise HTTPException(status_code=422, detail="Choose a first day on or before the last day.")
    elif s.period is not None or s.start_on is not None or s.end_on is not None:
        raise HTTPException(status_code=422, detail=f"{definition.title} isn't over a period.")
    if s.location_id is not None:
        if "location" not in takes:
            raise HTTPException(status_code=422, detail=f"{definition.title} isn't by location.")
        if db.query(ShelvingLocation.location_id).filter(
            ShelvingLocation.organization_id == org_id, ShelvingLocation.location_id == s.location_id,
        ).first() is None:
            raise HTTPException(status_code=422, detail="That shelving location isn't this library's.")
    if s.min_days is not None and "min_days" not in takes:
        raise HTTPException(status_code=422, detail=f"{definition.title} isn't about how overdue.")
    if "kinds" in takes:
        if not s.kinds:
            s.kinds = ["missing", "lost"]
    elif s.kinds:
        raise HTTPException(status_code=422, detail=f"{definition.title} isn't about missing or lost copies.")
    try:
        report = library_reports.run(db, org_id, definition.key, _params(db, org_id, s))
        library_report_views.check(_view_of(s), report.columns)
    except ReportRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _location(raw: str | None) -> UUID | None:
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail="That shelving location isn't this library's.") from None


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise integrity_http_error(exc, _NAME_TAKEN) from None


def _check_name(db: Session, org_id: UUID, name: str, own_id: UUID | None = None) -> None:
    query = db.query(LibrarySavedReport.saved_report_id).filter(
        LibrarySavedReport.organization_id == org_id, func.lower(LibrarySavedReport.name) == name.lower(),
    )
    if own_id is not None:
        query = query.filter(LibrarySavedReport.saved_report_id != own_id)
    if query.first() is not None:
        raise HTTPException(status_code=409, detail=_NAME_TAKEN)


@router.get(_SAVED, response_model=LibrarySavedReportList, summary="The library's saved reports")
def list_saved_reports(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    """By name: those of the reports the user may run."""
    may = _granted(db, auth, org_id)
    rows = [
        s for s in db.query(LibrarySavedReport).filter(LibrarySavedReport.organization_id == org_id)
        .order_by(func.lower(LibrarySavedReport.name), LibrarySavedReport.saved_report_id)
        if s.report_key in library_reports.REPORTS and may(library_reports.REPORTS[s.report_key].permission)
    ]
    return {"items": _out(db, org_id, rows)}


@router.post(_SAVED, status_code=201, response_model=LibrarySavedReportOut, summary="Save a report")
def create_saved_report(
    org_id: UUID, body: LibrarySavedReportCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    definition = _definition(body.report_key)
    _may(db, auth, org_id, definition)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Give the saved report a name.")
    _check_name(db, org_id, name)
    now = datetime.now(timezone.utc)
    s = LibrarySavedReport(
        organization_id=org_id, name=name, report_key=definition.key, period=body.period,
        start_on=body.start if body.period == "dates" else None, end_on=body.end if body.period == "dates" else None,
        location_id=_location(body.location_id), min_days=body.min_days, kinds=list(body.kinds),
        columns=list(body.view.columns), sort=body.view.sort, descending=body.view.descending,
        filters=[f.model_dump() for f in body.view.filters],
        created_at=now, created_by=auth.user_id, updated_at=now, updated_by=auth.user_id,
    )
    _settle(db, org_id, s, definition)
    db.add(s)
    db.flush()
    out = _out(db, org_id, [s])[0]
    _commit(db)
    return out


@router.patch(_SAVED + "/{saved_id}", response_model=LibrarySavedReportOut, summary="Change a saved report")
def update_saved_report(
    org_id: UUID, saved_id: UUID, body: LibrarySavedReportUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    s = _saved(db, org_id, saved_id, lock=True)
    definition = _definition(s.report_key)
    _may(db, auth, org_id, definition)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        name = (changes["name"] or "").strip()
        if not name:
            raise HTTPException(status_code=422, detail="Give the saved report a name.")
        _check_name(db, org_id, name, own_id=s.saved_report_id)
        s.name = name
    if "period" in changes:
        s.period = changes["period"]
    if "start" in changes or "end" in changes or "period" in changes:
        dates = s.period == "dates"
        s.start_on = changes.get("start", s.start_on) if dates else None
        s.end_on = changes.get("end", s.end_on) if dates else None
    if "location_id" in changes:
        s.location_id = _location(changes["location_id"])
    if "min_days" in changes:
        s.min_days = changes["min_days"]
    if "kinds" in changes:
        s.kinds = list(changes["kinds"] or [])
    if "view" in changes and body.view is not None:
        s.columns, s.sort, s.descending = list(body.view.columns), body.view.sort, body.view.descending
        s.filters = [f.model_dump() for f in body.view.filters]
    _settle(db, org_id, s, definition)
    s.updated_at, s.updated_by = datetime.now(timezone.utc), auth.user_id
    db.flush()
    out = _out(db, org_id, [s])[0]
    _commit(db)
    return out


@router.delete(_SAVED + "/{saved_id}", response_model=MessageResponse, summary="Delete a saved report")
def delete_saved_report(
    org_id: UUID, saved_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    s = _saved(db, org_id, saved_id)
    _may(db, auth, org_id, _definition(s.report_key))
    db.delete(s)
    db.commit()
    return {"message": "Saved report deleted"}


def _stem(name: str, fallback: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]
    return stem or fallback


@router.get(_SAVED + "/{saved_id}/run", response_model=LibraryReportOut, summary="Run a saved report")
def run_saved_report(
    org_id: UUID, saved_id: UUID,
    format: Format = Query("json"),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    """The saved report, as it was saved, its period worked out today."""
    s = _saved(db, org_id, saved_id)
    definition = _definition(s.report_key)
    _may(db, auth, org_id, definition)
    try:
        report = library_reports.run(db, org_id, definition.key, _params(db, org_id, s))
    except ReportRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    report.title, report.subtitle = s.name, f"{definition.title}. {report.subtitle}"
    return _answer(db, org_id, auth, definition.key, report, _view_of(s), format, _stem(s.name, definition.key))
