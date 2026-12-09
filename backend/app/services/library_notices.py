"""Notices to patrons: emails telling them a copy is ready to collect, a
loan is due soon, a loan is overdue, or a loan was declared lost.

Four kinds, each off until the library turns it on (models.LibrarySettings):

- ``hold_ready``: a copy put aside for the patron's hold, while it waits for
  them (until its last day to collect).
- ``due_soon``: ``notices_due_soon_days`` days before a loan's due day, until
  it is due. Not for loans counted in hours, nor for a loan made on or after
  the day the notice would go: it was lent knowing the day.
- ``overdue``: on each of ``notices_overdue_days`` (up to three) days after
  the due day, while the loan is out. A loan past more than one of those
  days (the notices were off, or the library chose new days) is sent only
  the latest, once. One whose fine policy declares it lost automatically
  says on what day (services/library_lost.py).
- ``lost``: a loan declared lost, by staff or automatically, and not yet
  found, saying what it was charged and what is refunded if the copy comes
  back. Only within ``LOST_NOTICE_WITHIN`` of being declared lost: turning
  the notice on doesn't tell patrons of copies lost long ago.

Each notice is sent once (models.LibraryNotice): for a hold once, for a loan
once per due day and stage, so a renewed loan is told of its new due day; a
loan declared lost once.
It is claimed, by its row, before its email goes, and a library's notices
are sent by one run at a time (an advisory lock), so none goes twice.

The words: each notice's subject, opening and closing are the library's own
where it has worded them, Madrona's where not, and the same in a printed
letter (services/library_notice_texts.py). An email about overdue loans at
different stages is in the words of the latest stage among them.

A patron's notices of one kind found together go in one email. A patron
without an email address gets ``no_address`` notices, for the library to
tell them another way. An email the service doesn't take is tried again on
later runs, up to ``MAX_ATTEMPTS`` times, while still true.

Sent only while email is on for the server; on the schedule, only between
``SEND_FROM`` and ``SEND_UNTIL`` in the library's time zone
(services/library_time.py). Every query names the organization: the
schedule runs as the owner (tasks/library.py) and so does staff's "send
now", because each email is committed as it goes.
"""

from __future__ import annotations

import html
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BibHolding,
    BibItem,
    LibraryHold,
    LibraryLoan,
    LibraryNotice,
    LibraryPatron,
    LibrarySettings,
    Organization,
)
from app.services import library_fines, library_lost, library_notice_texts, library_time

logger = logging.getLogger(__name__)

SEND_FROM = time(7, 0)
SEND_UNTIL = time(21, 0)
MAX_ATTEMPTS = 3
#: Emails one run sends a library at most; the rest go on the next.
MAX_EMAILS_PER_RUN = 200
#: A loan declared lost is told of it within this long, or not at all.
LOST_NOTICE_WITHIN = timedelta(days=7)

KIND_LABELS = {"hold_ready": "Ready to collect", "due_soon": "Due soon", "overdue": "Overdue", "lost": "Lost"}
STATUS_LABELS = {
    "queued": "Waiting to be sent",
    "sent": "Sent",
    "failed": "Not sent",
    "no_address": "No email address",
}

# pg_try_advisory_lock(namespace, key): one run per library at a time.
_LOCK_NAMESPACE = 19_712


@dataclass
class Found:
    """A notice due now, not yet made."""

    kind: str
    stage: int
    patron: LibraryPatron
    about_on: date
    title: str | None
    item_label: str | None
    loan: LibraryLoan | None = None
    hold: LibraryHold | None = None


@dataclass
class Result:
    sent: int = 0
    failed: int = 0
    no_address: int = 0
    #: Emails left for the next run.
    more: bool = False
    #: Why nothing was looked for: "email_off", "off", "quiet", "busy".
    skipped: str | None = None
    batches: list[uuid.UUID] = field(default_factory=list)


def notices_on(settings: LibrarySettings | None) -> bool:
    return settings is not None and bool(
        settings.notices_hold_ready or settings.notices_due_soon_days or settings.notices_overdue_days
        or settings.notices_lost
    )


