"""Patron data going to other organizations: with the patron's consent, and
logged each time.

A library may give patron data to another organization: an interlibrary
loan system checking its patrons over SIP2, a consortium, a service that
posts its notices. Each such organization is a recipient
(LibraryDataRecipient), named with what it gets the data for.

Consent. A patron's data goes to a recipient only while the patron consents
to it (LibraryPatronConsent): recorded by staff, with how it was given (at
the desk, on a signed form, by email or by telephone), and withdrawn the
same way. A withdrawn consent is kept, and agreeing again
makes a new one, so the history says what was agreed when. A recipient taken
out of use gets nothing, whatever was agreed.

Where data goes, and the log (LibraryDisclosure):

- A SIP2 account another organization runs (its ``recipient_id``) is told
  nothing about a patron who hasn't consented to that organization, not
  even that the card is valid: it is answered as for an unknown card, and
  can't act for them (app/sip2/handlers.py). Messages about a patron who
  has are logged: the recipient, the account, the patron, what, and the
  library's day (``at`` is its start), once a day for each kind. The day,
  not the moment: a loan made at that moment could be found by it, and
  the patron with it, after the loan stops naming them
  (services/library_privacy.py).
- A download of patron data by staff is logged: who, what, how many
  patrons. A patrons file made for a recipient holds only the patrons who
  consented to it, and is logged once for each of them, so each patron's
  log says it went there. One for the library's own use is logged once.
- A report naming patrons, downloaded, is logged as for the library's own
  use.

Staff or the patron reading the patron's record in Madrona is not a
disclosure: staff shown it are in the log of who saw patrons' details
(services/library_reads.py), and changes to it are in its history
(services/entity_audit.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from uuid import UUID

from sqlalchemy import exists, insert
from sqlalchemy.orm import Session

from app.models import (
    LibraryDataRecipient,
    LibraryDisclosure,
    LibraryPatron,
    LibraryPatronConsent,
    LibrarySelfCheckAccount,
)

METHOD_LABELS = {
    "desk": "At the desk",
    "form": "On a signed form",
    "email": "By email",
    "telephone": "By telephone",
}

# What a SIP2 message about a patron tells, or does for them, by its code.
SIP2_WHAT = {
    "23": "Patron status",
    "25": "Patron status",
    "63": "Patron information",
    "01": "Card blocked",
    "11": "Check out",
    "29": "Renewal",
    "65": "Renew all",
    "37": "Payment",
}
CONTACT = "with address, email and telephone"


class SharingRefused(ValueError):
    """Said to staff: why a consent can't be recorded or withdrawn, or a
    recipient changed."""


def recipient(db: Session, org_id: UUID, recipient_id: UUID) -> LibraryDataRecipient | None:
    return db.query(LibraryDataRecipient).filter(
        LibraryDataRecipient.organization_id == org_id, LibraryDataRecipient.recipient_id == recipient_id,
    ).one_or_none()


def current_consent(db: Session, patron_id: UUID, recipient_id: UUID) -> LibraryPatronConsent | None:
    return db.query(LibraryPatronConsent).filter(
        LibraryPatronConsent.patron_id == patron_id,
        LibraryPatronConsent.recipient_id == recipient_id,
        LibraryPatronConsent.withdrawn_at.is_(None),
    ).one_or_none()


def consented_clause(recipient_id: UUID):
    """Patrons who consent now to ``recipient_id``, for a query of patrons."""
    C = LibraryPatronConsent
    return exists().where(
        C.patron_id == LibraryPatron.patron_id, C.recipient_id == recipient_id, C.withdrawn_at.is_(None),
    )


def may_share(db: Session, patron: LibraryPatron, recipient_: LibraryDataRecipient) -> bool:
    """Whether ``patron``'s data may go to ``recipient_`` now."""
    return recipient_.is_active and current_consent(db, patron.patron_id, recipient_.recipient_id) is not None


