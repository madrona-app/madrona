"""The library's settings (models.LibrarySettings).

One row per organization, made the first time a setting is saved; until then
every setting has its default. Read here so that no caller has to know that.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.models import LibrarySettings


def marc_org_code(db: Session, org_id: UUID) -> str | None:
    """The library's MARC organization code (or ISIL), or None if it has not
    said."""
    return db.query(LibrarySettings.marc_org_code).filter(LibrarySettings.organization_id == org_id).scalar()