def item_label(item: BibItem | None) -> str | None:
    if item is None:
        return None
    parts = (item.enumeration, item.chronology, item.copy_number and f"copy {item.copy_number}")
    return ", ".join(p for p in parts if p) or None


def _record_title(item: BibItem | None) -> str | None:
    record = item.holding.record if item is not None and item.holding is not None else None
    return record.title if record is not None else None


def _local_day(moment: datetime, zone: ZoneInfo) -> date:
    return moment.astimezone(zone).date()


# ---------------------------------------------------------------------------
# What is due
# ---------------------------------------------------------------------------

def _holds_ready(db: Session, org_id, today: date) -> list[Found]:
    already = db.query(LibraryNotice.hold_id).filter(
        LibraryNotice.organization_id == org_id, LibraryNotice.kind == "hold_ready",
        LibraryNotice.hold_id.isnot(None),
    )
    holds = (
        db.query(LibraryHold)
        .filter(
            LibraryHold.organization_id == org_id,
            LibraryHold.status == "ready",
            LibraryHold.patron_id.isnot(None),
            LibraryHold.pickup_by >= today,
            LibraryHold.hold_id.notin_(already),
        )
        .options(
            selectinload(LibraryHold.patron),
            selectinload(LibraryHold.record),
            selectinload(LibraryHold.item),
        )
        .order_by(LibraryHold.ready_at, LibraryHold.hold_id)
        .all()
    )
    return [
        Found(
            kind="hold_ready", stage=0, patron=h.patron, about_on=h.pickup_by, hold=h,
            title=h.record.title if h.record is not None else None, item_label=item_label(h.item),
        )
        for h in holds
    ]


def _open_loans(db: Session, org_id) -> list[LibraryLoan]:
    return (
        db.query(LibraryLoan)
        .filter(
            LibraryLoan.organization_id == org_id,
            LibraryLoan.returned_at.is_(None),
            LibraryLoan.patron_id.isnot(None),
        )
        .options(
            selectinload(LibraryLoan.patron),
            selectinload(LibraryLoan.loan_policy),
            selectinload(LibraryLoan.item).selectinload(BibItem.holding).selectinload(BibHolding.record),
        )
        .order_by(LibraryLoan.due_at, LibraryLoan.loan_id)
        .all()
    )


def _loan_notices_made(db: Session, org_id, loan_ids) -> dict:
    """(loan, kind, due day) -> the stages sent or made."""
    made: dict = defaultdict(set)
    if not loan_ids:
        return made
    rows = db.query(LibraryNotice.loan_id, LibraryNotice.kind, LibraryNotice.about_on, LibraryNotice.stage).filter(
        LibraryNotice.organization_id == org_id, LibraryNotice.loan_id.in_(loan_ids),
    )
    for loan_id, kind, about_on, stage in rows:
        made[(loan_id, kind, about_on)].add(stage)
    return made


def _loan_notices(db: Session, org_id, settings: LibrarySettings, now: datetime, zone: ZoneInfo) -> list[Found]:
    soon_days = settings.notices_due_soon_days
    overdue_days = sorted(settings.notices_overdue_days or [])
    if not soon_days and not overdue_days:
        return []
    today = _local_day(now, zone)
    loans = _open_loans(db, org_id)
    made = _loan_notices_made(db, org_id, [loan.loan_id for loan in loans])
    found = []
    for loan in loans:
        due_on = _local_day(loan.due_at, zone)
        about = dict(patron=loan.patron, about_on=due_on, loan=loan,
                     title=_record_title(loan.item), item_label=item_label(loan.item))
        if loan.due_at > now:
            if not soon_days:
                continue
            hourly = loan.loan_policy is not None and loan.loan_policy.loan_period_unit == "hours"
            notice_day = due_on - timedelta(days=soon_days)
            lent_before = _local_day(loan.loaned_at, zone) < notice_day
            if not hourly and lent_before and notice_day <= today and not made[(loan.loan_id, "due_soon", due_on)]:
                found.append(Found(kind="due_soon", stage=0, **about))
            continue
        late = (today - due_on).days
        reached = [i + 1 for i, days in enumerate(overdue_days) if late >= days]
        if not reached:
            continue
        stage = reached[-1]
        sent = made[(loan.loan_id, "overdue", due_on)]
        if not sent or max(sent) < stage:
            found.append(Found(kind="overdue", stage=stage, **about))
    return found