def give(
    db: Session, org_id: UUID, patron: LibraryPatron, recipient_: LibraryDataRecipient, *, how: str,
    note: str | None, user_id: UUID | None, now: datetime,
) -> LibraryPatronConsent:
    """Record ``patron``'s consent to their data going to ``recipient_``."""
    if how not in METHOD_LABELS:
        raise SharingRefused("Say how the patron agreed: at the desk, on a form, by email or by telephone.")
    if not recipient_.is_active:
        raise SharingRefused(f"Nothing goes to {recipient_.name} now, so there is nothing to agree to.")
    if current_consent(db, patron.patron_id, recipient_.recipient_id) is not None:
        raise SharingRefused(f"The patron has agreed to {recipient_.name} already.")
    consent = LibraryPatronConsent(
        organization_id=org_id, patron_id=patron.patron_id, recipient_id=recipient_.recipient_id,
        given_at=now, given_by_id=user_id, given_how=how, note=(note or "").strip() or None,
    )
    db.add(consent)
    db.flush()
    return consent


def withdraw(db: Session, consent: LibraryPatronConsent, *, how: str, user_id: UUID | None,
             now: datetime) -> LibraryPatronConsent:
    """The patron no longer consents: from now on nothing more goes."""
    if how not in METHOD_LABELS:
        raise SharingRefused("Say how the patron withdrew: at the desk, on a form, by email or by telephone.")
    if consent.withdrawn_at is not None:
        raise SharingRefused("That consent was withdrawn already.")
    consent.withdrawn_at = max(now, consent.given_at)
    consent.withdrawn_by_id = user_id
    consent.withdrawn_how = how
    db.flush()
    return consent


def sip2_what(code: str, account: LibrarySelfCheckAccount) -> str:
    what = SIP2_WHAT.get(code, f"SIP2 message {code}")
    if code == "63" and account.shares_contact:
        what = f"{what}, {CONTACT}"
    return what


def sip2_day(db: Session, org_id: UUID, now: datetime) -> datetime:
    """The start of the library's day ``now`` falls in: when a SIP2
    disclosure is logged as made."""
    from app.services import library_time

    zone = library_time.zone(db, org_id)
    return datetime.combine(now.astimezone(zone).date(), time(0), tzinfo=zone)


def log_sip2(db: Session, account: LibrarySelfCheckAccount, patron_id: UUID, code: str, now: datetime) -> None:
    """An account another organization runs was told about a patron, or
    acted for them: logged once a day for each patron, account and kind of
    message, by the day, not the moment. A loan made at that moment would
    otherwise be found by it, and the patron with it, after the loan stops
    naming them (services/library_privacy.py)."""
    day = sip2_day(db, account.organization_id, now)
    what = sip2_what(code, account)
    D = LibraryDisclosure
    logged = db.query(D.disclosure_id).filter(
        D.organization_id == account.organization_id, D.channel == "sip2", D.patron_id == patron_id,
        D.self_check_account_id == account.self_check_account_id, D.at == day, D.what == what,
    ).first()
    if logged is not None:
        return
    db.add(D(
        organization_id=account.organization_id, at=day, channel="sip2", recipient_id=account.recipient_id,
        self_check_account_id=account.self_check_account_id, patron_id=patron_id, patrons=1, what=what,
    ))


def log_export(
    db: Session, org_id: UUID, *, what: str, user_id: UUID | None, now: datetime, patrons: int,
    recipient_id: UUID | None = None, patron_ids: list[UUID] | None = None,
) -> None:
    """Staff downloaded patron data: for a recipient, a line for each patron
    in it (``patron_ids``); for the library's own use, one line."""
    what = what[:500]
    if recipient_id is not None and patron_ids:
        db.execute(insert(LibraryDisclosure), [
            {"organization_id": org_id, "at": now, "channel": "export", "recipient_id": recipient_id,
             "user_id": user_id, "patron_id": patron_id, "patrons": 1, "what": what}
            for patron_id in patron_ids
        ])
        return
    db.add(LibraryDisclosure(
        organization_id=org_id, at=now, channel="export", recipient_id=recipient_id, user_id=user_id,
        patrons=patrons, what=what,
    ))


@dataclass(frozen=True)
class InUse:
    consents: int
    accounts: int
    disclosures: int

    @property
    def any(self) -> bool:
        return bool(self.consents or self.accounts or self.disclosures)


def in_use(db: Session, recipient_: LibraryDataRecipient) -> InUse:
    rid = recipient_.recipient_id
    return InUse(
        consents=db.query(LibraryPatronConsent).filter(LibraryPatronConsent.recipient_id == rid).count(),
        accounts=db.query(LibrarySelfCheckAccount).filter(LibrarySelfCheckAccount.recipient_id == rid).count(),
        disclosures=db.query(LibraryDisclosure).filter(LibraryDisclosure.recipient_id == rid).count(),
    )
