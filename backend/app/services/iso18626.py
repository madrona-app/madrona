"""ISO 18626: the messages interlibrary loan systems send each other.

The library that wants something sends a ``request``, then says what it does
with it (``requestingAgencyMessage``: Received, ShippedReturn, Renew...); the
one asked says how it is getting on (``supplyingAgencyMessage``: WillSupply,
Loaned, Unfilled...). Each is answered at once by a confirmation, which says
only that it was understood, or why not.

Here they are read and written; what is done about them is ill_outside.py's
and ill_outside_in.py's. Written as version 1.2's schema has it, elements in its
order; read forgivingly, whatever the order or namespace.

A library is known by a symbol, written here ``TYPE:VALUE`` (``ISIL:US-MB``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from xml.etree import ElementTree

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeTree

NAMESPACE = "http://illtransactions.org/2013/iso18626"
VERSION = "1.2"
MEDIA_TYPE = "application/xml"
# Larger than any message is.
MOST_BYTES = 256 * 1024

REQUEST, SUPPLIER, REQUESTER = "request", "supplyingAgencyMessage", "requestingAgencyMessage"
KINDS = (REQUEST, SUPPLIER, REQUESTER)

# What can be wrong with a message.
BAD, BAD_ACTION, BAD_REASON, BAD_VALUE = (
    "BadlyFormedMessage", "UnsupportedActionType", "UnsupportedReasonForMessageType", "UnrecognisedDataValue")

ElementTree.register_namespace("ill", NAMESPACE)


class BadMessage(ValueError):
    """It isn't an ISO 18626 message."""


def symbol_parts(symbol: str) -> tuple[str, str]:
    """A symbol's type and value. With no type, it is an ISIL."""
    kind, colon, value = symbol.strip().partition(":")
    return (kind.strip().upper(), value.strip()) if colon else ("ISIL", kind.strip())


def same_symbol(one: str | None, other: str | None) -> bool:
    return bool(one and other) and [p.lower() for p in symbol_parts(one)] == [p.lower() for p in symbol_parts(other)]


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


class Message:
    """A message, or a confirmation of one. What is in it is found by the
    names of the elements it is in, whatever their namespace:
    ``message.text("header/requestingAgencyRequestId")``."""

    def __init__(self, element):
        self.kind = _local(element.tag)
        self._element = element

    def _find(self, path: str) -> list:
        found = [self._element]
        for name in path.split("/"):
            found = [child for element in found for child in element if _local(child.tag) == name]
        return found

    def text(self, path: str) -> str | None:
        """The first that says something."""
        return next(iter(self.texts(path)), None)

    def texts(self, path: str) -> list[str]:
        return [text for text in ((e.text or "").strip() for e in self._find(path)) if text]

    def day(self, path: str) -> date | None:
        # A time, or a day: either way it begins with the day.
        try:
            return date.fromisoformat((self.text(path) or "")[:10])
        except ValueError:
            return None

    def symbol(self, path: str) -> str | None:
        """The library named at ``path``."""
        value = self.text(f"{path}/agencyIdValue")
        return f"{(self.text(f'{path}/agencyIdType') or 'ISIL').upper()}:{value}" if value else None

    def pairs(self, path: str, key: str, value: str) -> list[tuple[str, str]]:
        """Each of the elements at ``path``, as its ``key`` (in capitals) and ``value``."""
        each = [Message(e) for e in self._find(path)]
        return [((m.text(key) or "").upper(), m.text(value)) for m in each if m.text(value)]


def read(data: bytes) -> Message:
    """BadMessage if it isn't one."""
    try:
        root = SafeTree.fromstring(data, forbid_dtd=True)
    except (ElementTree.ParseError, DefusedXmlException, ValueError, LookupError) as error:
        raise BadMessage("It isn't well-formed XML") from error
    inside = [child for child in root if _local(child.tag)]
    if _local(root.tag) != "ISO18626Message" or len(inside) != 1:
        raise BadMessage("It isn't an ISO18626Message with one message in it")
    return Message(inside[0])


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

_NOT_XML = re.compile(r"[^\t\n\r\x20-퟿-�\U00010000-\U0010ffff]")


def _add(parent, name: str, value) -> None:
    """Put ``value`` in an element in ``parent``: a list, of what is in it
    ((name, value), ...); or what it says. None isn't put in."""
    if value is None:
        return
    element = ElementTree.SubElement(parent, f"{{{NAMESPACE}}}{name}")
    if isinstance(value, list):
        for pair in value:
            _add(element, *pair)
    elif isinstance(value, datetime):
        element.text = value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    elif isinstance(value, date):
        # Days are times here: the end of it, wherever it is read.
        element.text = f"{value.isoformat()}T23:59:59Z"
    else:
        element.text = _NOT_XML.sub(" ", str(value))


def _write(kind: str, inside: list) -> str:
    root = ElementTree.Element(f"{{{NAMESPACE}}}ISO18626Message", {f"{{{NAMESPACE}}}version": VERSION})
    _add(root, kind, inside)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ElementTree.tostring(root, encoding="unicode")


def _agency(symbol: str | None) -> list | None:
    if not symbol:
        return None
    kind, value = symbol_parts(symbol)
    return [("agencyIdType", kind), ("agencyIdValue", value)]