def _lost_notices(db: Session, org_id, now: datetime, zone: ZoneInfo) -> list[Found]:
    already = db.query(LibraryNotice.loan_id).filter(
        LibraryNotice.organization_id == org_id, LibraryNotice.kind == "lost", LibraryNotice.loan_id.isnot(None),
    )
    loans = (
        db.query(LibraryLoan)
        .filter(
            LibraryLoan.organization_id == org_id,
            LibraryLoan.lost_at.isnot(None),
            LibraryLoan.found_at.is_(None),
            LibraryLoan.lost_at >= now - LOST_NOTICE_WITHIN,
            LibraryLoan.patron_id.isnot(None),
            LibraryLoan.loan_id.notin_(already),
        )
        .options(
            selectinload(LibraryLoan.patron),
            selectinload(LibraryLoan.item).selectinload(BibItem.holding).selectinload(BibHolding.record),
        )
        .order_by(LibraryLoan.lost_at, LibraryLoan.loan_id)
        .all()
    )
    return [
        Found(kind="lost", stage=0, patron=loan.patron, about_on=_local_day(loan.due_at, zone), loan=loan,
              title=_record_title(loan.item), item_label=item_label(loan.item))
        for loan in loans
    ]


def due(db: Session, org_id, settings: LibrarySettings, now: datetime) -> list[Found]:
    """The notices to make now, by the library's settings."""
    zone = library_time.zone(db, org_id)
    found = _holds_ready(db, org_id, _local_day(now, zone)) if settings.notices_hold_ready else []
    found += _loan_notices(db, org_id, settings, now, zone)
    if settings.notices_lost:
        found += _lost_notices(db, org_id, now, zone)
    return found


# ---------------------------------------------------------------------------
# The email
# ---------------------------------------------------------------------------

def _day(d: date) -> str:
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def _greeting(patron: LibraryPatron | None) -> str:
    name = _patron_name(patron)
    return f"Dear {name}," if name else "Hello,"


# What each notice says of each copy's day.
_WHEN = {
    "hold_ready": "collect by {day}",
    "due_soon": "due {day}",
    "overdue": "was due {day}",
    "lost": "was due {day}",
}


def _patron_name(patron: LibraryPatron | None) -> str:
    return " ".join(p for p in (patron.given_names, patron.family_name) if p) if patron is not None else ""


