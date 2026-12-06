"""Notices to patrons (FastAPI): what was sent, and sending now.

Routes (under /api/organizations/{org_id}/library/notices):
  GET    ""          the notices made, newest first (patron, status, kind, pages)
  POST   /send       make and send what is due now, outside the sending hours too
  GET    /letters    letters to print for patrons with no email address, and lately printed
  POST   /letters    print them: a PDF, each marked printed (services/library_notice_letters.py)

Notices are made and sent every 15 minutes by the schedule
(tasks/library.py, services/library_notices.py); the settings that turn
each kind on are the library's (routers/library_settings.py). Reading them
needs library.circulation.view, sending and printing library.circulation.manage.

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
from app.fastapi_app.schemas.library import (
    LibraryNoticeLetters,
    LibraryNoticeLettersPrint,
    LibraryNoticeListResponse,
    LibraryNoticeSendOut,
)
from app.models import LibraryNotice, LibraryPatron, LibrarySettings, Organization
from app.permissions import Permission
from app.services import library_notice_letters, library_notices, library_reads, library_time
from app.services.library_notice_letters import LettersRefused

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
        "printed_at": _iso(n.printed_at),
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
    out = {
        "items": [_out(n, today) for n in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "email_enabled": get_settings().email_enabled,
        "notices_on": library_notices.notices_on(settings),
    }
    return library_reads.shown(db, org_id, auth.user_id, library_reads.named_in(out["items"]), "notices", out)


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


@router.get(_BASE + "/letters", response_model=LibraryNoticeLetters, summary="Letters to print")
def notice_letters(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    waiting = library_notice_letters.waiting(db, org_id)
    printed = library_notice_letters.printed(db, org_id)
    out = {
        "waiting": library_notice_letters.summary(waiting),
        "printed": [
            {**row, "printed_at": when}
            for row, when in zip(library_notice_letters.summary([lt for lt, _ in printed]), [w for _, w in printed])
        ],
    }
    patrons = library_reads.named_in(out["waiting"] + out["printed"])
    return library_reads.shown(db, org_id, auth.user_id, patrons, "notices", out)


@router.post(_BASE + "/letters", summary="Print letters", responses={200: {"content": {"application/pdf": {}}}})
def print_notice_letters(
    org_id: UUID, body: LibraryNoticeLettersPrint, auth: AuthContext = Depends(_MANAGE), db: Session = Depends(get_db),
):
    """The letters as a PDF, each marked printed: those named, printed
    before or not (to print again), or every letter waiting."""
    from fastapi.responses import Response

    org = db.query(Organization).filter(Organization.organization_id == org_id).one()
    try:
        if body.batch_ids is None:
            letters = library_notice_letters.waiting(db, org_id)
        else:
            try:
                ids = [UUID(b) for b in body.batch_ids]
            except ValueError:
                raise LettersRefused("Those aren't letters.") from None
            letters = library_notice_letters.chosen(db, org_id, ids)
        now = library_time.now()
        library_notice_letters.compose(db, org, letters, now)
        pdf = library_notice_letters.render(
            org, letters, page=body.page, today_text=library_notice_letters.today_text(db, org_id),
            head=library_notice_letters.letterhead(db, org),
        )
    except LettersRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    # Before the commit: it ends the request's row-level security scope.
    day = library_time.today(db, org_id).isoformat()
    library_notice_letters.mark_printed(letters, user_id=auth.user_id, now=now)
    db.commit()
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="notices-{day}.pdf"'})
