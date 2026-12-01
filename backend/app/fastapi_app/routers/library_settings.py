"""The library's settings (FastAPI).

  GET /api/organizations/{org_id}/library/settings   library.view or org.manage_settings
  PUT /api/organizations/{org_id}/library/settings   org.manage_settings

The library's MARC organization code (or ISIL) names it in the MARC it
exports and harvesters collect (services/marc_crosswalk.to_marc). Changing it
changes every such record, so a database trigger moves every record's
datestamp (seeds/seed_library_triggers.py) and harvesters collect them all
again.

Requests from the public catalog: whether registered patrons may sign in to
it and request copies for the reading room (routers/discover_library_patron.py),
and what they are told when they do. Off until the library turns it on.

PUT changes only the settings sent.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import LibrarySettingsOut, LibrarySettingsUpdate
from app.models import LibrarySettings
from app.permissions import Permission

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_APP = "library"
_PATH = "/api/organizations/{org_id}/library/settings"


def _out(row: LibrarySettings | None) -> dict:
    return {
        "marc_org_code": row.marc_org_code if row else None,
        "catalog_requests_enabled": bool(row.catalog_requests_enabled) if row else False,
        "catalog_requests_note": row.catalog_requests_note if row else None,
        "hold_pickup_days": row.hold_pickup_days if row and row.hold_pickup_days else 7,
    }


@router.get(_PATH, response_model=LibrarySettingsOut, summary="Get the library's settings")
def get_library_settings(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW, Permission.ORG_MANAGE_SETTINGS)),
    db: Session = Depends(get_db),
):
    return _out(db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first())


@router.put(_PATH, response_model=LibrarySettingsOut, summary="Change the library's settings")
def update_library_settings(
    org_id: UUID,
    body: LibrarySettingsUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.ORG_MANAGE_SETTINGS)),
    db: Session = Depends(get_db),
):
    row = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first()
    existing = row is not None
    if row is None:
        row = LibrarySettings(organization_id=org_id, catalog_requests_enabled=False)
        db.add(row)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("catalog_requests_enabled", False) is None:
        raise HTTPException(status_code=422, detail="Say whether the catalog takes requests")
    if "hold_pickup_days" in changes and changes["hold_pickup_days"] is None:
        raise HTTPException(status_code=422, detail="Say how many days copies wait on the hold shelf")
    changed = {key for key, value in changes.items() if getattr(row, key) != value}
    if existing and not changed:
        # Unchanged: saving again must not send every record to harvesters again.
        return _out(row)
    for key in changed:
        setattr(row, key, changes[key])
    row.updated_at = datetime.now(timezone.utc)
    row.updated_by = auth.user_id
    db.commit()
    if "marc_org_code" in changed:
        logger.info("Library MARC organization code for org %s set to %r by user %s",
                    org_id, row.marc_org_code, auth.user_id)
    if "catalog_requests_enabled" in changed:
        logger.info("Library catalog requests for org %s turned %s by user %s",
                    org_id, "on" if row.catalog_requests_enabled else "off", auth.user_id)
    return _out(row)