def compose(org_name: str, kind: str, notices: list[LibraryNotice], patron: LibraryPatron | None, *,
            footer: str | None, account_url: str | None, can_renew: bool,
            details: dict | None = None, texts: library_notice_texts.Texts | None = None) -> tuple[str, str, str]:
    """Subject, HTML and text of one email about ``notices`` (one kind).
    ``details``: notice id -> a sentence more about it. ``texts``: the
    library's words for it (services/library_notice_texts.py); None,
    Madrona's."""
    texts = texts or library_notice_texts.STANDARD[library_notice_texts.key_for(notices)]
    name = _patron_name(patron)
    subject = library_notice_texts.fill(texts.subject, library=org_name, name="")
    intro = library_notice_texts.fill(texts.opening, library=org_name, name=name).strip()
    closing = library_notice_texts.fill(texts.closing, library=org_name, name=name).strip()
    when_t = _WHEN[kind]
    details = details or {}
    lines = []
    for n in sorted(notices, key=lambda n: (n.about_on, (n.title or "").lower())):
        what = n.title or "A title no longer in the catalog"
        if n.item_label:
            what = f"{what}, {n.item_label}"
        lines.append((what, when_t.format(day=_day(n.about_on)), details.get(n.notice_id)))
    after = []
    if kind == "lost":
        if account_url:
            after.append(("See what you owe in your library account:", account_url))
    elif kind in ("due_soon", "overdue"):
        if account_url and can_renew:
            after.append(("See your loans, and renew them if they can be renewed, in your library account:", account_url))
        elif account_url:
            after.append(("See your loans in your library account:", account_url))
        if not can_renew:
            after.append(("Ask the library if you need them for longer.", None))
    elif account_url:
        after.append(("See your holds in your library account:", account_url))

    text_lines = [_greeting(patron), ""] + ([intro, ""] if intro else [])
    for what, when, more in lines:
        text_lines.append(f"- {what} ({when})")
        if more:
            text_lines.append(f"  {more}")
    for words, url in after:
        text_lines += ["", words] + ([url] if url else [])
    if closing:
        text_lines += ["", closing]
    if footer:
        text_lines += ["", footer]
    text_lines += ["", org_name]
    text_body = "\n".join(text_lines) + "\n"

    esc = html.escape
    p = 'style="margin:0 0 16px 0;font-size:16px;line-height:1.6;color:#1C1C1A;"'
    items = "".join(
        f"<li style=\"margin:0 0 8px 0;\">{esc(what)} <span style=\"color:#55534E;\">({esc(when)})</span>"
        + (f"<br>{esc(more)}" if more else "") + "</li>"
        for what, when, more in lines
    )
    rest = "".join(
        f'<p {p}>{esc(words)}' + (f'<br><a href="{esc(url, quote=True)}" style="color:#8A3F2B;">{esc(url)}</a>' if url else "")
        + "</p>"
        for words, url in after
    )
    pre = '<p style="margin:0 0 16px 0;font-size:16px;line-height:1.6;color:#1C1C1A;white-space:pre-line;">'
    foot = f"{pre}{esc(footer)}</p>" if footer else ""
    opening_html = f"{pre}{esc(intro)}</p>" if intro else ""
    closing_html = f"{pre}{esc(closing)}</p>" if closing else ""
    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>{esc(subject)}</title></head>
<body style="margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;background-color:#ffffff;">
  <div style="max-width:600px;margin:0 auto;padding:40px 20px;">
    <p {p}>{esc(_greeting(patron))}</p>
    {opening_html}
    <ul style="margin:0 0 16px 0;padding-left:20px;font-size:16px;line-height:1.6;color:#1C1C1A;">{items}</ul>
    {rest}
    {closing_html}
    {foot}
    <p {p}>{esc(org_name)}</p>
  </div>
