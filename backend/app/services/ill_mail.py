"""Interlibrary loan: the email libraries and readers are sent about requests.

To the library's address in the directory, if it wants to be told each time
(models/ill.py IllLibrary.notify): this never says who a request is for. And
to the reader it is for, at the address they or their library gave, if their
library emails its readers (``email_readers``).

Emails are written while the work is done (``compose``, ``to_reader``) and sent
once it is saved (``send``); one that can't be sent is logged, and nothing
more: what it says is on the library's list of requests.
"""

from __future__ import annotations

import html
import logging
import uuid
from dataclasses import dataclass
from datetime import date

from app.config import get_settings
from app.models import IllLibrary, IllRequest, IllSettings
from app.services import ill_links

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    # What it says, then what is quoted from someone.
    lines: tuple[str, ...]
    quote: str | None
    # What it ends with: each a link's words, and where it goes.
    links: tuple[tuple[str, str], ...] = ()
    reply_to: str | None = None

    @property
    def text(self) -> str:
        quoted = "\n".join(f"> {line}" for line in self.quote.splitlines()) if self.quote else None
        links = (f"{words}:\n{link}" for words, link in self.links)
        return "\n\n".join(filter(None, (*self.lines, quoted, *links))) + "\n"

    @property
    def html(self) -> str:
        p = '<p style="margin:0 0 16px 0;font-size:16px;line-height:1.6;color:#1C1C1A;">'
        body = [f"{p}{html.escape(line)}</p>" for line in self.lines]
        if self.quote:
            quoted = html.escape(self.quote).replace("\n", "<br>")
            body.append('<blockquote style="margin:0 0 16px 0;padding:0 0 0 12px;border-left:3px solid #d6d3cd;'
                        f'font-size:16px;line-height:1.6;color:#1C1C1A;">{quoted}</blockquote>')
        body += [f'{p}<a href="{html.escape(link, quote=True)}" style="color:#8A3F2B;">{html.escape(words)}</a></p>'
                 for words, link in self.links]
        return (
            '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="UTF-8"><title>'
            f"{html.escape(self.subject)}</title></head>\n"
            "<body style=\"margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,"
            'Arial,sans-serif;background-color:#ffffff;">\n'
            '<div style="max-width:600px;margin:0 auto;padding:40px 20px;">\n' + "\n".join(body)
            + "\n</div>\n</body>\n</html>"
        )


def _url(org_id: uuid.UUID, rest: str = "") -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/organizations/{org_id}/library/ill/requests{rest}"


def _day(day: date | None) -> str:
    return f"{day:%A}, {day:%B} {day.day}, {day.year}" if day else ""


def compose(library: IllLibrary | None, what: str, request: IllRequest, *, note: str | None = None,
            respond_by: date | None = None, why: str | None = None, sender: IllLibrary | None = None) -> Mail | None:
    """The email that tells ``library`` what happened; None if it isn't told."""
    if library is None or library.outside or library.notify != "each" or not library.email:
        return None
    title = _short(request.title)
    by = f" ({request.author})" if request.author else ""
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
        quote=note, links=((link_text, _url(request.organization_id, f"/{request.request_id}")),),
        reply_to=other.email if other is not None else None,
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _short(title: str) -> str:
    return title if len(title) <= 120 else title[:117].rstrip() + "..."


def to_reader(request: IllRequest, what: str, settings: IllSettings, slug: str) -> Mail | None:
    """The email that tells a request's reader what happened; None if they
    aren't told. ``slug`` is the group's, for the link to their request."""
    library = request.borrower
    wanted = settings.email_readers if library.email_readers is None else library.email_readers
    if not wanted or not request.patron_email:
        return None
    title, where, due = _short(request.title), library.name, _day(request.due_on)
    it = f"“{title}”{f' ({request.author})' if request.author else ''}"
    lines: list[str]
    if what == "placed":
        subject = f"You asked for “{title}”"
        lines = [f"You asked {where} for {it}, from another library."]
        lines.append("Other libraries are being asked for it." if request.status == "asking"
                     else f"{where} will look at your request, and ask other libraries for it.")
        lines.append("You’ll be emailed when it comes. If you didn’t ask for it, please tell the library.")
    elif what == "arrived":
        subject, lines = f"Here for you: “{title}”", [f"{it}, which you asked for, has come to {where}."]
        if due:
            lines.append(f"It is due back there on {due}.")
    elif what == "cancelled":
        subject, lines = f"Your request for “{title}”", [
            f"{where} has cancelled your request for {it}.",
            "It may be that no library could lend it. If you still want it, please ask them."]
    elif what == "renewed":
        subject, lines = f"You can keep “{title}” for longer", [f"You can keep {it} until {due}."]
    elif what == "renewal_refused":
        subject, lines = f"Please bring back “{title}”", [
            f"The library that lent {it} needs it back, so you can’t keep it for longer.",
            f"It is due back at {where} on {due}."]
    elif what == "due":
        subject, lines = f"Due back soon: “{title}”", [f"{it} is due back at {where} on {due}."]
    elif what == "overdue":
        subject, lines = f"Overdue: “{title}”", [
            f"{it} was due back at {where} on {due}.", "Please bring it back: it is another library’s."]
    else:
        raise ValueError(what)
    return Mail(
        to=request.patron_email, subject=_one_line(subject), lines=tuple(lines), quote=None,
        links=(("See your request", ill_links.to_request(slug, request)),) if settings.reader_pages else (),
        reply_to=library.email,
    )


def with_links(to: str, requests: list[IllRequest], slug: str) -> Mail:
    """What a reader asked for, with a link to each."""
    return Mail(
        to=to, subject="Your interlibrary loan requests",
        lines=("Here is what you have asked for from other libraries. If you didn’t ask for this email, you can ignore it.",),
        quote=None,
        links=tuple((_one_line(f"{_short(r.title)} ({r.borrower.name})"), ill_links.to_request(slug, r)) for r in requests),
    )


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
        lines=(f"For {library.name} to see to: {'; and '.join(parts)}.",), quote=None,
        links=(("See them", _url(library.organization_id, f"?library={library.library_id}")),),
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
