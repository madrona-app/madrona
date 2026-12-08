"""A library's catalog on Z39.50, for tests: a small server with a few MARC
records, that searches them as a library system would, and can be made to
misbehave as some do."""
from __future__ import annotations

import asyncio
import threading
from contextlib import contextmanager

from pymarc import Field, Indicators, Record, Subfield

from app.z3950 import ber, protocol
from app.z3950.ber import CONTEXT as C, UNIVERSAL as U

OPAC = "1.2.840.10003.5.102"


def marc(title, author=None, *, number="1", leader="     cam a22      a 4500", f008=None, f007=None, isbn=(),
         subtitle=None, year="1999", subjects=(), summary=None, fields=()):
    """A MARC record. ``fields`` are (tag, {subfield: value}) more."""
    record = Record(force_utf8=True)
    record.leader = leader
    record.add_field(Field(tag="001", data=str(number)))
    record.add_field(Field(tag="008", data=f008 or f"990101s{year}    xx            000 0 eng d"))
    if f007:
        record.add_field(Field(tag="007", data=f007))
    for i in isbn:
        record.add_field(Field(tag="020", indicators=Indicators(" ", " "), subfields=[Subfield("a", i)]))
    if author:
        record.add_field(Field(tag="100", indicators=Indicators("1", " "), subfields=[Subfield("a", author)]))
    sub = [Subfield("a", title)] + ([Subfield("b", subtitle)] if subtitle else [])
    record.add_field(Field(tag="245", indicators=Indicators("1", "0"), subfields=sub))
    if summary:
        record.add_field(Field(tag="520", indicators=Indicators(" ", " "), subfields=[Subfield("a", summary)]))
    for s in subjects:
        record.add_field(Field(tag="650", indicators=Indicators(" ", "0"), subfields=[Subfield("a", s)]))
    for tag, values in fields:
        record.add_field(Field(tag=tag, indicators=Indicators(" ", " "),
                               subfields=[Subfield(k, v) for k, v in values.items()]))
    return record


def koha(branch, call="813 W", barcode="1", **more):
    return ("952", {"a": branch, "b": branch, "o": call, "p": barcode, **more})


