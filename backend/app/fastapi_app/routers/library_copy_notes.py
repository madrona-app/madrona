"""Notes about the library's own copy of a record (FastAPI).

Where the copy came from, who owned it, how it is bound, what marks it and
what was done to it: MARC 541, 561, 562, 563 and 583 (models.BibCopyNote).
A note may be narrowed to one holding or one item of the record. Private
notes are for staff only; the public catalog, its search and harvesting see
the rest (services/library_copy_notes).

The notes come back with the record (GET .../records/{record_id}). Routes,
under /api/organizations/{org_id}/library/records/{record_id}:
  POST   /copy-notes                  library.edit
  PATCH  /copy-notes/{copy_note_id}   library.edit
  DELETE /copy-notes/{copy_note_id}   library.edit
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.common import MessageResponse
from app.fastapi_app.schemas.library import BibCopyNoteCreate, BibCopyNoteOut, BibCopyNoteUpdate
from app.models import BIB_COPY_NOTE_PRIVATE_BY_DEFAULT, BibCopyNote, BibHolding, BibItem
from app.permissions import Permission
from app.services.validation_utils import parse_uuid_or_raise

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/records/{record_id}/copy-notes"


def _scope(db: Session, org_id: UUID, record_id: UUID, holding_id: str | None, item_id: str | None):
    """The holding or item a note is narrowed to, which must be the record's own."""
    if holding_id:
        hid = parse_uuid_or_raise(holding_id, "holding_id")
        found = db.query(BibHolding.holding_id).filter(
            BibHolding.holding_id == hid, BibHolding.bib_record_id == record_id,
            BibHolding.organization_id == org_id,
        ).first()
        if not found:
            raise HTTPException(status_code=400, detail="That holding is not one of this record's")
        return hid, None
    if item_id:
        iid = parse_uuid_or_raise(item_id, "item_id")
        found = db.query(BibItem.item_id).join(BibHolding, BibHolding.holding_id == BibItem.holding_id).filter(
            BibItem.item_id == iid, BibHolding.bib_record_id == record_id, BibItem.organization_id == org_id,
        ).first()
        if not found:
            raise HTTPException(status_code=400, detail="That item is not one of this record's")
        return None, iid
    return None, None


def _get_note(db: Session, org_id: UUID, record_id: UUID, note_id: UUID) -> BibCopyNote:
    note = db.query(BibCopyNote).filter(
        BibCopyNote.copy_note_id == note_id, BibCopyNote.bib_record_id == record_id,
        BibCopyNote.organization_id == org_id,
    ).first()
    if not note:
        raise HTTPException(status_code=404, detail="Copy note not found")
    return note


def _out(db: Session, org_id: UUID, record_id: UUID, note_id: UUID) -> dict:
    from app.fastapi_app.routers.library import _get_record, _paths, serialize_copy_notes

    record = _get_record(db, org_id, record_id, detail=True)
    for n in serialize_copy_notes(record, _paths(db, org_id)):
        if n["copy_note_id"] == str(note_id):
            return n
    raise HTTPException(status_code=404, detail="Copy note not found")


@router.post(_BASE, status_code=201, response_model=BibCopyNoteOut, summary="Add a note about the library's copy")
def add_copy_note(
    org_id: UUID,
    record_id: UUID,
    body: BibCopyNoteCreate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    from app.fastapi_app.routers.library import _get_record, _touch

    record = _get_record(db, org_id, record_id)
    holding_id, item_id = _scope(db, org_id, record_id, body.holding_id, body.item_id)
    last = db.query(func.max(BibCopyNote.display_order)).filter(BibCopyNote.bib_record_id == record_id).scalar()
    note = BibCopyNote(
        organization_id=org_id, bib_record_id=record_id, holding_id=holding_id, item_id=item_id,
        note_type=body.note_type, text=body.text, materials_specified=body.materials_specified,
        is_private=body.is_private if body.is_private is not None
        else body.note_type in BIB_COPY_NOTE_PRIVATE_BY_DEFAULT,
        display_order=(last or 0) + 1, created_by_id=auth.user_id, updated_by_id=auth.user_id,
    )
    db.add(note)
    _touch(record, auth)
    db.commit()
    return _out(db, org_id, record_id, note.copy_note_id)


@router.patch(_BASE + "/{copy_note_id}", response_model=BibCopyNoteOut, summary="Change a note about the library's copy")
def update_copy_note(
    org_id: UUID,
    record_id: UUID,
    copy_note_id: UUID,
    body: BibCopyNoteUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timezone

    from app.fastapi_app.routers.library import _get_record, _touch

    record = _get_record(db, org_id, record_id)
    note = _get_note(db, org_id, record_id, copy_note_id)
    sent = body.model_fields_set
    for field in ("note_type", "text", "materials_specified", "is_private"):
        if field in sent:
            setattr(note, field, getattr(body, field))
    if "holding_id" in sent or "item_id" in sent:
        # Either one sent sets the scope: the other is cleared, and both empty
        # means the note is about the library's copy of the record.
        note.holding_id, note.item_id = _scope(db, org_id, record_id, body.holding_id, body.item_id)
    note.updated_by_id = auth.user_id
    note.updated_at = datetime.now(timezone.utc)
    _touch(record, auth)
    db.commit()
    return _out(db, org_id, record_id, copy_note_id)


@router.delete(_BASE + "/{copy_note_id}", response_model=MessageResponse, summary="Remove a note about the library's copy")
def delete_copy_note(
    org_id: UUID,
    record_id: UUID,
    copy_note_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    from app.fastapi_app.routers.library import _get_record, _touch

    record = _get_record(db, org_id, record_id)
    db.delete(_get_note(db, org_id, record_id, copy_note_id))
    _touch(record, auth)
    db.commit()
    return {"message": "Copy note removed"}
