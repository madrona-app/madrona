"""What the gallery guide keeps about a visitor, and how they take it back.

A visitor is anonymous: a random session token kept in their browser. They
give an email address for one of two things, each their own choice and
neither pre-ticked:

* a summary of this visit, emailed when it ends. The address is kept on that
  visit only, and forgotten once the summary is sent;
* to be kept posted. The address is kept on the visitor, with the time they
  agreed, until they stop it or erase.

Erasing removes everything: the visitor, their visits and what they looked
at, their conversations with the guide, and the questions recorded from those
conversations for the museum's guide metrics.

A summary email carries a link to stop emails or erase, from any device. Its
key is worked out from the visitor's id and the server's secret, so nothing
need be kept and nobody else can make one. The key goes after a #, which
browsers don't send to servers, so it isn't in logs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.agent import Conversation
from app.models.visitor import Visit, Visitor

logger = logging.getLogger(__name__)

_PURPOSE = b"gallery guide visitor"

# A visit that ended this recently can still be summarised when the visitor
# asks after it has gone idle (they ask on the way out, or the next morning).
_LATE_ASK = timedelta(hours=24)


def key_of(visitor_id: uuid.UUID) -> str:
    from app.services.oidc_client import derived_key

    made = hmac.new(derived_key(_PURPOSE), visitor_id.bytes, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(made[:24]).decode()


def is_key(visitor_id: uuid.UUID, key: str | None) -> bool:
    return hmac.compare_digest(key_of(visitor_id).encode(), (key or "").encode())


def your_data_link(org_slug: str, visitor_id: uuid.UUID) -> str:
    """The page where a visitor stops emails or erases what is kept."""
    from app.config import get_settings

    base = (get_settings().app_base_url or "").rstrip("/")
    page = f"{base}/c/{quote(org_slug, safe='')}/guide/your-data"
    return f"{page}#v={visitor_id}&k={key_of(visitor_id)}"


@dataclass
class SummaryAsk:
    visit: Visit
    send_now: bool  # the visit has already ended, so nothing else will send it


def ask_for_summary(
    db: Session,
    organization_id: uuid.UUID,
    visitor: Visitor,
    email: str,
    keep_posted: bool,
) -> SummaryAsk:
    """Record a visitor's request for a summary of this visit.

    The summary goes to the visit in progress. If there is none, it goes to
    their last visit when that ended within a day and has had no summary, so
    asking on the way out still works; otherwise a visit is started and the
    summary covers what they do next.
    """
    from app.services.visitor_service import get_visitor_service

    service = get_visitor_service(session=db)
    visit = (
        db.query(Visit)
        .filter(
            Visit.organization_id == organization_id,
            Visit.visitor_id == visitor.visitor_id,
            Visit.ended_at.is_(None),
        )
        .order_by(Visit.started_at.desc())
        .first()
    )
    send_now = False
    if visit is None:
        recent = (
            db.query(Visit)
            .filter(
                Visit.organization_id == organization_id,
                Visit.visitor_id == visitor.visitor_id,
                Visit.recap_sent_at.is_(None),
                Visit.ended_at >= datetime.now(timezone.utc) - _LATE_ASK,
            )
            .order_by(Visit.ended_at.desc())
            .first()
        )
        if recent is not None:
            visit, send_now = recent, True
        else:
            visit = service.get_or_create_active_visit(
                organization_id=organization_id, visitor_id=visitor.visitor_id,
            )

    visit.recap_email = email
    if keep_posted:
        visitor.email = email
        visitor.email_consent = True
        visitor.email_consent_at = datetime.now(timezone.utc)
    db.commit()
    return SummaryAsk(visit=visit, send_now=send_now)


def stop_emails(db: Session, visitor: Visitor) -> None:
    """Withdraw "keep me posted", and forget any summary not yet sent."""
    from app.services.visitor_service import get_visitor_service

    db.query(Visit).filter(
        Visit.visitor_id == visitor.visitor_id,
        Visit.recap_sent_at.is_(None),
    ).update({Visit.recap_email: None}, synchronize_session=False)
    get_visitor_service(session=db).set_email_consent(visitor, False)


def erase(
    db: Session,
    organization_id: uuid.UUID,
    *,
    session_tokens: tuple[str, ...] = (),
    visitor: Visitor | None = None,
) -> dict[str, int]:
    """Delete everything kept about a visitor, by browser session or by id.

    A browser can hold two session tokens (the one in its storage and the one
    in its cookie, if they ever differ); both are this browser's, so both go.
    Commits. Returns how many visitors and conversations went.
    """
    from app.services.agent_monitoring import GuideMetric

    tokens = {t for t in session_tokens if t}
    visitors = [visitor] if visitor is not None else []
    if tokens:
        visitors += (
            db.query(Visitor)
            .filter(
                Visitor.organization_id == organization_id,
                Visitor.session_token.in_(tokens),
            )
            .all()
        )
    visitors = list({v.visitor_id: v for v in visitors}.values())
    tokens |= {v.session_token for v in visitors}
    visitor_ids = [v.visitor_id for v in visitors]

    matches = []
    if tokens:
        matches.append(Conversation.session_id.in_(tokens))
    if visitor_ids:
        matches.append(Conversation.visitor_id.in_(visitor_ids))
        visit_ids = [v for (v,) in db.query(Visit.visit_id).filter(Visit.visitor_id.in_(visitor_ids))]
        if visit_ids:
            matches.append(Conversation.visit_id.in_(visit_ids))

    conversations = []
    if matches:
        conversations = (
            db.query(Conversation)
            .filter(
                Conversation.organization_id == organization_id,
                Conversation.persona == "visitor",
                or_(*matches),
            )
            .all()
        )
    conversation_ids = [c.conversation_id for c in conversations]
    if conversation_ids:
        # The questions asked, recorded for the museum's guide metrics.
        db.query(GuideMetric).filter(
            GuideMetric.organization_id == organization_id,
            GuideMetric.conversation_id.in_(conversation_ids),
        ).delete(synchronize_session=False)
    for conversation in conversations:
        db.delete(conversation)  # its messages go with it
    for v in visitors:
        db.delete(v)  # its visits and what was looked at go with it
    db.commit()

    counts = {"visitors": len(visitors), "conversations": len(conversations)}
    if counts["visitors"] or counts["conversations"]:
        logger.info(
            "Visitor data erased in org %s: %d visitors, %d conversations",
            organization_id, counts["visitors"], counts["conversations"],
        )
    return counts
