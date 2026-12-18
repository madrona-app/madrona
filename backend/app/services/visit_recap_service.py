"""The visit summary: an email a visitor asked for, sent when their visit ends.

It lists the public objects they looked at, with links to them, and a few
lines from what the guide told them. It goes only to the address given for
that visit (services/visitor_data.py), and the address is forgotten once it
has been used. The footer says why the email came and links to the page where
the visitor can stop emails or erase what is kept.

There are no images: a public image link needs the IIIF image server, which
not every installation runs, and an email of titles and links works for all.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from html import escape as html_escape
from urllib.parse import quote
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.agent import Conversation, Message
from app.models.visitor import Visit, VisitInteraction, Visitor

logger = logging.getLogger(__name__)

_MAX_OBJECTS = 12
_MAX_HIGHLIGHTS = 3
_SNIPPET = 200

_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_MARKS = re.compile(r"[*_`#>]+")


def _plain(text: str) -> str:
    """The guide answers in Markdown; an email quote reads better without it."""
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_MARKS.sub("", text)
    return " ".join(text.split())


class SendFailed(RuntimeError):
    """The email service did not take the summary; the task retries."""


class VisitRecapService:
    """Builds and sends visit summaries."""

    def generate_recap(self, db: Session, visit_id: UUID) -> dict | None:
        """What goes in a visit's summary, or None if there is nothing to say."""
        from app.models import Organization
        from app.services.discovery_service import (
            get_display_title,
            get_portal_org_by_id,
            resolve_discover_object,
        )

        visit = db.query(Visit).filter(Visit.visit_id == visit_id).first()
        if not visit:
            return None
        visitor = db.query(Visitor).filter(Visitor.visitor_id == visit.visitor_id).first()
        org = (
            db.query(Organization)
            .filter(Organization.organization_id == visit.organization_id)
            .first()
        )
        if not visitor or not org:
            return None

        from app.config import get_settings

        base = (get_settings().app_base_url or "").rstrip("/")
        slug = quote(org.slug or "", safe="")
        # Links only where the public site is on; titles only of public records.
        portal = get_portal_org_by_id(db, org.organization_id)

        objects: list[dict] = []
        if portal is not None:
            seen: list[UUID] = []
            interactions = (
                db.query(VisitInteraction)
                .filter(
                    VisitInteraction.visit_id == visit_id,
                    VisitInteraction.interaction_type.in_(("object_view", "qr_scan")),
                    VisitInteraction.entity_id.isnot(None),
                )
                .order_by(VisitInteraction.created_at)
                .all()
            )
            for ix in interactions:
                if ix.entity_id not in seen:
                    seen.append(ix.entity_id)
            for object_id in seen:
                obj = resolve_discover_object(db, portal, str(object_id))
                if obj is None:
                    continue
                objects.append({
                    "title": get_display_title(obj.title_links) or obj.object_name or obj.object_number or "Untitled",
                    "url": f"{base}/c/{slug}/objects/{obj.object_id}",
                })
                if len(objects) >= _MAX_OBJECTS:
                    break

        highlights: list[str] = []
        conversations = (
            db.query(Conversation)
            .filter(Conversation.visit_id == visit_id, Conversation.persona == "visitor")
            .order_by(Conversation.created_at)
            .all()
        )
        for conv in conversations:
            answers = (
                db.query(Message)
                .filter(Message.conversation_id == conv.conversation_id, Message.role == "assistant")
                .order_by(Message.created_at)
                .limit(_MAX_HIGHLIGHTS)
                .all()
            )
            for msg in answers:
                text = _plain(msg.content or "")
                if len(text) <= 30:
                    continue
                highlights.append(text if len(text) <= _SNIPPET else text[:_SNIPPET].rstrip() + "…")
            if len(highlights) >= _MAX_HIGHLIGHTS:
                break

        if not objects and not highlights:
            return None

        duration = None
        if visit.ended_at and visit.started_at:
            duration = max(1, int((visit.ended_at - visit.started_at).total_seconds() // 60))

        from app.services.visitor_data import your_data_link

        return {
            "visit_id": str(visit.visit_id),
            "visitor_name": visitor.display_name,
            "visitor_email": visit.recap_email,
            "keep_posted": bool(visitor.email_consent and visitor.email),
            "duration_minutes": duration,
            "objects_viewed": objects,
            "chat_highlights": highlights[:_MAX_HIGHLIGHTS],
            "site_url": f"{base}/c/{slug}" if portal is not None else None,
            "your_data_url": your_data_link(org.slug or "", visitor.visitor_id),
        }

    def render_recap_html(self, recap: dict, org_name: str) -> tuple[str, str]:
        """The summary as (html, text)."""
        name = recap.get("visitor_name")
        greeting = f"Thanks for visiting, {name}" if name else "Thanks for visiting"
        objects = recap.get("objects_viewed") or []
        highlights = recap.get("chat_highlights") or []
        duration = recap.get("duration_minutes")
        site_url = recap.get("site_url")
        data_url = recap["your_data_url"]
        e = html_escape

        why = f"You're getting this because you asked the gallery guide at {org_name} for a summary of your visit."
        if recap.get("keep_posted"):
            kept = "You also asked to be kept posted about things you're interested in."
            action = f"Stop emails, or delete what {org_name} keeps about your visits"
        else:
            kept = "Your address was used for this email only and isn't kept."
            action = f"Delete what {org_name} keeps about your visits"

        h = [
            '<div style="font-family: Georgia, serif; max-width: 600px; margin: 0 auto; color: #1C1C1C;">',
            f'<h2 style="color: #1F3A2E;">{e(greeting)}</h2>',
        ]
        if duration:
            h.append(f'<p style="color: #595959;">You spent about {duration} minutes with us.</p>')
        if objects:
            h.append('<h3 style="color: #1F3A2E;">What you looked at</h3><ul style="padding-left: 20px;">')
            for obj in objects:
                h.append(
                    f'<li style="margin-bottom: 6px;"><a href="{e(obj["url"])}" '
                    f'style="color: #8E3B2F;">{e(obj["title"])}</a></li>'
                )
            h.append("</ul>")
        if highlights:
            h.append('<h3 style="color: #1F3A2E; margin-top: 24px;">From your conversation with the guide</h3>')
            for line in highlights:
                h.append(
                    '<p style="color: #595959; font-style: italic; border-left: 3px solid #B87333; '
                    f'padding-left: 12px;">{e(line)}</p>'
                )
        if site_url:
            h.append(
                f'<p style="margin-top: 32px;"><a href="{e(site_url)}" style="background-color: #8E3B2F; '
                'color: #F6F2EC; padding: 10px 24px; text-decoration: none; border-radius: 4px;">'
                "Plan your next visit</a></p>"
            )
        h.append(
            f'<p style="color: #595959; font-size: 12px; margin-top: 32px;">{e(why)} {e(kept)} '
            f'<a href="{e(data_url)}" style="color: #595959;">{e(action)}</a>.</p>'
        )
        h.append(f'<p style="color: #595959; font-size: 12px;">{e(org_name)}</p>')
        h.append("</div>")

        t = [greeting, ""]
        if duration:
            t += [f"You spent about {duration} minutes with us.", ""]
        if objects:
            t.append("What you looked at:")
            t += [f"  - {obj['title']}: {obj['url']}" for obj in objects]
            t.append("")
        if highlights:
            t.append("From your conversation with the guide:")
            t += [f'  "{line}"' for line in highlights]
            t.append("")
        if site_url:
            t += [f"Plan your next visit: {site_url}", ""]
        t += ["--", why, kept, f"{action}: {data_url}", "", org_name]
        return "\n".join(h), "\n".join(t)

    def send_recap(self, db: Session, visit_id: UUID) -> bool:
        """Send a visit's summary, if it was asked for and has something in it.

        Once sent, or once there is nothing to send, the address is cleared
        from the visit. Raises SendFailed when the email service refuses, so
        the task tries again.
        """
        from app.models import Organization

        # Locked, so two tasks for one visit can't both send.
        visit = db.query(Visit).filter(Visit.visit_id == visit_id).with_for_update().first()
        if not visit or not visit.recap_email or visit.recap_sent_at:
            return False

        recap = self.generate_recap(db, visit_id)
        if not recap:
            visit.recap_email = None
            db.commit()
            logger.info("Visit %s: nothing to summarise", visit_id)
            return False

        org = db.query(Organization).filter(Organization.organization_id == visit.organization_id).first()
        html, text = self.render_recap_html(recap, org.name)

        from app.services.email_service import get_email_service

        sent = get_email_service().send_email(
            channel="notifications",
            to=[visit.recap_email],
            subject=f"Your visit to {org.name}",
            html=html,
            text=text,
            tags={"type": "visit-summary"},
        )
        if not sent:
            raise SendFailed(f"visit {visit_id}: the email service did not take the summary")

        visit.recap_sent_at = datetime.now(timezone.utc)
        visit.recap_email = None
        db.commit()
        logger.info("Visit %s: summary sent", visit_id)
        return True


_recap_service: VisitRecapService | None = None


def get_visit_recap_service() -> VisitRecapService:
    global _recap_service
    if _recap_service is None:
        _recap_service = VisitRecapService()
    return _recap_service
