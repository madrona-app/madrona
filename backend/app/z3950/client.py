"""A Z39.50 client: search another library's catalog and read its records.

The other side of app/z3950/server.py, for the library systems that
interlibrary loan connects to (connectors/core/library_system.py). One connection per search:
Init, Search, as many Presents as it takes, Close. It is asyncio, so many
libraries can be asked at once and one that doesn't answer holds up nothing
but itself.

A query is a tree of ``Term``, ``And`` and ``Or`` (``words`` builds the usual
one), sent as a type-1 (RPN) query with Bib-1 attributes. Records come back
as the library sends them, MARC 21, MARCXML or OPAC (a record with its
holdings and who has them out), each a ``Found.records`` entry: reading them
is the caller's business.

What goes wrong is a ``Z3950Error`` whose message can be shown to staff.

Where it may connect: public addresses only, so that a connection someone
sets up can't be used to reach the server's own network. A self-hosted
Madrona whose library system is on the same network sets
``LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES=true``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
import ssl
from dataclasses import dataclass, field

from app.services.url_guard import _ip_is_public
from app.z3950 import ber
from app.z3950.ber import CONTEXT, UNIVERSAL, BerError, Node
from app.z3950.protocol import (
    BIB1,
    CLOSE,
    FINISHED,
    INIT_REQUEST,
    INIT_RESPONSE,
    MARCXML,
    PRESENT_REQUEST,
    PRESENT_RESPONSE,
    SEARCH_REQUEST,
    SEARCH_RESPONSE,
    USMARC,
)

OPAC = "1.2.840.10003.5.102"
SYNTAX_OIDS = {"usmarc": USMARC, "marcxml": MARCXML, "opac": OPAC}

# Bib-1 use attributes: what a term is looked for in.
TITLE, AUTHOR, SUBJECT, ISBN, ISSN, LCCN, ANY = 4, 1003, 21, 7, 8, 9, 1016
LOCAL_NUMBER = 12
PUBLISHER, YEAR = 1018, 31
# Bib-1 structure attributes: how a term's words are taken.
PHRASE, WORD_LIST = 1, 6

MAX_ANSWER_BYTES = 16 * 1024 * 1024
# Records asked for in one Present: many servers send no more than this.
PRESENT_BATCH = 25
MESSAGE_SIZE = 4 * 1024 * 1024


class Z3950Error(Exception):
    """What went wrong, in words for staff. ``kind`` is one of:

    address      the address isn't one, doesn't exist or isn't allowed
    unreachable  nothing answered there
    timeout      it took too long
    refused      it answered, but wouldn't let us in
    protocol     it answered with something that isn't Z39.50, or hung up
    diagnostic   it understood, and said why not (``condition``, Bib-1's number)
    """

    def __init__(self, kind: str, message: str, condition: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.condition = condition


@dataclass(frozen=True)
class Target:
    """A library system's catalog."""
    host: str
    port: int = 210
    database: str = "Default"
    syntax: str = "usmarc"
    user: str | None = None
    password: str | None = None
    group: str | None = None
    tls: bool = False


@dataclass(frozen=True)
class Term:
    """Words to look for, in what (``use``, a Bib-1 use attribute)."""
    use: int
    text: str
    structure: int | None = None


@dataclass(frozen=True)
class And:
    parts: tuple


@dataclass(frozen=True)
class Or:
    parts: tuple


@dataclass
class RawRecord:
    """A record as sent: MARC bytes, what syntax they are in, and, in an OPAC
    record, its holdings (``opac_holdings``, each a dict)."""
    syntax: str
    data: bytes
    holdings: list[dict] = field(default_factory=list)


@dataclass
class Found:
    count: int
    records: list[RawRecord]


def words(use: int, text: str, style: str = "each_word") -> Term | And | None:
    """Every word of ``text`` looked for in ``use``, as the library system
    takes them best: a term per word (which all of them understand), one
    list of words, or the phrase."""
    parts = text.split()
    if not parts:
        return None
    if style == "phrase":
        return Term(use, " ".join(parts), PHRASE)
    if style == "word_list":
        return Term(use, " ".join(parts), WORD_LIST)
    terms = tuple(Term(use, w) for w in parts[:12])
    return terms[0] if len(terms) == 1 else And(terms)


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

def _rpn(query) -> bytes:
    if isinstance(query, Term):
        attributes = [(1, query.use)]
        if query.structure is not None:
            attributes.append((4, query.structure))
        elements = [ber.constructed(UNIVERSAL, ber.SEQUENCE, ber.ctx_int(120, t), ber.ctx_int(121, v))
                    for t, v in attributes]
        return ber.constructed(CONTEXT, 0, ber.constructed(
            CONTEXT, 102, ber.constructed(CONTEXT, 44, *elements), ber.ctx_text(45, query.text)))
    if not isinstance(query, (And, Or)) or not query.parts:
        raise ValueError("Not a query")
    operator = 0 if isinstance(query, And) else 1
    out = _rpn(query.parts[0])
    for part in query.parts[1:]:
        # The operator is a NULL, which ber.constructed would drop as empty
        # were it not for its tag and length.
        out = ber.constructed(CONTEXT, 1, out, _rpn(part), ber.constructed(CONTEXT, 46, ber.tlv(CONTEXT, operator, b"")))
    return out


def init_request(target: Target) -> bytes:
    sign_in = b""
    if target.user:
        parts = [ber.ctx_text(0, target.group) if target.group else b"", ber.ctx_text(1, target.user),
                 ber.ctx_text(2, target.password) if target.password else b""]
        sign_in = ber.constructed(CONTEXT, 7, ber.constructed(UNIVERSAL, ber.SEQUENCE, *parts))
    return ber.constructed(
        CONTEXT, INIT_REQUEST,
        ber.tlv(CONTEXT, 3, ber.encode_bits([0, 1, 2], 3)),
        # Search, present, named result sets.
        ber.tlv(CONTEXT, 4, ber.encode_bits([0, 1, 14], 16)),
        ber.ctx_int(5, MESSAGE_SIZE),
        ber.ctx_int(6, MESSAGE_SIZE),
        sign_in,
        ber.ctx_text(110, "madrona"),
        ber.ctx_text(111, "Madrona Z39.50 client"),
        ber.ctx_text(112, "1"),
    )


def search_request(target: Target, query) -> bytes:
    return ber.constructed(
        CONTEXT, SEARCH_REQUEST,
        # No records with the answer: they are asked for with Present, which
        # every server does the same way.
        ber.ctx_int(13, 0), ber.ctx_int(14, 1), ber.ctx_int(15, 0),
        ber.ctx_bool(16, True), ber.ctx_text(17, "default"),
        ber.constructed(CONTEXT, 18, ber.ctx_text(105, target.database)),
        ber.ctx_oid(104, SYNTAX_OIDS[target.syntax]),
        ber.constructed(CONTEXT, 21, ber.constructed(CONTEXT, 1, ber.uni_oid(BIB1), _rpn(query))),
    )


def present_request(start: int, count: int, syntax: str) -> bytes:
    return ber.constructed(
        CONTEXT, PRESENT_REQUEST,
        ber.ctx_text(31, "default"), ber.ctx_int(30, start), ber.ctx_int(29, count),
        # Full records: brief ones leave out who holds what.
        ber.constructed(CONTEXT, 19, ber.ctx_text(0, "F")),
        ber.ctx_oid(104, SYNTAX_OIDS[syntax]),
    )


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------

# Bib-1 diagnostics worth words of their own.
_DIAGNOSTICS = {
    1: "the library's system has a fault",
    2: "the library's system is busy; try again later",
    3: "the library's system can't do that search",
    11: "the search found too many to show",
    12: "the search found too many to show",
    31: "the library's system is busy; try again later",
    109: "that catalog isn't available now",
    114: "the library's system can't search by that",
    235: "there is no catalog of that name there",
    236: "that catalog needs a user name and password",
    238: "the library's system can't send records in that format",
    239: "the library's system can't send records in that format",
    1011: "the user name or password isn't right",
    1014: "that catalog needs a user name and password",
}
WRONG_SYNTAX = (238, 239)
UNSUPPORTED_USE = 114


def _octets(node: Node) -> bytes:
    """A string's bytes, sent whole or in parts."""
    return b"".join(_octets(c) for c in node.children) if node.constructed else node.value


def _text(node: Node | None) -> str | None:
    if node is None:
        return None
    return _octets(node).decode("utf-8", errors="replace").strip() or None


def _diagnostic(node: Node) -> Z3950Error:
    """A DefaultDiagFormat (or a list of them: the first)."""
    parts = node.children
    while parts and parts[0].cls == UNIVERSAL and parts[0].tag == ber.SEQUENCE:
        parts = parts[0].children
    condition = next((p.int() for p in parts if p.cls == UNIVERSAL and p.tag == ber.INTEGER), None)
    about = next((_text(p) for p in parts if p.cls == UNIVERSAL and p.tag in (ber.VISIBLE_STRING, ber.GENERAL_STRING)),
                 None)
    said = _DIAGNOSTICS.get(condition, f"the library's system answered with an error (Bib-1 {condition})")
    if about:
        said += f": {about[:200]}"
    return Z3950Error("diagnostic", said[0].upper() + said[1:], condition)


def _external(node: Node) -> tuple[str, Node] | None:
    """An EXTERNAL's syntax and its encoding; None if it isn't one."""
    oid = node.find(UNIVERSAL, ber.OID)
    encoding = next((c for c in node.children if c.cls == CONTEXT and c.tag in (0, 1)), None)
    return (oid.oid(), encoding) if oid is not None and encoding is not None else None


_CIRC_FIELDS = {2: "due", 4: "note", 5: "barcode", 8: "enumeration", 10: "temporary_location"}
_HOLDING_FIELDS = {8: "library", 9: "location", 10: "shelving_location", 11: "call_number", 13: "copy_number",
                   14: "note", 17: "enumeration"}


def _opac_holdings(opac: Node) -> list[dict]:
    """An OPAC record's holdings: where each is, its call number, and its
    copies (``circulation``), each with whether it is ``available``."""
    out = []
    listed = opac.ctx(2)
    for child in listed.children if listed is not None else []:
        if child.cls != CONTEXT or child.tag != 2:
            continue  # A MARC holdings record: says nothing of who has what.
        holding = {name: _text(child.ctx(tag)) for tag, name in _HOLDING_FIELDS.items()}
        holding["circulation"] = []
        circulation = child.ctx(19)
        for copy in circulation.children if circulation is not None else []:
            entry = {name: _text(copy.ctx(tag)) for tag, name in _CIRC_FIELDS.items()}
            available, on_hold = copy.ctx(1), copy.ctx(7)
            entry["available"] = available.bool() if available is not None else None
            entry["on_hold"] = on_hold.bool() if on_hold is not None else False
            holding["circulation"].append(entry)
        out.append(holding)
    return out


def _record(node: Node) -> RawRecord | None:
    """A NamePlusRecord's record; None for one the server couldn't send."""
    holder = node.ctx(1)
    inner = holder.children[0] if holder is not None and holder.children else None
    if inner is None or inner.cls != CONTEXT or inner.tag != 1:
        return None
    external = inner.find(UNIVERSAL, ber.EXTERNAL)
    parsed = _external(external if external is not None else inner)
    if parsed is None:
        return None
    syntax, encoding = parsed
    if syntax != OPAC:
        return RawRecord(syntax, _octets(encoding))
    opac = encoding.children[0] if encoding.tag == 0 and encoding.children else None
    if opac is None:
        # Sent as bytes: the OPAC record's own BER.
        try:
            opac = ber.decode_all(_octets(encoding), indefinite=True)
        except BerError:
            return None
    bib = opac.ctx(1)
    if bib is None:
        return None
    external = bib.find(UNIVERSAL, ber.EXTERNAL)
    parsed = _external(external if external is not None else bib)
    return RawRecord(parsed[0], _octets(parsed[1]), _opac_holdings(opac)) if parsed else None


# ---------------------------------------------------------------------------
# The connection
# ---------------------------------------------------------------------------

def private_addresses_allowed() -> bool:
    return os.environ.get("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES", "").strip().lower() in ("1", "true", "yes")


async def resolve(host: str, port: int) -> str:
    """The address to connect to: checked, and used, so that a name can't be
    checked as one address and reached as another."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Z3950Error("address", f"There is no server called {host}") from None
    addresses = [info[4][0] for info in infos]
    if not private_addresses_allowed():
        addresses = [a for a in addresses if _ip_is_public(ipaddress.ip_address(a.split("%")[0]))]
    if not addresses:
        raise Z3950Error("address", f"{host} isn't a public address, so it can't be connected to")
    return addresses[0]


class Connection:
    """One session with a library system. Open it, use it, close it:

        async with await Connection.open(target) as connection:
            count = await connection.search(query)
            records = await connection.present(1, 25)

    It sets no time limit of its own (``find`` does)."""

    def __init__(self, target: Target, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.target = target
        self.syntax = target.syntax
        self.count = 0
        self.server = ""
        self._reader, self._writer = reader, writer
        self._buffer = b""

    @classmethod
    async def open(cls, target: Target) -> "Connection":
        address = await resolve(target.host, target.port)
        context = ssl.create_default_context() if target.tls else None
        try:
            reader, writer = await asyncio.open_connection(
                address, target.port, ssl=context, server_hostname=target.host if target.tls else None)
        except ssl.SSLError:
            raise Z3950Error("unreachable", f"{target.host} didn't make a secure connection. "
                                            "Check whether its system uses one") from None
        except OSError:
            raise Z3950Error("unreachable", f"Nothing answered at {target.host}, port {target.port}") from None
        connection = cls(target, reader, writer)
        try:
            await connection._init()
        except BaseException:
            await connection.close(polite=False)
            raise
        return connection

    async def __aenter__(self) -> "Connection":
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.close(polite=_exc[0] is None)

    async def close(self, *, polite: bool = True) -> None:
        try:
            if polite:
                self._writer.write(ber.constructed(CONTEXT, CLOSE, ber.ctx_int(211, FINISHED)))
            self._writer.close()
        except Exception:  # noqa: BLE001 - already as good as closed
            pass

    async def _ask(self, request: bytes, expected: int) -> Node:
        try:
            self._writer.write(request)
            await self._writer.drain()
            while True:
                # Every answer is a context-class, constructed element: a web
                # server's, say, isn't, and isn't waited on as if it were.
                if self._buffer and self._buffer[0] & 0xE0 != CONTEXT | 0x20:
                    raise BerError("Not a Z39.50 answer")
                size = ber.answer_size(self._buffer)
                if size is not None and size > MAX_ANSWER_BYTES:
                    raise Z3950Error("protocol", "The library's system sent too much at once")
                if size is not None and len(self._buffer) >= size:
                    break
                chunk = await self._reader.read(65536)
                if not chunk:
                    raise Z3950Error("protocol", "The library's system closed the connection")
                self._buffer += chunk
                if len(self._buffer) > MAX_ANSWER_BYTES:
                    raise Z3950Error("protocol", "The library's system sent too much at once")
            data, self._buffer = self._buffer[:size], self._buffer[size:]
            answer = ber.decode_all(data, indefinite=True)
        except BerError:
            raise Z3950Error("protocol", "What answered isn't a Z39.50 server. Check the address and port") from None
        except OSError:
            raise Z3950Error("protocol", "The library's system closed the connection") from None
        if answer.cls == CONTEXT and answer.tag == CLOSE:
            why = _text(answer.ctx(3))
            raise Z3950Error("protocol", "The library's system ended the session" + (f": {why[:200]}" if why else ""))
        if answer.cls != CONTEXT or answer.tag != expected:
            raise Z3950Error("protocol", "The library's system answered something else than was asked")
        return answer

    async def _init(self) -> None:
        answer = await self._ask(init_request(self.target), INIT_RESPONSE)
        accepted = answer.ctx(12)
        if accepted is not None and not accepted.bool():
            raise Z3950Error("refused", "The library's system didn't accept the connection. "
                                        "It may need a user name and password, or to be told to expect Madrona")
        self.server = " ".join(filter(None, (_text(answer.ctx(111)), _text(answer.ctx(112)))))[:200]

    @staticmethod
    def _raise_diagnostic(answer: Node) -> None:
        for tag in (130, 205):
            found = answer.ctx(tag)
            if found is not None:
                raise _diagnostic(found)

    async def search(self, query) -> int:
        """Search; how many records were found."""
        answer = await self._ask(search_request(self.target, query), SEARCH_RESPONSE)
        status = answer.ctx(22)
        if status is not None and not status.bool():
            self._raise_diagnostic(answer)
            raise Z3950Error("diagnostic", "The library's system couldn't do the search")
        count = answer.ctx(23)
        self.count = max(count.int(), 0) if count is not None else 0
        return self.count

    async def present(self, start: int, count: int) -> list[RawRecord]:
        """``count`` of the records found, from the ``start``-th (from 1)."""
        out: list[RawRecord] = []
        position, last = start, min(start + count - 1, self.count)
        while position <= last:
            asked = min(PRESENT_BATCH, last - position + 1)
            try:
                answer = await self._ask(present_request(position, asked, self.syntax), PRESENT_RESPONSE)
                holder = answer.ctx(28)
                if holder is None:
                    self._raise_diagnostic(answer)
            except Z3950Error as error:
                if error.condition in WRONG_SYNTAX and self.syntax != "usmarc":
                    # MARC 21, which every system sends, rather than nothing.
                    self.syntax = "usmarc"
                    continue
                if out:
                    break
                raise
            if holder is None or not holder.children:
                break
            read = [r for r in (_record(c) for c in holder.children) if r is not None]
            if not read and not out and self.syntax != "usmarc":
                # Some say it of each record rather than of all of them.
                self.syntax = "usmarc"
                continue
            out.extend(read)
            position += len(holder.children)
        return out


async def find(target: Target, query, *, start: int = 1, count: int = 25, seconds: float = 10) -> Found:
    """Connect, search and read ``count`` records from the ``start``-th, all
    within ``seconds``."""
    try:
        async with asyncio.timeout(seconds):
            async with await Connection.open(target) as connection:
                total = await connection.search(query)
                records = await connection.present(start, count) if total >= start and count > 0 else []
                return Found(total, records)
    except TimeoutError:
        raise Z3950Error("timeout", f"The library's system took more than {seconds:g} seconds") from None
