"""Batch edits of the Library's copies (FastAPI).

  POST /api/organizations/{org_id}/library/items/batch   library.edit

Takes the copies (by barcode, or by location, call numbers, material type
and status) and the changes. With ``apply`` false it says copy by copy
what would change and what can't; with ``apply`` true it changes every
copy it can, in one transaction, and says the same of what it did. The
first ``SHOWN`` copies are listed; the counts are of them all.
What may change and the rules: services/library_batch.py.
"""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import LibraryBatchRequest, LibraryBatchResult
from app.models import BIB_ITEM_FLAGS
from app.permissions import Permission
from app.services import library_batch, library_holdings, library_time
from app.services.library_batch import BatchRefused, Changes

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_APP = "library"
SHOWN = 500


def _uuid(value: str | None, what: str) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        raise BatchRefused(f"That {what} isn't this library's.") from None


def _changes(body: LibraryBatchRequest) -> Changes:
    sent = body.changes.model_dump(exclude_unset=True)
    changes = Changes()
    for key in ("location_id", "temporary_location_id", "material_type_id", "loan_type_id", "temporary_loan_type_id"):
        if key in sent:
            what = "shelving location" if "location" in key else library_batch.FIELDS[key].lower()
            changes.values[key] = _uuid(sent[key], what)
    if "status" in sent:
        changes.values["status"] = sent["status"]
    for flag in BIB_ITEM_FLAGS:
        if sent.get(flag) is not None:
            changes.flags[flag] = sent[flag]["set"]
            if sent[flag]["set"] and sent[flag].get("reason"):
                changes.reasons[flag] = sent[flag]["reason"]
    if sent.get("note") is not None:
        changes.note = sent["note"]
    return changes


@router.post(
    "/api/organizations/{org_id}/library/items/batch", response_model=LibraryBatchResult,
    summary="Change many copies at once",
)
def batch_edit(
    org_id: UUID,
    body: LibraryBatchRequest,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_EDIT)),
    db: Session = Depends(get_db),
):
    try:
        changes = _changes(body)
        library_batch.check_changes(db, org_id, changes)
        chosen = body.select
        items = library_batch.select(
            db, org_id, barcodes=chosen.barcodes, location_id=_uuid(chosen.location_id, "shelving location"),
            call_number_from=chosen.call_number_from, call_number_to=chosen.call_number_to,
            material_type_id=_uuid(chosen.material_type_id, "material type"), status=chosen.status,
        )
        if not items:
            raise BatchRefused("No copies are chosen.")
        today = library_time.today(db, org_id)
        if body.apply:
            outcomes = library_batch.apply(db, org_id, items, changes, user_id=auth.user_id,
                                           now=library_time.now(), today=today)
        else:
            outcomes = library_batch.preview(db, org_id, items, changes, today=today)
    except BatchRefused as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    changed = sum(1 for o in outcomes if o.changed)
    refused = sum(1 for o in outcomes if o.refused)
    # Said before the transaction ends: committing or rolling back expires
    # the copies, and the organization's row-level scope goes with it.
    result = {
        "copies": [
            {
                "item_id": str(o.item.item_id),
                "barcode": o.item.barcode,
                "title": o.item.holding.record.title,
                "call_number": library_holdings.effective_call_number(o.item, o.item.holding),
                "changes": [{"field": k, "before": b, "after": a} for k, (b, a) in o.changes.items()],
                "note_added": o.note_added and o.refused is None,
                "refused": o.refused,
            }
            for o in outcomes[:SHOWN]
        ],
        "total": len(outcomes),
        "changed": changed,
        "unchanged": len(outcomes) - changed - refused,
        "refused": refused,
        "applied": body.apply,
    }
    if body.apply:
        db.commit()
        logger.info("Library batch edit for org %s by user %s: %s copies changed, %s refused, of %s",
                    org_id, auth.user_id, changed, refused, len(outcomes))
    else:
        # A preview changes nothing (and lets go of the copies it locked).
        db.rollback()
    return result
