"""Spine and barcode labels for the Library's copies (FastAPI).

  GET  /api/organizations/{org_id}/library/labels/layouts   library.view
  POST /api/organizations/{org_id}/library/labels           library.view

POST takes the copies (by barcode, or those added in a period at a
location), what to print and on what sheet, and answers with the labels
it would print and how many sheets they take (``format=json``), or the
PDF to print (``format=pdf``). Making labels changes nothing.
What a label says and how it is laid out: services/library_labels.py.
"""

from __future__ import annotations

from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import LibraryLabelLayoutList, LibraryLabelsPreview, LibraryLabelsRequest
from app.models import Organization
from app.permissions import Permission
from app.services import library_labels, library_time
from app.services.library_labels import LAYOUTS, Layout, LabelsRefused

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/labels"
_VIEW = require_app_permission(_APP, Permission.LIBRARY_VIEW)


def _layout_out(layout: Layout) -> dict:
    return {**asdict(layout), "per_sheet": layout.per_sheet}


@router.get(_BASE + "/layouts", response_model=LibraryLabelLayoutList, summary="Label sheets")
def label_layouts(org_id: UUID, auth: AuthContext = Depends(_VIEW)):
    return {"items": [_layout_out(layout) for layout in LAYOUTS.values()]}


def _layout(body: LibraryLabelsRequest) -> Layout:
    if body.layout == "custom":
        if body.custom is None:
            raise LabelsRefused("Give the sheet's measurements.")
        layout = Layout(key="custom", name="Measured sheet", **body.custom.model_dump())
        layout.check()
        return layout
    layout = LAYOUTS.get(body.layout)
    if layout is None:
        raise LabelsRefused("Choose a label sheet from the list, or measure your own.")
    return layout


@router.post(
    _BASE, response_model=LibraryLabelsPreview, summary="Labels for copies",
    responses={200: {"content": {"application/pdf": {}}}},
)
def make_labels(
    org_id: UUID, body: LibraryLabelsRequest, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    try:
        layout = _layout(body)
        if (body.barcodes is None) == (body.added is None):
            raise LabelsRefused("Choose the copies: by barcode, or those added in a period.")
        if body.barcodes is not None:
            items = library_labels.by_barcodes(db, org_id, body.barcodes)
        else:
            location_id = None
            if body.added.location_id:
                try:
                    location_id = UUID(body.added.location_id)
                except ValueError:
                    raise LabelsRefused("That shelving location isn't this library's.") from None
            items = library_labels.added(db, org_id, body.added.start, body.added.end, location_id)
        codes = library_labels.location_codes(db, org_id) if body.include_location_code else None
        labels = [library_labels.label_for(i, include_copy=body.include_copy, location_codes=codes) for i in items]
        if not labels:
            raise LabelsRefused("No copies were added then.")
        if body.start_at > layout.per_sheet:
            raise LabelsRefused(f"Start at a label from 1 to {layout.per_sheet}, the labels on a sheet.")
        count = len(labels) * body.per_copy
        if count > library_labels.MAX_LABELS:
            raise LabelsRefused(f"At most {library_labels.MAX_LABELS} labels at a time.")
        if body.format == "json":
            if body.kind == "barcode":
                library_labels.check_barcodes(labels, body.symbology)
            return {
                "labels": [{**asdict(lab), "item_id": str(lab.item_id)} for lab in labels],
                "count": count,
                "sheets": library_labels.sheets(count, layout, body.start_at),
                "layout": _layout_out(layout),
            }
        library = db.query(Organization.name).filter(Organization.organization_id == org_id).scalar() or ""
        pdf = library_labels.render(
            labels, layout, kind=body.kind, start_at=body.start_at, per_copy=body.per_copy,
            symbology=body.symbology, library=library, outline=body.outline,
        )
    except LabelsRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    today = library_time.today(db, org_id).isoformat()
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{body.kind}-labels-{today}.pdf"'},
    )
