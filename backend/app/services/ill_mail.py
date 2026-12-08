"""Interlibrary loan: the email libraries are sent about their requests.

To the library's address in the directory, if it wants to be told each time
(models/ill.py IllLibrary.notify). Nothing here says who a request is for.
Emails are written while the work is done (``compose``) and sent once it is
saved (``send``); one that can't be sent is logged, and nothing more: what it
says is on the library's list of requests.
"""

from __future__ import annotations

import html
import logging
import uuid
from dataclasses import dataclass
from datetime import date

from app.config import get_settings
from app.models import IllLibrary, IllRequest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    # What it says, then what is quoted from someone.
    lines: tuple[str, ...]
    quote: str | None
    link_text: str
    link: str
    reply_to: str | None = None

    @property
    def text(self) -> str:
        quoted = "\n".join(f"> {line}" for line in self.quote.splitlines()) if self.quote else None
        return "\n\n".join(filter(None, (*self.lines, quoted, f"{self.link_text}:\n{self.link}"))) + "\n"

    @property
    def html(self) -> str:
        p = '<p style="margin:0 0 16px 0;font-size:16px;line-height:1.6;color:#1C1C1A;">'
        body = [f"{p}{html.escape(line)}</p>" for line in self.lines]
        if self.quote:
            quoted = html.escape(self.quote).replace("\n", "<br>")
            body.append('<blockquote style="margin:0 0 16px 0;padding:0 0 0 12px;border-left:3px solid #d6d3cd;'
                        f'font-size:16px;line-height:1.6;color:#1C1C1A;">{quoted}</blockquote>')
        body.append(f'{p}<a href="{html.escape(self.link, quote=True)}" style="color:#8A3F2B;">'
                    f"{html.escape(self.link_text)}</a></p>")
        return (
            '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="UTF-8"><title>'
            f"{html.escape(self.subject)}</title></head>\n"
            "<body style=\"margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,"
            'Arial,sans-serif;background-color:#ffffff;">\n'
            '<div style="max-width:600px;margin:0 auto;padding:40px 20px;">\n' + "\n".join(body)
            + "\n</div>\n</body>\n</html>"
        )


def _url(org_id: uuid.UUID, rest: str = "") -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/organizations/{org_id}/bridge/ill/requests{rest}"


def _day(day: date | None) -> str:
    return f"{day:%A}, {day:%B} {day.day}, {day.year}" if day else ""


def compose(library: IllLibrary | None, what: str, request: IllRequest, *, note: str | None = None,
            respond_by: date | None = None, why: str | None = None, sender: IllLibrary | None = None) -> Mail | None:
    """The email that tells ``library`` what happened; None if it isn't told."""
    if library is None or library.notify != "each" or not library.email:
        return None
    title = request.title if len(request.title) <= 120 else request.title[:117].rstrip() + "..."
    by = f" by {request.author}" if request.author else ""
    borrower = request.borrower.name
    lender = request.lender.name if request.lender_id and request.lender else "The lending library"
    due = f"It is due back on {_day(request.due_on)}." if request.due_on else ""
    link_text = "See the request"
    lines: list[str]
    if what == "review":
        subject, lines = f"A reader would like “{title}”", [
            f"A reader of {library.name} has asked for “{title}”{by} on interlibrary loan.",
            "It will be sent to other libraries when you approve it."]
    elif what == "asked":
        wanted = f"It is needed by {_day(request.needed_by)}." if request.needed_by else ""
        subject, lines = f"Can you lend “{title}”?", [
            f"{borrower} would like to borrow “{title}”{by}. {wanted}".strip(),
            f"Please answer by {_day(respond_by)}; after that, another library will be asked."]
        note, link_text = request.note, "Say whether you can"
    elif what == "unfilled":
        reason = "The day it was needed by has passed." if why == "too_late" else (
            "Every library asked for it has said no, or there was none to ask.")
        subject, lines = f"Nobody could lend “{title}”", [
            f"{library.name} asked to borrow “{title}”{by}. {reason}", "You can ask other libraries, or cancel it."]
    elif what == "cancelled":
        subject, lines = f"No longer wanted: “{title}”", [f"{borrower} no longer wants “{title}”{by}."]
    elif what == "shipped":
        subject, lines = f"On its way: “{title}”", [f"{lender} has sent you “{title}”{by}. {due}".strip()]
    elif what == "renewal_asked":
        subject, lines = f"Can {borrower} keep “{title}” for longer?", [
            f"{borrower} would like to keep “{title}”{by} for longer. {due}".strip()]
        link_text = "Say whether it can"
    elif what == "renewed":
        subject, lines = f"Renewed: “{title}”", [f"{lender} says you can keep “{title}”{by} for longer. {due}".strip()]
    elif what == "renewal_refused":
        subject, lines = f"Not renewed: “{title}”", [
            f"{lender} can't let you keep “{title}”{by} for longer. {due}".strip()]
    elif what == "lost":
        subject, lines = f"Lost: “{title}”", [f"The loan of “{title}”{by} from {lender} to {borrower} is marked as lost."]
    elif what == "message":
        subject = f"A message about “{title}”"
        lines = [f"{sender.name if sender else 'Those who run interlibrary loan'} wrote about “{title}”{by}:"]
        link_text = "Answer it"
    else:
        raise ValueError(what)
    other = request.borrower if library.library_id != request.borrower_id else request.lender if request.lender_id else None
    return Mail(
        to=library.email, subject=_one_line(f"{subject} (interlibrary loan {request.number})"), lines=tuple(lines),
        quote=note, link_text=link_text, link=_url(request.organization_id, f"/{request.request_id}"),
        reply_to=other.email if other is not None else None,
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def daily(library: IllLibrary, borrowing: int, lending: int) -> Mail:
    """The one email a day: how much there is for a library to do."""
    def some(n: int, what: str) -> str:
        return f"{n} {'loan' if n == 1 else 'loans'} {what}"

    parts = [some(n, what) for n, what in (
        (lending, "other libraries would like from you, or have sent back"),
        (borrowing, "you have asked for, or borrowed"),
    ) if n]
    total = borrowing + lending
    return Mail(
        to=library.email,
        subject=f"{total} interlibrary {'loan' if total == 1 else 'loans'} for {library.name} to see to",
        lines=(f"For {library.name} to see to: {'; and '.join(parts)}.",), quote=None, link_text="See them",
        link=_url(library.organization_id, f"?library={library.library_id}"),
    )


def send(mails: list[Mail]) -> int:
    """Send them: how many were."""
    from app.services.email_service import get_email_service

    sent = 0
    for mail in mails:
        try:
            sent += bool(get_email_service().send_email(
                channel="notifications", to=[mail.to], subject=mail.subject, html=mail.html, text=mail.text,
                reply_to=[mail.reply_to] if mail.reply_to else None, tags={"type": "interlibrary_loan"}))
        except Exception:  # noqa: BLE001 - the request is saved, email or not
            logger.exception("Interlibrary loan: an email couldn't be sent")
    return sent
