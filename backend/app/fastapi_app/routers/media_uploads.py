"""Large media uploads in parts, straight to object storage (FastAPI).

  POST /api/organizations/{organization_id}/media/uploads           start
       {filename, content_type, size} -> {upload, part_size, part_count}
  POST /api/organizations/{organization_id}/media/uploads/parts     sign parts
       {upload, part_numbers} -> {urls: {"1": url, ...}}
  POST /api/organizations/{organization_id}/media/uploads/complete  finish
       {upload, parts: [{part_number, etag}], title?, ...} -> the media (201)
  POST /api/organizations/{organization_id}/media/uploads/abort     cancel

All four need media.edit, as the regular upload does; ``upload`` is the
ticket from the first call, valid only for the person and organization it was
issued to. See services/multipart_uploads.py.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.auth import AuthContext, require_permission
from app.permissions import Permission

router = APIRouter(tags=["media"])

_BASE = "/api/organizations/{organization_id}/media/uploads"


class StartIn(BaseModel):
    filename: str = Field(..., min_length=1, max_length=1000)
    content_type: str | None = Field(None, max_length=255)
    size: int = Field(..., ge=1)


class PartsIn(BaseModel):
    upload: str = Field(..., max_length=4000)
    part_numbers: list[int] = Field(..., min_length=1, max_length=100)


class PartIn(BaseModel):
    part_number: int
    etag: str = Field(..., min_length=1, max_length=200)


class CompleteIn(BaseModel):
    upload: str = Field(..., max_length=4000)
    parts: list[PartIn] = Field(..., min_length=1, max_length=10_000)
    title: str | None = None
    description: str | None = None
    alt_text: str | None = None
    credit: str | None = None
    creator: str | None = None
    source: str | None = None
    copyright_status: str | None = None
    rights_statement: str | None = None
    license: str | None = None
    folder: str | None = None
    folder_id: str | None = None


class AbortIn(BaseModel):
    upload: str = Field(..., max_length=4000)


def _http(exc) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)})


@router.post(_BASE, status_code=201, response_model=dict, summary="Start a large media upload")
def start_upload(
    organization_id: UUID,
    body: StartIn,
    auth: AuthContext = Depends(require_permission(Permission.MEDIA_EDIT)),
    db: Session = Depends(get_db),
):
    from app.services import multipart_uploads as mu

    try:
        ticket, token = mu.start(
            db, str(organization_id), str(auth.user_id),
            filename=body.filename, content_type=body.content_type, size=body.size,
        )
    except mu.UploadError as exc:
        raise _http(exc) from None
    return {"upload": token, "part_size": ticket.part_size, "part_count": ticket.part_count}


@router.post(_BASE + "/parts", response_model=dict, summary="Sign URLs for parts of a large upload")
def sign_parts(
    organization_id: UUID,
    body: PartsIn,
    auth: AuthContext = Depends(require_permission(Permission.MEDIA_EDIT)),
    db: Session = Depends(get_db),
):
    from app.services import multipart_uploads as mu

    try:
        ticket = mu.decode_ticket(body.upload, organization_id, auth.user_id)
        urls = mu.part_urls(db, ticket, body.part_numbers)
    except mu.UploadError as exc:
        raise _http(exc) from None
    return {"urls": {str(n): url for n, url in urls.items()}}


@router.post(_BASE + "/complete", status_code=201, response_model=dict, summary="Finish a large media upload")
def complete_upload(
    organization_id: UUID,
    body: CompleteIn,
    auth: AuthContext = Depends(require_permission(Permission.MEDIA_EDIT)),
    db: Session = Depends(get_db),
):
    from app.fastapi_app.routers.media_library import _serialize_media, register_uploaded_media
    from app.models import Media
    from app.services import multipart_uploads as mu
    from app.services.uploads import MediaType

    try:
        ticket = mu.decode_ticket(body.upload, organization_id, auth.user_id)
    except mu.UploadError as exc:
        raise _http(exc) from None

    # A retry after a completion whose answer was lost gets the same media.
    existing = db.query(Media).filter(
        Media.organization_id == organization_id, Media.s3_key == ticket.key,
    ).first()
    if existing is not None:
        return _serialize_media(existing, db, user_id=str(auth.user_id))

    try:
        stored = mu.complete(db, ticket, [(p.part_number, p.etag) for p in body.parts])
    except mu.UploadError as exc:
        raise _http(exc) from None

    fields = body.model_dump(exclude={"upload", "parts"})
    media = register_uploaded_media(
        db, organization_id, auth.user_id,
        s3_key=ticket.key, filename=ticket.filename, file_size=stored,
        content_type=ticket.content_type, media_type=MediaType(ticket.media_type), fields=fields,
    )
    return _serialize_media(media, db, user_id=str(auth.user_id))


@router.post(_BASE + "/abort", status_code=204, summary="Cancel a large media upload")
def abort_upload(
    organization_id: UUID,
    body: AbortIn,
    auth: AuthContext = Depends(require_permission(Permission.MEDIA_EDIT)),
    db: Session = Depends(get_db),
):
    from app.services import multipart_uploads as mu

    try:
        mu.abort(db, mu.decode_ticket(body.upload, organization_id, auth.user_id))
    except mu.UploadError as exc:
        raise _http(exc) from None
    return Response(status_code=204)
