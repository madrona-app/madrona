"""The library's settings (models.LibrarySettings).

One row per organization, made the first time a setting is saved; until then
every setting has its default. Read here so that no caller has to know that.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import LibrarySettings


def marc_org_code(db: Session, org_id: UUID) -> str | None:
    """The library's MARC organization code (or ISIL), or None if it has not
    said."""
    return db.query(LibrarySettings.marc_org_code).filter(LibrarySettings.organization_id == org_id).scalar()


@dataclass(frozen=True)
class CatalogAccounts:
    """What patrons may do in the public catalog. Signing in with a PIN,
    renewals, holds and requests count only while accounts are on."""

    accounts: bool = False
    pins: bool = False
    renewals: bool = False
    holds: bool = False
    requests: bool = False

    @classmethod
    def of(cls, row: LibrarySettings | None) -> CatalogAccounts:
        if row is None or not row.catalog_accounts_enabled:
            return cls()
        return cls(
            accounts=True,
            pins=bool(row.catalog_pins_enabled),
            renewals=bool(row.catalog_renewals_enabled),
            holds=bool(row.catalog_holds_enabled),
            requests=bool(row.catalog_requests_enabled),
        )


def catalog_accounts(db: Session, org_id: UUID) -> CatalogAccounts:
    return CatalogAccounts.of(
        db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first()
    )
