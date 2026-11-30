"""MARC import and export for Library (FastAPI).

  POST /api/organizations/{org_id}/library/import   library.create
      multipart: file (binary MARC 21 or MARCXML), dry_run (default true),
      duplicates ("skip", the default, or "create"). The preview changes
      nothing; see services/marc_import.py for what an import does.

  GET  /api/organizations/{org_id}/library/export   library.view
      format=marcxml (default) or marc; q and record_type filter as the record
      list does; ids= a comma-separated list instead. At most 10,000 records.

Both need the Library app on. The export honours field-level read
restrictions: a column the caller may not see is left out of the file, and so
are the MARC fields it came from (services/marc_crosswalk.to_marc). Import
honours write restrictions the same way the record form does.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import RecordType
from app.models import BibHolding, BibRecord, BibRecordName, BibRecordSubject
from app.permissions import Permission

router = APIRouter(tags=["library"])

_APP = "library"
_ENTITY = "bib_record"
MAX_EXPORT = 10_000


def _marc_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "marc_error", "message": str(exc)})


@router.post(
    "/api/organizations/{org_id}/library/import", response_model=dict,
    summary="Import MARC records (preview first)",
)
async def import_marc(
    org_id: UUID,
    file: UploadFile = File(...),
    dry_run: bool = Form(True),
    duplicates: Literal["skip", "create"] = Form("skip"),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_CREATE)),
    db: Session = Depends(get_db),
):
    """Preview (dry_run=true, the default) or import a file of MARC records."""
    from app.services import marc_crosswalk as mc
    from app.services import marc_import
    from app.services.field_access_service import get_write_restricted_fields

    data = await file.read(mc.MAX_BYTES + 1)
    try:
        if dry_run:
            return marc_import.preview(db, org_id, data)
        restricted = get_write_restricted_fields(
            _ENTITY, str(org_id), str(auth.user_id), session=db, role_override=auth.role_override, app_key=_APP,
        )
        result = marc_import.import_records(
            db, org_id, data, auth.user_id, duplicates=duplicates, write_restricted=set(restricted),
        )
    except mc.MARCError as exc:
        db.rollback()
        raise _marc_error(exc) from None
    db.commit()
    return {"dry_run": False, **result}


@router.get("/api/organizations/{org_id}/library/export", summary="Export library records as MARC")
def export_marc(
    org_id: UUID,
    format: Literal["marcxml", "marc"] = Query("marcxml"),
    q: str | None = Query(None, max_length=500),
    record_type: list[RecordType] | None = Query(None),
    language: list[str] | None = Query(None),
    subject: list[str] | None = Query(None),
    name: list[str] | None = Query(None),
    location: list[str] | None = Query(None),
    year_from: int | None = Query(None, ge=-9999, le=9999),
    year_to: int | None = Query(None, ge=-9999, le=9999),
    available: bool = Query(False),
    ids: str | None = Query(None, description="Comma-separated record ids, instead of the search and filters"),
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW)),
    db: Session = Depends(get_db),
):
    from app.fastapi_app.routers.library import database_matches, search_params
    from app.search.library import service as library_search
    from app.services import marc_crosswalk as mc
    from app.services.field_access_service import get_restricted_fields
    from app.services.library_copy_notes import ordered
    from app.services.library_locations import location_paths
    from app.services.library_settings import marc_org_code
    from app.services.validation_utils import parse_uuid_or_raise

    if ids:
        wanted = [parse_uuid_or_raise(i.strip(), "ids") for i in ids.split(",") if i.strip()]
        if len(wanted) > MAX_EXPORT:
            raise HTTPException(status_code=422, detail=f"Export at most {MAX_EXPORT:,} records at a time.")
        query = db.query(BibRecord).filter(BibRecord.organization_id == org_id, BibRecord.bib_record_id.in_(wanted))
    else:
        # Exactly what the list shows for the same search: through the search
        # index when it is up, the database otherwise.
        params = search_params(
            q=q, record_type=record_type, language=language, subject=subject, name=name, location=location,
            year_from=year_from, year_to=year_to, available=available,
        )
        try:
            found = library_search.matching_ids(params, org_id, "staff", MAX_EXPORT + 1)
            if len(found) > MAX_EXPORT:
                raise HTTPException(
                    status_code=422,
                    detail=f"That is more than {MAX_EXPORT:,} records; export at most {MAX_EXPORT:,} at a time. Narrow the search.",
                )
            query = db.query(BibRecord).filter(
                BibRecord.organization_id == org_id, BibRecord.bib_record_id.in_([UUID(i) for i in found]),
            )
        except library_search.LibrarySearchUnavailable:
            query = database_matches(db, org_id, params)
    total = query.count()
    if total > MAX_EXPORT:
        raise HTTPException(
            status_code=422,
            detail=f"That is {total:,} records; export at most {MAX_EXPORT:,} at a time. Narrow the search.",
        )
    records = (
        query.options(
            selectinload(BibRecord.holdings).selectinload(BibHolding.items),
            selectinload(BibRecord.name_links).selectinload(BibRecordName.name),
            selectinload(BibRecord.subject_links).selectinload(BibRecordSubject.subject),
            selectinload(BibRecord.copy_notes),
        )
        .order_by(BibRecord.title, BibRecord.created_at)
        .all()
    )
    hidden = get_restricted_fields(db, org_id, auth.user_id, _ENTITY, _APP, auth.role_override)
    paths = location_paths(db, org_id)
    org_code = marc_org_code(db, org_id)

    marc_records = []
    for record in records:
        names = [(link.name, link.role) for link in sorted(record.name_links, key=lambda x: x.display_order)]
        subjects = [link.subject for link in sorted(record.subject_links, key=lambda x: x.display_order)]
        holdings = []
        for h in record.holdings:
            where = paths.get(h.location_id) if h.location_id else None
            holdings.append(mc.HoldingData(
                location_code=where.code if where else None,
                location_name=where.path if where else None,
                call_number=h.call_number, public_note=h.public_note, staff_note=h.staff_note,
                items=[mc.ItemData(i.barcode, i.copy_number, i.enumeration) for i in h.items],
            ))
        marc_records.append(mc.to_marc(
            record, names, subjects, holdings, copy_notes=ordered(record.copy_notes), org_code=org_code,
            hidden=frozenset(hidden),
        ))

    try:
        content = mc.write_marc(marc_records) if format == "marc" else mc.write_marcxml(marc_records)
    except mc.MARCError as exc:
        raise _marc_error(exc) from None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    filename = f"library-records-{stamp}.{'mrc' if format == 'marc' else 'xml'}"
    return Response(
        content=content,
        media_type="application/marc" if format == "marc" else "application/marcxml+xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Record-Count": str(len(marc_records))},
    )
