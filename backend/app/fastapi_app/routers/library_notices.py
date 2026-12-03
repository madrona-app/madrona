"""Notices to patrons (FastAPI): what was sent, and sending now.

Routes (under /api/organizations/{org_id}/library/notices):
  GET    ""        the notices made, newest first (patron, status, kind, pages)
  POST   /send     make and send what is due now, outside the sending hours too

Notices are made and sent every 15 minutes by the schedule
(tasks/library.py, services/library_notices.py); the settings that turn
each kind on are the library's (routers/library_settings.py). Reading them
needs library.circulation.view, sending library.circulation.manage.

Sending commits each email as it goes, which would end the request's
row-level security scope (it is set per transaction), so ``/send`` runs on
the owner's session like the schedule, and the service names the
organization in every query.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import get_admin_db, get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.routers.library_requests import _patron_out
from app.fastapi_app.schemas.library import LibraryNoticeListResponse, LibraryNoticeSendOut
from app.models import LibraryNotice, LibraryPatron, LibrarySettings, Organization
from app.permissions import Permission
from app.services import library_notices, library_time

router = APIRouter(tags=["library"])

_BASE = "/api/organizations/{org_id}/library/notices"
_APP = "library"
_VIEW = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_VIEW)
_MANAGE = require_app_permission(_APP, Permission.LIBRARY_CIRCULATION_MANAGE)

StatusFilter = Literal["sent", "failed", "no_address", "queued", "all"]
KindFilter = Literal["hold_ready", "due_soon", "overdue", "lost", "all"]


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _out(n: LibraryNotice, today) -> dict:
    return {
        "notice_id": str(n.notice_id),
        "patron": _patron_out(n.patron, today),
        "kind": n.kind,
        "kind_label": library_notices.KIND_LABELS[n.kind],
        "stage": n.stage,
        "title": n.title,
        "item_label": n.item_label,
        "about_on": n.about_on.isoformat(),
        "status": n.status,
        "status_label": library_notices.STATUS_LABELS[n.status],
        "attempts": n.attempts,
        "last_error": n.last_error,
        "created_at": n.created_at.isoformat(),
        "sent_at": _iso(n.sent_at),
        "loan_id": None if n.loan_id is None else str(n.loan_id),
        "hold_id": None if n.hold_id is None else str(n.hold_id),
        # About a loan or hold that no longer names the patron.
        "anonymized": n.patron_id is None and any(
            x is not None and x.anonymized_at is not None for x in (n.loan, n.hold)
        ),
    }


@router.get(_BASE, response_model=LibraryNoticeListResponse, summary="List notices to patrons")
def list_notices(
    org_id: UUID,
    patron_id: UUID | None = Query(None),
    status: StatusFilter = Query("all"),
    kind: KindFilter = Query("all"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    query = db.query(LibraryNotice).filter(LibraryNotice.organization_id == org_id)
    if patron_id is not None:
        query = query.filter(LibraryNotice.patron_id == patron_id)
    if status != "all":
        query = query.filter(LibraryNotice.status == status)
    if kind != "all":
        query = query.filter(LibraryNotice.kind == kind)
    total = query.count()
    rows = (
        query.options(
            selectinload(LibraryNotice.patron).selectinload(LibraryPatron.blocks),
            selectinload(LibraryNotice.loan), selectinload(LibraryNotice.hold),
        )
        .order_by(LibraryNotice.created_at.desc(), LibraryNotice.about_on, LibraryNotice.notice_id)
        .offset(offset).limit(limit).all()
    )
    settings = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first()
    today = library_time.today(db, org_id)
    return {
        "items": [_out(n, today) for n in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "email_enabled": get_settings().email_enabled,
        "notices_on": library_notices.notices_on(settings),
    }


@router.post(_BASE + "/send", response_model=LibraryNoticeSendOut, summary="Send the notices due now")
def send_notices(org_id: UUID, auth: AuthContext = Depends(_MANAGE), admin_db: Session = Depends(get_admin_db)):
    """What the schedule would send, now, whatever the hour; and any to try
    again. Up to 200 emails; the rest go on the next run."""
    org = admin_db.query(Organization).filter(Organization.organization_id == org_id).first()
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    result = library_notices.send(admin_db, org, scheduled=False)
    return {
        "sent": result.sent,
        "failed": result.failed,
        "no_address": result.no_address,
        "more": result.more,
        "skipped": result.skipped,
    }