</body>
</html>"""
    return subject, html_body, text_body


def details(db: Session, org_id, kind: str, notices: list[LibraryNotice], now: datetime) -> dict:
    """Notice id -> what more to say about it: for an overdue loan, the day
    it will be counted as lost; for a lost one, what it was charged and what
    is refunded if it comes back."""
    if kind not in ("overdue", "lost"):
        return {}
    zone = library_time.zone(db, org_id)
    currency = library_fines.terms(db, org_id).currency

    def say(amount):
        return library_fines.format_money(amount, currency)

    out = {}
    if kind == "overdue":
        today = _local_day(now, zone)
        for n in notices:
            day = library_lost.lost_on(n.loan, zone) if n.loan is not None else None
            if day is None or day <= today:
                continue
            charged = library_lost.fees(n.loan) is not None
            out[n.notice_id] = (
                f"If it isn't back before {_day(day)}, it will be counted as lost"
                + (" and you will be charged for it." if charged else ".")
            )
        return out
    bills = library_lost.bills(db, org_id, [n.loan for n in notices if n.loan is not None], zone)
    for n in notices:
        bill = bills.get(n.loan_id)
        if bill is None:
            continue
        charged = [
            f"{say(bill.for_copy)} for the copy" if bill.for_copy is not None else None,
            f"{say(bill.processing)} for processing" if bill.processing is not None else None,
        ]
        charged = [c for c in charged if c]
        said = []
        if charged:
            said.append("You have been charged " + " and ".join(charged) + ".")
        if bill.refundable > 0:
            by = f" by {_day(bill.refund_by)}" if bill.refund_by is not None else ""
            said.append(f"If you bring it back{by}, {say(bill.refundable)} is refunded.")
        if said:
            out[n.notice_id] = " ".join(said)
    return out


def account_url(db: Session, org: Organization) -> tuple[str | None, bool]:
    """The patron's account in the public catalog, if they can sign in to it,
    and whether they can renew there."""
    from app.config import get_settings
    from app.services.discovery_service import get_library_catalog_org
    from app.services.library_settings import catalog_accounts

    may = catalog_accounts(db, org.organization_id)
    if not may.accounts or not org.slug or get_library_catalog_org(db, org.slug) is None:
        return None, False
    base = get_settings().app_base_url.rstrip("/")
    return f"{base}/c/{org.slug}/library/patron/account", may.renewals


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def _lock(db: Session, org_id) -> bool:
    return bool(db.execute(
        text("SELECT pg_try_advisory_lock(:ns, hashtext(:org))"), {"ns": _LOCK_NAMESPACE, "org": str(org_id)},
    ).scalar())


def _unlock(db: Session, org_id) -> None:
    db.execute(text("SELECT pg_advisory_unlock(:ns, hashtext(:org))"), {"ns": _LOCK_NAMESPACE, "org": str(org_id)})


def _claim(db: Session, org_id, found: list[Found], now: datetime) -> int:
    """A row for each notice, one batch to a patron and kind. Returns how
    many are for patrons with no email address."""
    batches: dict = {}
    for f in found:
        batch = batches.setdefault((f.patron.patron_id, f.kind), uuid.uuid4())
        db.add(LibraryNotice(
            organization_id=org_id,
            patron_id=f.patron.patron_id,
            kind=f.kind,
            stage=f.stage,
            loan_id=f.loan.loan_id if f.loan is not None else None,
            hold_id=f.hold.hold_id if f.hold is not None else None,
            about_on=f.about_on,
            title=f.title,
            item_label=f.item_label,
            batch_id=batch,
            status="queued" if f.patron.email else "no_address",
            created_at=now,
        ))
    db.flush()
    return sum(1 for f in found if not f.patron.email)


def still_true(n: LibraryNotice) -> bool:
    if n.hold_id is not None:
        return n.hold is not None and n.hold.status == "ready"
    if n.kind == "lost":
        return n.loan is not None and n.loan.lost_at is not None and n.loan.found_at is None
    return n.loan is not None and n.loan.returned_at is None


def _to_send(db: Session, org_id, now: datetime) -> dict:
    """batch -> its notices: those waiting to be sent (just made, or left by a
    run that stopped), and those that failed, to try again."""
    rows = (
        db.query(LibraryNotice)
        .filter(
            LibraryNotice.organization_id == org_id,
            or_(
                LibraryNotice.status == "queued",
                and_(LibraryNotice.status == "failed", LibraryNotice.attempts < MAX_ATTEMPTS),
            ),
        )
        .options(
            selectinload(LibraryNotice.patron),
            selectinload(LibraryNotice.hold),
            selectinload(LibraryNotice.loan),
        )
        .order_by(LibraryNotice.created_at, LibraryNotice.notice_id)
        .all()
    )
    batches: dict = defaultdict(list)
    for n in rows:
        batches[n.batch_id].append(n)
    return batches


def _send_batch(db: Session, org: Organization, settings: LibrarySettings, notices: list[LibraryNotice],
                now: datetime, url: str | None, can_renew: bool, result: Result) -> None:
    from app.services.email_service import get_email_service

    live = [n for n in notices if still_true(n)]
    for n in notices:
        if n not in live:
            # The copy was collected, the loan returned or the copy found:
            # nothing to tell.
            n.status, n.attempts = "failed", MAX_ATTEMPTS
            n.last_error = (
                "No longer needed: the copy was found." if n.kind == "lost"
                else "No longer needed: the hold or loan has closed."
            )
    if not live:
        return
    patron = live[0].patron
    if patron is None or not patron.email:
        for n in live:
            n.status = "no_address"
        result.no_address += len(live)
        return
    subject, html_body, text_body = compose(
        org.name, live[0].kind, live, patron, footer=settings.notices_footer, account_url=url, can_renew=can_renew,
        details=details(db, org.organization_id, live[0].kind, live, now),
        texts=library_notice_texts.words(db, org.organization_id, library_notice_texts.key_for(live)),
    )
    error = None
    try:
        ok = get_email_service().send_email(
            channel="notifications", to=[patron.email], subject=subject, html=html_body, text=text_body,
            tags={"type": "library_notice", "kind": live[0].kind},
        )
        if not ok:
            error = "The email service did not send it."
    except Exception as exc:  # noqa: BLE001 - recorded on the notice, tried again later
        logger.warning("Library notice email failed for org %s: %s", org.organization_id, exc)
        error = "The email service failed."
    for n in live:
        n.attempts += 1
        if error is None:
            n.status, n.sent_at, n.last_error = "sent", now, None
        else:
            n.status, n.last_error = "failed", error
    if error is None:
        result.sent += len(live)
    else:
        result.failed += len(live)
    result.batches.append(live[0].batch_id)


def send(db: Session, org: Organization, *, now: datetime | None = None, scheduled: bool = True) -> Result:
    """Make the library's notices that are due, and send them and any to try
    again. ``scheduled``: keep to the library's sending hours."""
    from app.config import get_settings

    org_id = org.organization_id
    if not get_settings().email_enabled:
        return Result(skipped="email_off")
    settings = db.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first()
    if not notices_on(settings):
        return Result(skipped="off")
    now = now or library_time.now()
    if scheduled:
        local = now.astimezone(library_time.zone(db, org_id)).time()
        if not (SEND_FROM <= local < SEND_UNTIL):
            return Result(skipped="quiet")
    if not _lock(db, org_id):
        return Result(skipped="busy")
    result = Result()
    try:
        result.no_address = _claim(db, org_id, due(db, org_id, settings, now), now)
        db.commit()
        url, can_renew = account_url(db, org)
        for emailed, notices in enumerate(_to_send(db, org_id, now).values()):
            if emailed >= MAX_EMAILS_PER_RUN:
                result.more = True
                break
            _send_batch(db, org, settings, notices, now, url, can_renew, result)
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        # The lock is the connection's, not the transaction's: it outlives a rollback.
        _unlock(db, org_id)
        db.commit()
    return result


