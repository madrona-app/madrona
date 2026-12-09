"""A SIP2 client: ask a library's own system who a reader is.

The other side of app/sip2/server.py, for the library systems that
interlibrary loan connects to (connectors/core/library_system.py). It asks one
thing of them (services/ill_readers.py): is this card good, is this its PIN, and whose
is it? One connection each time: sign in if the system wants that (93), say
hello (99), ask (63), hang up.

Systems differ in what they leave out, so little is relied on: the answer's
fixed part, and BL (the card is good) and CQ (so is the PIN), each Y or N.

What goes wrong is a ``SipClientError`` whose message can be shown to staff. A
PIN is sent as it is, so a system should be reached by TLS, or a tunnel, where
it offers one. Where it may connect: as the Z39.50 client (z3950/client.py).
"""

from __future__ import annotations

import asyncio
import re
import ssl
from dataclasses import dataclass
from datetime import datetime

from app.sip2.protocol import checksum
from app.z3950.client import Z3950Error, resolve

DEFAULT_PORT = 6001
DEFAULT_SECONDS = 10
MAX_ANSWER_BYTES = 16 * 1024
# The fixed part of a Patron Information Response, after its 64: patron
# status, language, date, and six counts.
_STATUS, _FIXED = 14, 14 + 3 + 18 + 6 * 4


class SipClientError(Exception):
    """What went wrong, in words for staff. ``kind`` is one of:

    address      the address isn't one, doesn't exist or isn't allowed
    unreachable  nothing answered there
    timeout      it took too long
    refused      it answered, but wouldn't let us in
    protocol     it answered with something that isn't SIP2, or hung up
    """

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind, self.message = kind, message


@dataclass(frozen=True)
class Target:
    """A library system's SIP2 server."""
    host: str
    port: int = DEFAULT_PORT
    tls: bool = False
    user: str | None = None
    password: str | None = None
    # What it calls this connection, and the library, if it wants to be told.
    location: str | None = None
    institution: str | None = None


@dataclass(frozen=True)
class Person:
    """What a library's system says of a card."""
    valid: bool
    # None: it doesn't say whether the PIN is right.
    pin_ok: bool | None = None
    # It is good, but can't be used to borrow now.
    blocked: bool = False
    name: str | None = None
    email: str | None = None
    phone: str | None = None


def sendable(text: str) -> bool:
    """Whether ``text`` can be sent: a field ends at a ``|`` and a message at
    the end of a line."""
    return bool(text.strip()) and text.isprintable() and "|" not in text


async def ask_about(target: Target, card: str, pin: str, *, seconds: float = DEFAULT_SECONDS) -> Person:
    """What a library's system says of a card and its PIN."""
    if not sendable(card) or not sendable(pin):
        return Person(valid=False, pin_ok=False)
    return _person(await _in_time(_ask_about(target, card.strip(), pin), target, seconds))


async def try_out(target: Target, *, seconds: float = DEFAULT_SECONDS) -> None:
    """Sign in and say hello. SipClientError if that doesn't work."""
    async def hello():
        async with await _Connection.open(target):
            pass

    await _in_time(hello(), target, seconds)


async def _in_time(doing, target: Target, seconds: float):
    try:
        return await asyncio.wait_for(doing, seconds)
    except asyncio.TimeoutError:
        raise SipClientError("timeout", f"{target.host} didn't answer in {seconds:g} seconds") from None


async def _ask_about(target: Target, card: str, pin: str) -> str:
    async with await _Connection.open(target) as connection:
        return await connection.ask(
            "63", "001" + f"{datetime.now():%Y%m%d    %H%M%S}" + " " * 10,
            (("AO", connection.institution), ("AA", card), ("AC", ""), ("AD", pin)), expect="64")