class Library:
    """``records`` are what it holds. How it misbehaves:

    delay         seconds before it answers anything
    refuse        it turns the connection away
    password      it wants this one
    batch         the most records it sends at once
    no_use        use attributes it can't search
    no_syntax     record syntaxes it can't send
    indefinite    it sends indefinite lengths
    hang_up       it closes the connection instead of answering a search
    garbage       it answers with something else
    opac          record number -> its OPAC holdings
    """

    def __init__(self, records, *, delay=0.0, refuse=False, password=None, batch=100, no_use=(), no_syntax=(),
                 indefinite=False, hang_up=False, garbage=False, opac=None, database="Default"):
        self.records, self.delay, self.refuse, self.password = list(records), delay, refuse, password
        self.batch, self.no_use, self.no_syntax = batch, set(no_use), set(no_syntax)
        self.indefinite, self.hang_up, self.garbage = indefinite, hang_up, garbage
        self.opac, self.database = opac or {}, database
        self.searches: list = []
        self.connected = self.most_connected = self.sessions = 0

    # Searching

    _IN = {4: ("245",), 1003: ("100", "110", "700"), 21: ("650", "651"), 7: ("020",), 12: ("001",),
           1016: ("245", "100", "700", "650", "520", "020")}

    def _matches(self, record, use, text) -> bool:
        said = []
        for f in record.get_fields(*self._IN[use]):
            said.append(f.data if f.is_control_field() else " ".join(s.value for s in f.subfields))
        words = " ".join(said).lower().replace(",", " ").replace("-", " ").split()
        return all(w in words for w in text.lower().split())

    def _find(self, node) -> list:
        if node.tag == 0:
            apt = node.children[0]
            use = next(e.ctx(121).int() for e in apt.ctx(44).children if e.ctx(120).int() == 1)
            if use in self.no_use:
                raise protocol.Diagnostic(114, str(use))
            return [r for r in self.records if self._matches(r, use, apt.ctx(45).text())]
        left, right = self._find(node.children[0]), self._find(node.children[1])
        if node.children[2].children[0].tag == 0:
            return [r for r in left if r in right]
        return left + [r for r in right if r not in left]

    # Answering

    def _external(self, record, syntax):
        if syntax == protocol.MARCXML:
            from pymarc.marcxml import record_to_xml
            data = record_to_xml(record, namespace=True)
        else:
            data = record.as_marc()
        oid = syntax if syntax != OPAC else protocol.USMARC
        return ber.uni_oid(oid) + ber.tlv(C, 1, data)

    def _opac_record(self, record):
        holdings = []
        for h in self.opac.get(record["001"].data, []):
            copies = [ber.constructed(U, ber.SEQUENCE, ber.ctx_bool(1, c["available"]),
                                      ber.ctx_text(2, c["due"]) if c.get("due") else b"",
                                      ber.ctx_text(5, c.get("barcode", "")), ber.ctx_bool(7, c.get("on_hold", False)))
                      for c in h.get("copies", [])]
            holdings.append(ber.constructed(C, 2, ber.ctx_text(9, h["location"]), ber.ctx_text(11, h.get("call", "")),
                                            ber.constructed(C, 19, *copies) if copies else b""))
        opac = ber.constructed(U, ber.SEQUENCE, ber.tlv(C, 1, self._external(record, OPAC), True),
                               ber.constructed(C, 2, *holdings))
        return ber.uni_oid(OPAC) + ber.constructed(C, 0, opac)

    def _answer(self, node, state) -> bytes | None:
        if node.tag == 20:
            ok = not self.refuse
            if self.password is not None:
                given = node.ctx(7)
                ok = given is not None and given.children[0].ctx(2) is not None and (
                    given.children[0].ctx(2).text() == self.password)
            return ber.constructed(C, 21, ber.tlv(C, 3, ber.encode_bits([0, 1, 2], 3)),
                                   ber.tlv(C, 4, ber.encode_bits([0, 1, 14], 16)), ber.ctx_int(5, 1 << 20),
                                   ber.ctx_int(6, 1 << 20), ber.ctx_bool(12, ok), ber.ctx_text(111, "Test library"))
        if node.tag == 22:
            if self.hang_up:
                return None
            database = node.ctx(18).children[0].text()
            query = node.ctx(21).children[0].children[1]
            self.searches.append(query)
            try:
                if database != self.database:
                    raise protocol.Diagnostic(235, database)
                state["found"] = self._find(query)
            except protocol.Diagnostic as d:
                return ber.constructed(C, 23, ber.ctx_int(23, 0), ber.ctx_int(24, 0), ber.ctx_int(25, 0),
                                       ber.ctx_bool(22, False), ber.ctx_int(26, 3),
                                       ber.constructed(C, 130, *protocol._diag_parts(d)))
            return ber.constructed(C, 23, ber.ctx_int(23, len(state["found"])), ber.ctx_int(24, 0), ber.ctx_int(25, 1),
                                   ber.ctx_bool(22, True), ber.ctx_int(27, 0))
        if node.tag == 24:
            syntax = node.ctx(104).oid()
            if syntax in self.no_syntax:
                d = protocol.Diagnostic(239, syntax)
                return ber.constructed(C, 25, ber.ctx_int(24, 0), ber.ctx_int(25, 0), ber.ctx_int(27, 5),
                                       ber.constructed(C, 130, *protocol._diag_parts(d)))
            start, count = node.ctx(30).int(), min(node.ctx(29).int(), self.batch)
            sent = []
            for r in state["found"][start - 1:start - 1 + count]:
                body = self._opac_record(r) if syntax == OPAC else self._external(r, syntax)
                sent.append(ber.constructed(
                    U, ber.SEQUENCE, ber.ctx_text(0, self.database),
                    ber.constructed(C, 1, ber.constructed(C, 1, ber.tlv(U, ber.EXTERNAL, body, True)))))
            return ber.constructed(C, 25, ber.ctx_int(24, len(sent)), ber.ctx_int(25, start + len(sent)),
                                   ber.ctx_int(27, 0), ber.constructed(C, 28, *sent))
        return None

    async def _serve(self, reader, writer):
        self.connected += 1
        self.sessions += 1
        self.most_connected = max(self.most_connected, self.connected)
        state: dict = {"found": []}
        buffer = b""
        try:
            while chunk := await reader.read(65536):
                buffer += chunk
                size = ber.element_size(buffer)
                if size is None or len(buffer) < size:
                    continue
                node, buffer = ber.decode_all(buffer[:size]), buffer[size:]
                if node.tag == 48:
                    break
                await asyncio.sleep(self.delay)
                if self.garbage:
                    writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                    break
                answer = self._answer(node, state)
                if answer is None:
                    break
                writer.write(indefinitely(answer) if self.indefinite else answer)
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self.connected -= 1
            writer.close()


def indefinitely(data: bytes) -> bytes:
    """The same element with indefinite lengths wherever BER allows them."""
    node, _ = ber.decode(data)

    def write(n) -> bytes:
        if not n.constructed:
            return ber.tlv(n.cls, n.tag, n.value)
        header = ber._tag_header(n.cls, n.tag, True)
        return header + b"\x80" + b"".join(write(c) for c in n.children) + b"\x00\x00"

    return write(node)


@contextmanager
def serving(*libraries: Library):
    """Each library on a port of its own, in a thread: ``library.port``."""
    loop = asyncio.new_event_loop()
    servers = []

    async def start():
        for library in libraries:
            server = await asyncio.start_server(library._serve, "127.0.0.1", 0)
            library.port = server.sockets[0].getsockname()[1]
            servers.append(server)

    loop.run_until_complete(start())
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        yield
    finally:
        async def stop():
            for server in servers:
                server.close()
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        asyncio.run_coroutine_threadsafe(stop(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
        loop.close()
