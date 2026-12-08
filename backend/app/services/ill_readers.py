"""Interlibrary loan: readers, on the pages they have (routers/ill_readers.py).

A reader isn't one of the organization's people, and has no account here:
their library knows who they are. Where its system can be asked (SIP2, set up
on its Bridge connection), it is: is this card good, and is this its PIN
(``check``)? Those it vouches for can sign in, to see what they have asked
for; and, if their library lets them, ask other libraries without its staff
looking first. Anyone else's request waits for the staff to look at it.

Signed in, who they are is in their cookie, which only this server can read
(``seal``, ``unseal``), for half an hour after they last did something.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass

from cryptography.fernet import InvalidToken
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.connectors.core import library_system
from app.models import ConnectorInstance, IllLibrary, IllRequest, IllSettings, Organization
from app.services.ill_requests import PATRON_FIELDS, Problem
from app.services.oidc_client import _fernet
from app.sip2 import client as sip2

logger = logging.getLogger(__name__)

OFF, REVIEW, DIRECT = "off", "review", "direct"

# What counts towards how much a reader may ask for at once: until it is on
# its way back.
WAITING = ("review", "asking", "unfilled", "sending", "shipped", "received")
# What a reader can change their mind about. After that, it is being sent.
CANCELLABLE = ("review", "asking", "unfilled")
# How long a library's system has to say whether a card is good.
CHECK_SECONDS = 8

COOKIE = "madrona_ill_reader"
IDLE_SECONDS = 30 * 60
MOST_SECONDS = 4 * 60 * 60
# How old it is before it is given again, to last longer.
RENEW_SECONDS = 5 * 60
_PURPOSE = b"interlibrary loan reader"


@dataclass(frozen=True)
class Reader:
    """Someone their library's system has vouched for."""
    library_id: uuid.UUID
    card: str
    name: str | None = None
    email: str | None = None
    phone: str | None = None


# ---------------------------------------------------------------------------
# Signed in
# ---------------------------------------------------------------------------

def seal(org_id: uuid.UUID, reader: Reader, since: int | None = None) -> str:
    """What is in a reader's cookie. ``since``: when they signed in."""
    said = {**asdict(reader), "library_id": str(reader.library_id), "org": str(org_id),
            "since": since if since is not None else int(time.time())}
    return _fernet(_PURPOSE).encrypt(json.dumps(said).encode()).decode()


def unseal(org_id: uuid.UUID, token: str | None) -> tuple[Reader, int, bool] | None:
    """Who a cookie says is signed in, since when, and whether to give it
    again; None if nobody, or not to this group, or it has been too long."""
    if not token:
        return None
    fernet = _fernet(_PURPOSE)
    try:
        said = json.loads(fernet.decrypt(token.encode(), ttl=IDLE_SECONDS))
        given = fernet.extract_timestamp(token.encode())
        if said.pop("org") != str(org_id):
            return None
        since = said.pop("since")
        reader = Reader(**{**said, "library_id": uuid.UUID(said["library_id"])})
    except (InvalidToken, ValueError, KeyError, TypeError):
        return None
    now = time.time()
    if now - since > MOST_SECONDS:
        return None
    return reader, since, now - given > RENEW_SECONDS


# ---------------------------------------------------------------------------
# What a library lets its readers do
# ---------------------------------------------------------------------------

def pages_of(db: Session, slug: str) -> tuple[Organization, IllSettings] | None:
    """The organization whose pages for readers are at a slug, and its
    settings; None if it has none, or has them turned off."""
    from app.services.discovery_service import get_public_org

    org = get_public_org(db, slug, "bridge")
    settings = None if org is None else db.query(IllSettings).filter(
        IllSettings.organization_id == org.organization_id, IllSettings.reader_pages).first()
    return None if settings is None else (org, settings)


def mode(library: IllLibrary, settings: IllSettings) -> str:
    """Whether a library's readers may ask for things themselves: OFF, REVIEW
    (its staff look first) or DIRECT (unless they aren't known)."""
    if not (settings.reader_pages and library.is_active and library.borrows):
        return OFF
    return library.reader_requests or settings.reader_requests


def card_targets(db: Session, org_id: uuid.UUID, libraries: list[IllLibrary]) -> dict[uuid.UUID, sip2.Target]:
    """Where each library's cards are checked, of those whose can be."""
    ids = {lib.connector_instance_id for lib in libraries if lib.connector_instance_id}
    if not ids:
        return {}
    connections = {
        c.connector_instance_id: library_system.card_target_of(c.config)
        for c in db.query(ConnectorInstance).filter(
            ConnectorInstance.organization_id == org_id, ConnectorInstance.status == "active",
            ConnectorInstance.connector_instance_id.in_(ids))
    }
    found = {lib.library_id: connections.get(lib.connector_instance_id) for lib in libraries}
    return {library_id: target for library_id, target in found.items() if target is not None}


def check(target: sip2.Target, card: str, pin: str) -> sip2.Person | None:
    """What a library's system says of a card and PIN; None if it doesn't
    answer. Takes seconds: hold no database connection meanwhile."""
    try:
        return asyncio.run(sip2.ask_about(target, card, pin, seconds=CHECK_SECONDS))
    except sip2.SipClientError as error:
        logger.warning("Interlibrary loan: a card couldn't be checked with %s: %s", target.host, error.message)
        return None


def known(person: sip2.Person | None) -> bool:
    """Whether a library's system vouches for someone: it knows their card,
    and that the PIN is right."""
    return person is not None and person.valid and person.pin_ok is True


# ---------------------------------------------------------------------------
# What they have asked for
# ---------------------------------------------------------------------------

def of_card(org_id: uuid.UUID, library_id: uuid.UUID, card: str) -> list:
    """Filters: what was asked for with a card."""
    return [IllRequest.organization_id == org_id, IllRequest.borrower_id == library_id,
            func.lower(IllRequest.patron_barcode) == card.strip().lower()]


def is_theirs(request: IllRequest, reader: Reader) -> bool:
    return (request.borrower_id == reader.library_id
            and (request.patron_barcode or "").strip().lower() == reader.card.strip().lower())


def is_remembered(request: IllRequest) -> bool:
    """Whether who a request is for hasn't been forgotten: after that, nobody
    can be shown it as theirs."""
    return any(getattr(request, name) for name in PATRON_FIELDS)


def check_room(db: Session, org_id: uuid.UUID, library: IllLibrary, card: str, email: str | None, title: str,
               settings: IllSettings) -> None:
    """Problem if a reader has asked for as much as they may, or for the same
    thing already."""
    same = [func.lower(IllRequest.patron_barcode) == card.lower()]
    if email:
        same.append(func.lower(IllRequest.patron_email) == email.lower())
    waiting = db.query(IllRequest.title).filter(
        IllRequest.organization_id == org_id, IllRequest.borrower_id == library.library_id,
        IllRequest.status.in_(WAITING), or_(*same)).all()
    if any(t.lower() == title.lower() for (t,) in waiting):
        raise Problem("You have asked for that already")
    most = library.reader_limit or settings.reader_limit
    if len(waiting) >= most:
        raise Problem(f"You can ask for {most} {'thing' if most == 1 else 'things'} at once. "
                      "When you bring one back, or cancel one, you can ask for another")
