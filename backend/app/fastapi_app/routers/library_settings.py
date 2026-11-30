"""The library's settings (FastAPI).

  GET /api/organizations/{org_id}/library/settings   library.view or org.manage_settings
  PUT /api/organizations/{org_id}/library/settings   org.manage_settings

The one setting so far is the library's MARC organization code (or ISIL),
which the MARC the library exports and harvesters collect uses to name it
(services/marc_crosswalk.to_marc). Changing it changes every such record, so
a database trigger moves every record's datestamp
(seeds/seed_library_triggers.py) and harvesters collect them all again.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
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
    return {"marc_org_code": row.marc_org_code if row else None}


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
    if row is None:
        row = LibrarySettings(organization_id=org_id)
        db.add(row)
    elif row.marc_org_code == body.marc_org_code:
        # Unchanged: saving again must not send every record to harvesters again.
        return _out(row)
    row.marc_org_code = body.marc_org_code
    row.updated_at = datetime.now(timezone.utc)
    row.updated_by = auth.user_id
    db.commit()
    logger.info("Library MARC organization code for org %s set to %r by user %s",
                org_id, body.marc_org_code, auth.user_id)
    return _out(row)