def org_ids_with_notices(db: Session) -> list:
    """Libraries with any notice turned on."""
    return [
        row[0] for row in db.query(LibrarySettings.organization_id).filter(or_(
            LibrarySettings.notices_hold_ready.is_(True),
            LibrarySettings.notices_due_soon_days.isnot(None),
            func.cardinality(LibrarySettings.notices_overdue_days) > 0,
            LibrarySettings.notices_lost.is_(True),
        ))
    ]


def run_scheduled(db: Session, now: datetime | None = None) -> dict:
    """Every library with notices on and the Library app on: send what is due."""
    from app.services.discovery_service import public_app_on

    now = now or library_time.now()
    totals = {"libraries": 0, "sent": 0, "failed": 0, "no_address": 0}
    for org_id in org_ids_with_notices(db):
        org = db.query(Organization).filter(Organization.organization_id == org_id).first()
        if org is None or not public_app_on(db, org_id, "library"):
            continue
        try:
            result = send(db, org, now=now, scheduled=True)
        except Exception:  # noqa: BLE001 - one library's failure must not stop the others
            db.rollback()
            logger.exception("Library notices failed for org %s", org_id)
            continue
        if result.skipped is None:
            totals["libraries"] += 1
        totals["sent"] += result.sent
        totals["failed"] += result.failed
        totals["no_address"] += result.no_address
    return totals