@dataclass(frozen=True)
class Header:
    """Who a message is between, and what it is about: what each calls it."""
    supplier: str
    requester: str
    requester_id: str
    supplier_id: str | None = None
    account: str | None = None
    password: str | None = None

    def out(self, at: datetime) -> list:
        signed = [("accountId", self.account or None), ("securityCode", self.password or None)]
        return [
            ("supplyingAgencyId", _agency(self.supplier)), ("requestingAgencyId", _agency(self.requester)),
            ("multipleItemRequestId", ""), ("timestamp", at), ("requestingAgencyRequestId", self.requester_id),
            ("supplyingAgencyRequestId", self.supplier_id or None),
            ("requestingAgencyAuthentication", signed if self.account or self.password else None),
        ]


@dataclass(frozen=True)
class Place:
    """A library, and where to send it things."""
    name: str
    contact: str | None = None
    street: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None

    @property
    def address(self) -> list | None:
        if not (self.street or self.city):
            return None
        return [("line1", self.street or self.name), ("locality", self.city or None),
                ("postalCode", self.postal_code or None), ("region", self.state or None)]


@dataclass(frozen=True)
class Wanted:
    title: str
    author: str | None = None
    edition: str | None = None
    publisher: str | None = None
    year: int | None = None
    type: str | None = None
    isbns: tuple[str, ...] = ()
    oclc: str | None = None
    lccn: str | None = None


def request(header: Header, at: datetime, wanted: Wanted, borrower: Place, *, needed_by: date | None = None,
            note: str | None = None) -> str:
    """One library asks another for something. It says nothing of who it is for."""
    records = [("OCLC", wanted.oclc), ("LCCN", wanted.lccn)]
    published = [("publisher", wanted.publisher), ("publicationType", wanted.type), ("publicationDate", wanted.year)]
    return _write(REQUEST, [
        ("header", header.out(at)),
        ("bibliographicInfo", [
            ("title", wanted.title), ("author", wanted.author), ("edition", wanted.edition),
            *(("bibliographicItemId", [("bibliographicItemIdentifier", isbn), ("bibliographicItemIdentifierCode", "ISBN")])
              for isbn in wanted.isbns),
            *(("bibliographicRecordId", [("bibliographicRecordIdentifierCode", code), ("bibliographicRecordIdentifier", n)])
              for code, n in records if n),
        ]),
        ("publicationInfo", published if any(value for _, value in published) else None),
        ("serviceInfo", [("requestType", "New"), ("serviceType", "Loan"), ("needBeforeDate", needed_by), ("note", note)]),
        ("requestedDeliveryInfo", [("sortOrder", 1), ("address", [("physicalAddress", borrower.address)])]
         if borrower.address else None),
        ("requestingAgencyInfo", [("name", borrower.name), ("contactName", borrower.contact)]),
    ])


def from_requester(header: Header, at: datetime, action: str, note: str | None = None) -> str:
    """What the library that asked for something has done."""
    return _write(REQUESTER, [("header", header.out(at)), ("action", action), ("note", note)])


def from_supplier(
    header: Header, at: datetime, reason: str, status: str, *, yes: bool | None = None, note: str | None = None,
    unfilled: str | None = None, due_on: date | None = None, sent_at: datetime | None = None,
    item: str | None = None, return_to: Place | None = None,
) -> str:
    """How the library asked for something is getting on."""
    return _write(SUPPLIER, [
        ("header", header.out(at)),
        ("messageInfo", [("reasonForMessage", reason), ("answerYesNo", None if yes is None else "Y" if yes else "N"),
                         ("note", note), ("reasonUnfilled", unfilled)]),
        ("statusInfo", [("status", status), ("dueDate", due_on), ("lastChange", at)]),
        ("deliveryInfo", [("dateSent", sent_at), ("itemId", item)] if sent_at else None),
        ("returnInfo", [("name", return_to.name), ("physicalAddress", return_to.address)] if return_to else None),
    ])


def confirm(message: Message | None, at: datetime, error: tuple[str, str | None] | None = None) -> str:
    """The answer to a message: it was understood, or ``error`` (which of those
    above, and what)."""
    kind = message.kind if message is not None and message.kind in KINDS else REQUEST

    def said(path: str) -> str | None:
        return message.text(path) if message is not None else None

    sent = said("header/timestamp")
    return _write(f"{kind}Confirmation", [
        ("confirmationHeader", [
            ("supplyingAgencyId", _agency(message.symbol("header/supplyingAgencyId") if message else None)),
            ("requestingAgencyId", _agency(message.symbol("header/requestingAgencyId") if message else None)),
            ("timestamp", at), ("requestingAgencyRequestId", said("header/requestingAgencyRequestId")),
            # When theirs was sent, as they wrote it.
            ("timestampReceived", sent or at), ("messageStatus", "ERROR" if error else "OK"),
        ]),
        ("reasonForMessage", said("messageInfo/reasonForMessage") if kind == SUPPLIER else None),
        ("action", said("action") if kind == REQUESTER else None),
        ("errorData", [("errorType", error[0]), ("errorValue", error[1])] if error else None),
    ])
