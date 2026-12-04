"""The SIP2 wire format: reading a message from a self-check machine, and
writing one back.

SIP2 (3M Standard Interchange Protocol, version 2.00) is a line protocol.
A message is two digits naming it, then fixed-length fields in a set order,
then variable-length fields, each a two-letter identifier, its value and a
``|``; it ends with a carriage return. With error detection on, a message
ends ``AY`` and one digit (a sequence number) then ``AZ`` and four hex
digits: the checksum. The checksum is the two's complement of the 16-bit sum
of every byte of the message up to and including ``AZ``. The specification's
own example, ``9900302.00AY1AZFCA5``, is checked in the tests.

Dates in fixed fields are 18 characters, ``YYYYMMDDZZZZHHMMSS``: the zone is
four spaces for local time.

Nothing here touches the database: ``parse`` gives a ``Message``, and
``Reply`` builds the bytes to send.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

#: The fixed-length fields of each message a self-check machine sends, in
#: order: (name, length).
REQUEST_FIXED: dict[str, tuple[tuple[str, int], ...]] = {
    "01": (("card_retained", 1), ("transaction_date", 18)),
    "09": (("no_block", 1), ("transaction_date", 18), ("return_date", 18)),
    "11": (("sc_renewal_policy", 1), ("no_block", 1), ("transaction_date", 18), ("nb_due_date", 18)),
    "15": (("hold_mode", 1), ("transaction_date", 18)),
    "17": (("transaction_date", 18),),
    "19": (("transaction_date", 18),),
    "23": (("language", 3), ("transaction_date", 18)),
    "25": (("transaction_date", 18),),
    "29": (("third_party_allowed", 1), ("no_block", 1), ("transaction_date", 18), ("nb_due_date", 18)),
    "35": (("transaction_date", 18),),
    "37": (("transaction_date", 18), ("fee_type", 2), ("payment_type", 2), ("currency_type", 3)),
    "63": (("language", 3), ("transaction_date", 18), ("summary", 10)),
    "65": (("transaction_date", 18),),
    "93": (("uid_algorithm", 1), ("pwd_algorithm", 1)),
    "96": (),
    "97": (),
    "99": (("status_code", 1), ("max_print_width", 3), ("protocol_version", 4)),
}

#: The longest message read; anything longer ends the connection.
MAX_MESSAGE_BYTES = 4096

# Error detection: AY and a sequence digit (some machines leave it out), then
# AZ and the checksum.
_TRAILER = re.compile(rb"(?:AY(\d))?AZ([0-9A-Fa-f]{4})$")


class SipError(ValueError):
    """A message that can't be read: unknown, too short, or a bad checksum."""


def checksum(data: bytes) -> str:
    """The SIP2 checksum of ``data`` (everything up to and including "AZ")."""
    return f"{(-sum(data)) & 0xFFFF:04X}"


@dataclass
class Message:
    """A message read from a self-check machine."""

    code: str
    fixed: dict[str, str]
    # Each variable field in the order sent; a field may repeat.
    fields: list[tuple[str, str]]
    # The sequence number if the machine uses error detection ("" when it
    # sends a checksum without one); None if it doesn't.
    sequence: str | None = None

    def get(self, tag: str, default: str | None = None) -> str | None:
        """The first value of field ``tag``, or ``default``."""
        for name, value in self.fields:
            if name == tag:
                return value
        return default

    def flag(self, name: str) -> bool:
        """A fixed Y/N field, as a bool."""
        return self.fixed.get(name, "").upper() == "Y"


def parse(raw: bytes, encoding: str = "utf-8") -> Message:
    """Read one message (without its carriage return). Raises ``SipError``
    for one that can't be read; a bad checksum is ``SipError`` too, so the
    caller can ask the machine to send it again."""
    raw = raw.rstrip(b"\r\n")
    if len(raw) < 2:
        raise SipError("empty message")
    sequence = None
    body = raw
    trailer = _TRAILER.search(raw)
    if trailer:
        if checksum(raw[: trailer.start(2)]) != trailer.group(2).decode("ascii").upper():
            raise SipError("bad checksum")
        sequence = trailer.group(1).decode("ascii") if trailer.group(1) else ""
        body = raw[: trailer.start()]
    text = body.decode(encoding, errors="replace")
    code = text[:2]
    if code not in REQUEST_FIXED:
        raise SipError(f"unknown message {code!r}")
    position, fixed = 2, {}
    for name, length in REQUEST_FIXED[code]:
        if len(text) < position + length:
            raise SipError(f"message {code} is too short")
        fixed[name] = text[position: position + length]
        position += length
    fields = []
    for part in text[position:].split("|"):
        if len(part) >= 2:
            fields.append((part[:2], part[2:]))
    return Message(code=code, fixed=fixed, fields=fields, sequence=sequence)


def sip_datetime(moment: datetime, zone: ZoneInfo) -> str:
    """``moment`` as a SIP2 date: local time in ``zone``, the zone left as
    four spaces."""
    local = moment.astimezone(zone)
    return local.strftime("%Y%m%d") + "    " + local.strftime("%H%M%S")


def clean(value) -> str:
    """A value safe in a variable field: no field separator, no line breaks."""
    text = "" if value is None else str(value)
    return text.replace("|", "/").replace("\r", " ").replace("\n", " ")


def yes_no(value: bool) -> str:
    return "Y" if value else "N"


@dataclass
class Reply:
    """A message to send: its code, its fixed fields as one string, and its
    variable fields. Empty values are left out, except those named in
    ``always`` (fields the specification requires)."""

    code: str
    fixed: str = ""
    fields: list[tuple[str, str | None]] = field(default_factory=list)

    def add(self, tag: str, value, *, always: bool = False) -> Reply:
        if value is None or value == "":
            if always:
                self.fields.append((tag, ""))
            return self
        self.fields.append((tag, clean(value)))
        return self

    def encode(self, encoding: str = "utf-8", sequence: str | None = None) -> bytes:
        """The bytes to send, ending in a carriage return; with ``sequence``
        (the machine uses error detection), with AY and AZ."""
        text = self.code + self.fixed + "".join(f"{tag}{value}|" for tag, value in self.fields)
        data = text.encode(encoding, errors="replace")
        if sequence is not None:
            data += (f"AY{sequence}AZ" if sequence else "AZ").encode("ascii")
            data += checksum(data).encode("ascii")
        return data + b"\r"
