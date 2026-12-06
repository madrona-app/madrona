"""The library's settings (FastAPI).

  GET /api/organizations/{org_id}/library/settings      library.view or org.manage_settings
  PUT /api/organizations/{org_id}/library/settings      library.manage or org.manage_settings
  GET /api/organizations/{org_id}/library/connections   library.view or org.manage_settings

The library's MARC organization code (or ISIL) names it in the MARC it
exports and harvesters collect (services/marc_crosswalk.to_marc). Changing it
changes every such record, so a database trigger moves every record's
datestamp (seeds/seed_library_triggers.py) and harvesters collect them all
again.

Patron accounts in the public catalog: whether registered patrons may sign
in to it and see their loans, holds and requests, and, with that on, sign
in with their card number and PIN and choose their PIN, renew loans, place
holds and request copies for the reading room there
(routers/discover_library_patron.py); what they are told when they request.
Each off until the library turns it on.

Notices to patrons by email (services/library_notices.py): when a copy is
ready to collect, before a loan is due, after it was due, when it is
declared lost; and what each ends with. Each off until the library turns it
on.

Fines (services/library_fines.py): the currency fines and charges are in,
and what a patron may owe before they can't borrow, renew or place holds.

Privacy (services/library_privacy.py): how many days after a loan ends, or
a hold closes, it stops naming the patron; null, never. By default, at the
next run. And how long the log of staff shown patrons' details keeps a day
(services/library_reads.py); null, for good. By default, a year.

Signing in to the catalog with an outside sign-in service (OpenID Connect):
its address (issuer), the client id and secret it gave the library, the name
patrons know it by, and whether it is on; the secret is kept encrypted and
never sent back, only whether one is kept; the redirect address to give the
service is said (services/library_patron_oidc.py).

PUT changes only the settings sent.

Connections: where other library systems (interlibrary loan, union
catalogs, cataloging clients) reach the public catalog, for staff to give
out: its page, OAI-PMH for harvesting (services/library_oai.py), SRU
(services/library_sru.py) and Z39.50 (app/z3950/) for searching; and
whether the catalog is public, without which none of them answers.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import LibraryConnectionsOut, LibrarySettingsOut, LibrarySettingsUpdate
from app.models import LibrarySettings, Organization
from app.permissions import Permission
from app.services import library_patron_oidc, library_privacy, library_reads

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_APP = "library"
_PATH = "/api/organizations/{org_id}/library/settings"
_CONNECTIONS = "/api/organizations/{org_id}/library/connections"


# What patrons may do in the public catalog, and how each is said when it
# changes.
_CATALOG_FLAGS = {
    "catalog_accounts_enabled": "patron accounts",
    "catalog_pins_enabled": "PINs",
    "catalog_renewals_enabled": "renewals",
    "catalog_holds_enabled": "holds",
    "catalog_requests_enabled": "requests",
    "catalog_oidc_enabled": "signing in with another service",
}
_OIDC_TEXT = ("catalog_oidc_label", "catalog_oidc_issuer", "catalog_oidc_client_id")
_UNSET = object()


def _out(row: LibrarySettings | None, slug: str | None = None) -> dict:
    return {
        "marc_org_code": row.marc_org_code if row else None,
        **{flag: bool(getattr(row, flag)) if row else False for flag in _CATALOG_FLAGS},
        **{name: getattr(row, name) if row else None for name in _OIDC_TEXT},
        "catalog_oidc_client_secret_set": bool(row and row.catalog_oidc_client_secret_encrypted),
        "catalog_oidc_redirect_uri": library_patron_oidc.redirect_uri(slug) if slug else None,
        "catalog_requests_note": row.catalog_requests_note if row else None,
        "hold_pickup_days": row.hold_pickup_days if row and row.hold_pickup_days else 7,
        "notices_hold_ready": bool(row.notices_hold_ready) if row else False,
        "notices_due_soon_days": row.notices_due_soon_days if row else None,
        "notices_overdue_days": sorted(row.notices_overdue_days or []) if row else [],
        "notices_lost": bool(row.notices_lost) if row else False,
        "notices_footer": row.notices_footer if row else None,
        "currency": row.currency if row and row.currency else "USD",
        "fines_limit": str(row.fines_limit) if row and row.fines_limit is not None else None,
        "anonymize_after_days": row.anonymize_after_days if row else library_privacy.DEFAULT_AFTER_DAYS,
        "patron_reads_kept_days": row.patron_reads_kept_days if row else library_reads.DEFAULT_KEPT_DAYS,
    }


@router.get(_PATH, response_model=LibrarySettingsOut, summary="Get the library's settings")
def get_library_settings(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW, Permission.ORG_MANAGE_SETTINGS)),
    db: Session = Depends(get_db),
):
    return _out(db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first(), _slug(db, org_id))


def _slug(db: Session, org_id: UUID) -> str | None:
    return db.query(Organization.slug).filter(Organization.organization_id == org_id).scalar()


@router.put(_PATH, response_model=LibrarySettingsOut, summary="Change the library's settings")
def update_library_settings(
    org_id: UUID,
    body: LibrarySettingsUpdate,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.ORG_MANAGE_SETTINGS, Permission.LIBRARY_MANAGE)),
    db: Session = Depends(get_db),
):
    row = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first()
    existing = row is not None
    if row is None:
        row = LibrarySettings(
            organization_id=org_id, catalog_requests_enabled=False,
            anonymize_after_days=library_privacy.DEFAULT_AFTER_DAYS,
            patron_reads_kept_days=library_reads.DEFAULT_KEPT_DAYS,
        )
        db.add(row)
        # Written with its defaults first, so that a setting sent as null
        # ("never") is a change from them, not an empty value the insert
        # would fill with the default.
        db.flush()
    changes = body.model_dump(exclude_unset=True)
    for flag, what in _CATALOG_FLAGS.items():
        if flag in changes and changes[flag] is None:
            verb = "is" if flag == "catalog_oidc_enabled" else "are"
            raise HTTPException(status_code=422, detail=f"Say whether {what} {verb} on in the catalog")
    if "notices_hold_ready" in changes and changes["notices_hold_ready"] is None:
        raise HTTPException(status_code=422, detail="Say whether copies ready to collect are notified")
    if "notices_lost" in changes and changes["notices_lost"] is None:
        raise HTTPException(status_code=422, detail="Say whether loans declared lost are notified")
    if "currency" in changes and changes["currency"] is None:
        raise HTTPException(status_code=422, detail="Say what currency fines and charges are in")
    if "hold_pickup_days" in changes and changes["hold_pickup_days"] is None:
        raise HTTPException(status_code=422, detail="Say how many days copies wait on the hold shelf")
    # The sign-in service: its secret is kept encrypted, never read back;
    # its address checked (services/library_patron_oidc.py).
    secret = changes.pop("catalog_oidc_client_secret", _UNSET)
    for name in _OIDC_TEXT:
        if name in changes:
            changes[name] = (changes[name] or "").strip() or None
    if changes.get("catalog_oidc_issuer"):
        try:
            changes["catalog_oidc_issuer"] = library_patron_oidc.check_issuer(changes["catalog_oidc_issuer"])
        except library_patron_oidc.ConfigRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
    slug = _slug(db, org_id)
    changed = {key for key, value in changes.items() if getattr(row, key) != value}
    if secret is not _UNSET:
        changed.add("catalog_oidc_client_secret")
    if existing and not changed:
        # Unchanged: saving again must not send every record to harvesters again.
        return _out(row, slug)
    for key in changed - {"catalog_oidc_client_secret"}:
        setattr(row, key, changes[key])
    if secret is not _UNSET:
        row.catalog_oidc_client_secret_encrypted = library_patron_oidc.encrypt_secret(secret) if secret else None
    if row.catalog_oidc_enabled and not (row.catalog_oidc_issuer and row.catalog_oidc_client_id):
        raise HTTPException(
            status_code=422, detail="Give the sign-in service's address and client ID before turning it on",
        )
    row.updated_at = datetime.now(timezone.utc)
    row.updated_by = auth.user_id
    db.commit()
    if "marc_org_code" in changed:
        logger.info("Library MARC organization code for org %s set to %r by user %s",
                    org_id, row.marc_org_code, auth.user_id)
    if "anonymize_after_days" in changed:
        logger.info("Library loans for org %s now stop naming the patron %s, by user %s", org_id,
                    "never" if row.anonymize_after_days is None else f"{row.anonymize_after_days} days after",
                    auth.user_id)
    if "patron_reads_kept_days" in changed:
        logger.info("Library log of staff shown patrons' details for org %s now keeps %s, by user %s", org_id,
                    "every day" if row.patron_reads_kept_days is None else f"{row.patron_reads_kept_days} days",
                    auth.user_id)
    if changed & {"currency", "fines_limit"}:
        logger.info("Library fines for org %s now in %s, limit %s, by user %s",
                    org_id, row.currency, row.fines_limit, auth.user_id)
    for flag, what in _CATALOG_FLAGS.items():
        if flag in changed:
            logger.info("Library catalog %s for org %s turned %s by user %s",
                        what, org_id, "on" if getattr(row, flag) else "off", auth.user_id)
    if changed & {*_OIDC_TEXT, "catalog_oidc_client_secret"}:
        logger.info("Library catalog sign-in service for org %s changed by user %s (issuer %s)",
                    org_id, auth.user_id, row.catalog_oidc_issuer)
    return _out(row, slug)


@router.get(_CONNECTIONS, response_model=LibraryConnectionsOut,
            summary="Where other library systems reach the public catalog")
def get_library_connections(
    org_id: UUID,
    auth: AuthContext = Depends(require_app_permission(_APP, Permission.LIBRARY_VIEW, Permission.ORG_MANAGE_SETTINGS)),
    db: Session = Depends(get_db),
):
    from app.services.discovery_service import get_library_catalog_org

    slug = db.query(Organization.slug).filter(Organization.organization_id == org_id).scalar()
    if slug is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    settings = get_settings()
    base = settings.app_base_url.rstrip("/")
    api = f"{base}/api/discover/{slug}/library"
    return {
        "catalog_public": get_library_catalog_org(db, slug) is not None,
        "catalog_url": f"{base}/c/{slug}/library",
        "oai_pmh_url": f"{api}/oai",
        "sru_url": f"{api}/sru",
        "z3950": {
            "address": settings.z3950_public_address.strip() or None,
            "port": settings.z3950_host_port,
            "database": slug,
        },
    }