def _person(answer: str) -> Person:
    body = answer[2:]
    if len(body) < _FIXED:
        raise SipClientError("protocol", "What the library's system said about the card can't be read")
    status, fields = body[:_STATUS], _fields(body[_FIXED:])
    valid, pin = fields.get("BL", "").upper(), fields.get("CQ", "").upper()
    return Person(
        # One that doesn't say whether it is good gives its owner's name only if so.
        valid=valid == "Y" if valid else bool(fields.get("AE", "").strip()),
        pin_ok={"Y": True, "N": False}.get(pin),
        # The first of what it denies: lending.
        blocked=status[:1].upper() == "Y",
        name=fields.get("AE", "").strip()[:200] or None,
        email=fields.get("BE", "").strip()[:255] or None,
        phone=fields.get("BF", "").strip()[:50] or None,
    )


def _fields(text: str) -> dict[str, str]:
    """The first of each variable field."""
    out: dict[str, str] = {}
    for part in text.split("|"):
        if len(part) >= 2:
            out.setdefault(part[:2], part[2:])
    return out


def message(code: str, fixed: str, fields, sequence: int) -> bytes:
    """A message as sent, with error detection."""
    body = code + fixed + "".join(f"{tag}{value}|" for tag, value in fields) + f"AY{sequence}AZ"
    data = body.encode("utf-8")
    return data + checksum(data).encode("ascii") + b"\r"


class _Connection:
    """A session with a library system, signed in."""

    def __init__(self, target: Target, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.target, self._reader, self._writer = target, reader, writer
        self.institution = target.institution or ""
        self._sequence = 0

    @classmethod
    async def open(cls, target: Target) -> "_Connection":
        try:
            address = await resolve(target.host, target.port)
        except Z3950Error as error:
            raise SipClientError("address", error.message) from None
        try:
            reader, writer = await asyncio.open_connection(
                address, target.port, ssl=ssl.create_default_context() if target.tls else None,
                server_hostname=target.host if target.tls else None, limit=MAX_ANSWER_BYTES)
        except ssl.SSLError:
            raise SipClientError("unreachable", f"{target.host} didn't make a secure connection. "
                                                "Check whether its system uses one") from None
        except OSError:
            raise SipClientError("unreachable", f"Nothing answered at {target.host}, port {target.port}") from None
        connection = cls(target, reader, writer)
        try:
            await connection._sign_in()
        except BaseException:
            connection.close()
            raise
        return connection

    async def __aenter__(self) -> "_Connection":
        return self

    async def __aexit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        try:
            self._writer.close()
        except Exception:  # noqa: BLE001 - already as good as closed
            pass

    async def _sign_in(self) -> None:
        if self.target.user:
            answer = await self.ask("93", "00", (
                ("CN", self.target.user), ("CO", self.target.password or ""), ("CP", self.target.location or "")),
                expect="94")
            if answer[2:3] != "1":
                raise SipClientError("refused", "The library's system didn't accept the user name and password")
        answer = await self.ask("99", "00802.00", (), expect="98")
        # 98, its fixed part (six Y/N, two threes, a date and a version), then who it is.
        if not self.institution:
            self.institution = _fields(answer[2 + 6 + 3 + 3 + 18 + 4:]).get("AO", "")

    async def ask(self, code: str, fixed: str, fields, *, expect: str) -> str:
        """Ask something, and read the answer: without its checksum."""
        try:
            self._writer.write(message(code, fixed, fields, self._sequence))
            self._sequence = (self._sequence + 1) % 10
            await self._writer.drain()
            answer = await self._line()
        except (asyncio.LimitOverrunError, asyncio.IncompleteReadError, ValueError):
            raise SipClientError("protocol", "What answered isn't a SIP2 server, or it hung up. "
                                             "Check the address and port") from None
        except ssl.SSLError:
            raise SipClientError("unreachable", f"{self.target.host} didn't keep a secure connection") from None
        except OSError:
            raise SipClientError("protocol", "The library's system closed the connection") from None
        if not answer.startswith(expect):
            raise SipClientError("protocol", "The library's system said something unexpected. "
                                             "Check the address and port, and whether it wants a user name")
        return re.sub(r"(AY\d)?AZ[0-9A-Fa-f]{4}$", "", answer)

    async def _line(self) -> str:
        # An answer ends with a carriage return, and many add a line feed: an
        # empty line is the end of the one before.
        while True:
            data = (await self._reader.readuntil(b"\r")).strip(b"\r\n\0 ")
            if data:
                break
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("latin-1")
