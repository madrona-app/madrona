"""The words of a library's notices (FastAPI): its own, or Madrona's.

Under /api/organizations/{org_id}/library:

  GET   /notice-texts                          library.view or org.manage_settings
  PUT   /notice-texts/{kind}/{stage}           org.manage_settings or library.manage
  POST  /notice-texts/{kind}/{stage}/preview   org.manage_settings or library.manage

``stage`` is 1, 2 or 3 for an overdue notice, 0 for the others. What may be
worded, the placeholders and the checks: services/library_notice_texts.py.
A preview is the notice as it would be emailed, with these words, about
made-up copies, to a made-up patron: nothing is saved or sent.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import (
    LibraryNoticePreview,
    LibraryNoticeTextIn,
    LibraryNoticeTextList,
    LibraryNoticeTextOut,
)
from app.models import LibraryNotice, LibraryPatron, LibrarySettings, Organization
from app.permissions import Permission
from app.services import library_notice_texts, library_notices, library_time
from app.services.library_notice_texts import Texts, WordsRefused

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/notice-texts"
_VIEW = require_app_permission(_APP, Permission.LIBRARY_VIEW, Permission.ORG_MANAGE_SETTINGS)
_CHANGE = require_app_permission(_APP, Permission.ORG_MANAGE_SETTINGS, Permission.LIBRARY_MANAGE)

# The made-up copies a preview is about, and how many days from today each
# kind's day is.
_SAMPLES = (("Field guide to the birds", "copy 31234000123456"), ("A history of the valley", None))
_SAMPLE_DAYS = {"hold_ready": 7, "due_soon": 3, "overdue": -7, "lost": -40}


def _key(kind: str, stage: int) -> tuple[str, int]:
    try:
        key = library_notice_texts.key_of(kind, stage)
    except ValueError:
        raise HTTPException(status_code=404, detail="No such notice") from None
    if key != (kind, stage):
        raise HTTPException(status_code=404, detail="No such notice")
    return key


def _item(db: Session, org_id: UUID, key: tuple[str, int]) -> dict:
    return next(i for i in library_notice_texts.everything(db, org_id) if (i["kind"], i["stage"]) == key)


@router.get(_BASE, response_model=LibraryNoticeTextList, summary="The words of the library's notices")
def list_notice_texts(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    return {"items": library_notice_texts.everything(db, org_id), "placeholders": library_notice_texts.PLACEHOLDERS}


@router.put(_BASE + "/{kind}/{stage}", response_model=LibraryNoticeTextOut, summary="Word a kind of notice")
def update_notice_text(
    org_id: UUID, kind: str, stage: int, body: LibraryNoticeTextIn,
    auth: AuthContext = Depends(_CHANGE), db: Session = Depends(get_db),
):
    """Put this kind of notice in these words; a null, or Madrona's own
    words: Madrona's."""
    key = _key(kind, stage)
    try:
        library_notice_texts.save(
            db, org_id, key, subject=body.subject, opening=body.opening, closing=body.closing,
            user_id=auth.user_id, now=library_time.now(),
        )
    except WordsRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    db.flush()
    out = _item(db, org_id, key)
    db.commit()
    logger.info("Library notice words for org %s, %s %s, %s by user %s", org_id, kind, stage,
                "the library's own" if out["own"] else "Madrona's", auth.user_id)
    return out


@router.post(_BASE + "/{kind}/{stage}/preview", response_model=LibraryNoticePreview, summary="Preview a notice")
def preview_notice_text(
    org_id: UUID, kind: str, stage: int, body: LibraryNoticeTextIn,
    auth: AuthContext = Depends(_CHANGE), db: Session = Depends(get_db),
):
    """The notice as these words would make it, about made-up copies, to a
    made-up patron. Nothing is saved or sent."""
    key = _key(kind, stage)
    try:
        library_notice_texts.check(body.subject, body.opening, body.closing)
    except WordsRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    standard = library_notice_texts.STANDARD[key]
    texts = Texts(
        subject=body.subject if body.subject is not None else standard.subject,
        opening=body.opening if body.opening is not None else standard.opening,
        closing=body.closing if body.closing is not None else standard.closing,
    )
    org = db.get(Organization, org_id)
    settings = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first()
    url, can_renew = library_notices.account_url(db, org)
    day = library_time.today(db, org_id) + timedelta(days=_SAMPLE_DAYS[kind])
    # Made up, never added to the session: nothing here is saved.
    notices = [
        LibraryNotice(kind=kind, stage=stage, about_on=day, title=title, item_label=label)
        for title, label in _SAMPLES
    ]
    patron = LibraryPatron(given_names="Jane", family_name="Smith")
    subject, html_body, text_body = library_notices.compose(
        org.name, kind, notices, patron, footer=settings.notices_footer if settings else None,
        account_url=url, can_renew=can_renew, texts=texts,
    )
    return {"subject": subject, "text": text_body, "html": html_body}
