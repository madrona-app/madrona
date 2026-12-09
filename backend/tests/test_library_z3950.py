"""The Z39.50 server (app/z3950/): BER, Init, Search with Bib-1 attributes,
Present in MARC 21, MARCXML, SUTRS and OPAC, diagnostics, Close, and a
session over a real socket.

Invariants under test:
  * BER as Z39.50 needs it: integers, object identifiers, bit strings,
    tags above 30, long lengths; malformed and indefinite lengths refused;
  * Init is answered, echoing the reference id, with the versions and
    options both sides have; nothing else is answered before it;
  * a type-1 query with Bib-1 attributes finds what SRU would: title,
    author, subject, ISBN in either form, date ranges, anywhere; and, or,
    and-not; a small set comes with the search;
  * only the public catalog: each library is the database named by its
    portal slug, behind its gate; hidden records, private notes and
    barcodes never leave;
  * present gives records in MARC 21 (the default, UTF-8), MARCXML or
    SUTRS, at most 100 at a time, with the next position;
  * an OPAC record has the copies the public catalog shows, where they are,
    and whether each is in and may leave; interlibrary loan reads it so;
  * what can't be done is a Bib-1 diagnostic: unknown database, two
    databases, query type, use attribute, relation, attribute set,
    proximity, result set, present range, record syntax;
  * records in the EXTERNAL form the standard gives their syntax: MARC 21
    and MARCXML octet-aligned, SUTRS and OPAC (ASN.1 types) as
    single-ASN1-type;
  * over a socket: a session, Close, a quiet connection closed, garbage and
    an oversized request closed;
  * a standard client, YAZ's zoomsh, connects, searches and reads records
    in each syntax (skipped where YAZ isn't installed, unless REQUIRE_YAZ
    is set, as in CI);
  * what staff give other library systems (Library > Settings >
    Connections): the catalog's page, OAI-PMH, SRU and Z39.50 addresses,
    which answer, and whether the catalog is public; library staff only.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace as NS

import pytest
from pymarc import Record

from app.z3950 import ber, protocol
from app.z3950.handlers import Connection
from app.z3950.server import Z3950Server
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions
from tests.test_discover_library import _seed

C, U = ber.CONTEXT, ber.UNIVERSAL


# ---------------------------------------------------------------------------
# A client, built separately from the server's parsing
# ---------------------------------------------------------------------------

def init_request(ref=b"r1"):
    return ber.constructed(
        C, 20, ber.tlv(C, 2, ref), ber.tlv(C, 3, ber.encode_bits([0, 1, 2], 3)),
        ber.tlv(C, 4, ber.encode_bits([0, 1, 7, 14], 16)), ber.ctx_int(5, 1 << 20), ber.ctx_int(6, 1 << 20),
        ber.ctx_text(111, "test client"),
    )


def term(text, *attrs):
    elements = [ber.constructed(U, ber.SEQUENCE, ber.ctx_int(120, t), ber.ctx_int(121, v)) for t, v in attrs]
    return ber.constructed(C, 0, ber.constructed(C, 102, ber.constructed(C, 44, *elements),
                                                 ber.tlv(C, 45, text.encode())))


def combine(left, right, operator):
    """and 0, or 1, and-not 2, prox 3."""
    return ber.constructed(C, 1, left, right, ber.constructed(C, 46, ber.tlv(C, operator, b"")))


def search_request(rpn, dbs=("x",), *, small=0, syntax=None, name="default", query_type=1,
                   attribute_set=protocol.BIB1, replace=True):
    if query_type in (1, 101):
        query = ber.constructed(C, query_type, ber.uni_oid(attribute_set), rpn)
    else:
        query = ber.tlv(C, query_type, b"ti=birds")
    return ber.constructed(
        C, 22, ber.tlv(C, 2, b"s1"), ber.ctx_int(13, small), ber.ctx_int(14, 1), ber.ctx_int(15, 0),
        ber.ctx_bool(16, replace), ber.ctx_text(17, name),
        ber.constructed(C, 18, *[ber.tlv(C, 105, d.encode()) for d in dbs]),
        ber.ctx_oid(104, syntax) if syntax else b"",
        ber.constructed(C, 21, query),
    )


def present_request(start=1, count=10, *, syntax=None, name="default"):
    return ber.constructed(C, 24, ber.tlv(C, 2, b"p1"), ber.ctx_text(31, name), ber.ctx_int(30, start),
                           ber.ctx_int(29, count), ber.ctx_oid(104, syntax) if syntax else b"")


def close_request():
    return ber.constructed(C, 48, ber.ctx_int(211, 0))


def records(node) -> list[tuple[str, bytes]]:
    holder = node.ctx(28)
    out = []
    for npr in holder.children if holder is not None else []:
        external = npr.ctx(1).children[0].children[0]
        syntax, encoding = external.children[0].oid(), external.children[1]
        if syntax == protocol.SUTRS:
            # single-ASN1-type: [0] holding the record, a GeneralString.
            assert (encoding.cls, encoding.tag, encoding.constructed) == (C, 0, True)
            [text] = encoding.children
            assert (text.cls, text.tag) == (U, ber.GENERAL_STRING)
            out.append((syntax, text.value))
        else:
            # octet-aligned: [1] holding the record's own bytes.
            assert (encoding.cls, encoding.tag, encoding.constructed) == (C, 1, False)
            out.append((syntax, encoding.value))
    return out


def diagnostic(node) -> int | None:
    diag = node.ctx(130)
    return diag.children[1].int() if diag is not None else None


def marc_titles(found) -> list[str]:
    return [Record(data=data)["245"]["a"].rstrip(" /:") for _, data in found]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def lib(db_session):
    """The public catalog of tests/test_discover_library._seed ("A public
    book", Ann Writer, Examples, 2001; "A hidden book") with a private and a
    public copy note, and The C programming language (ISBN 0131103628, 1988)
    and Journal of birds (1950-1999)."""
    from app.models import BibCopyNote, BibRecord

    seeded = _seed(db_session)
    oid = seeded.org.organization_id
    for text, private in (("Bought from a private seller.", True), ("Bookplate of a known collector.", False)):
        db_session.add(BibCopyNote(organization_id=oid, bib_record_id=seeded.rec.bib_record_id,
                                   note_type="provenance", text=text, is_private=private))
    db_session.add_all([
        BibRecord(organization_id=oid, title="The C programming language", isbn="0131103628",
                  statement_of_responsibility="Kernighan and Ritchie", date_earliest=1988),
        BibRecord(organization_id=oid, title="Journal of birds", date_earliest=1950, date_latest=1999),
    ])
    db_session.commit()

    @contextmanager
    def sessions():
        yield db_session

    return NS(db=db_session, slug=seeded.slug, seeded=seeded, sessions=sessions)


def session(lib) -> Connection:
    conn = Connection(lib.sessions)
    answer, done = conn.handle(protocol.parse(init_request()))
    assert not done and ber.decode_all(answer).ctx(12).bool()
    return conn


def ask(conn: Connection, data: bytes):
    answer, done = conn.handle(protocol.parse(data))
    return ber.decode_all(answer), done


# ---------------------------------------------------------------------------
# BER
# ---------------------------------------------------------------------------

class TestBer:
    @pytest.mark.parametrize("n, encoded", [
        (0, "00"), (1, "01"), (127, "7f"), (128, "0080"), (255, "00ff"), (256, "0100"), (-1, "ff"), (-128, "80"),
        (-129, "ff7f"), (2 ** 31, "0080000000"),
    ])
    def test_integers(self, n, encoded):
        assert ber.encode_int(n).hex() == encoded
        assert ber.decode_all(ber.uni_int(n)).int() == n

    def test_object_identifiers_tags_lengths_bits(self):
        usmarc = bytes([0x2A, 0x86, 0x48, 0xCE, 0x13, 0x05, 0x0A])
        assert ber.encode_oid(protocol.USMARC) == usmarc and ber.decode_oid(usmarc) == protocol.USMARC
        assert ber.decode_all(ber.uni_oid(protocol.MARCXML)).oid() == protocol.MARCXML
        # Tag 110, context, primitive: 9F 6E; tag 211: 9F 81 53; both read back.
        assert ber.ctx_text(110, "x")[:2] == bytes([0x9F, 0x6E])
        assert ber.ctx_int(211, 0)[:3] == bytes([0x9F, 0x81, 0x53])
        assert ber.decode_all(ber.ctx_int(211, 7)).tag == 211
        long = ber.tlv(U, ber.OCTET_STRING, b"a" * 300)
        assert long[1:4] == bytes([0x82, 0x01, 0x2C]) and ber.decode_all(long).value == b"a" * 300
        assert ber.decode_bits(ber.encode_bits([0, 1, 14], 16)) == {0, 1, 14}

    def test_how_much_has_arrived(self):
        long = ber.tlv(U, ber.OCTET_STRING, b"a" * 300)
        # Not yet enough to say, at every point inside the header, then the size.
        for cut in range(4):
            assert ber.element_size(long[:cut]) is None
        assert ber.element_size(long[:4]) == ber.element_size(long) == len(long)
        assert ber.element_size(ber.ctx_int(211, 0)[:2]) is None
        for impossible in (b"\x30\x80", b"\x30\x85\x01\x01\x01\x01\x01"):
            with pytest.raises(ber.BerError):
                ber.element_size(impossible)

    @pytest.mark.parametrize("data", [b"\x30\x80\x00\x00", b"\x30\x05\x02\x01", b"\x30\x03\x02\x05\x01", b"",
                                      b"\x02\x01\x00\x00"])
    def test_malformed_is_refused(self, data):
        with pytest.raises(ber.BerError):
            ber.decode_all(data)

    @pytest.mark.parametrize("data", [ber.uni_int(1), ber.tlv(C, 20, b""), ber.constructed(C, 26, b"")])
    def test_what_isnt_a_request_is_refused(self, data):
        with pytest.raises(ber.BerError):
            protocol.parse(data)


# ---------------------------------------------------------------------------
# Init, Search, Present, Close
# ---------------------------------------------------------------------------

class TestSession:
    def test_init_and_nothing_before_it(self, lib):
        conn = Connection(lib.sessions)
        answer, done = ask(conn, search_request(term("birds"), [lib.slug]))
        assert done and answer.tag == protocol.CLOSE and answer.ctx(211).int() == protocol.PROTOCOL_ERROR
        answer, done = ask(conn, init_request(b"abc"))
        assert not done and answer.tag == protocol.INIT_RESPONSE
        assert answer.ctx(2).value == b"abc" and answer.ctx(12).bool()
        assert ber.decode_bits(answer.ctx(3).value) == {0, 1, 2}
        # Scan was asked for and isn't offered.
        assert ber.decode_bits(answer.ctx(4).value) == {0, 1, 14}
        answer, done = ask(conn, close_request())
        assert done and answer.tag == protocol.CLOSE and answer.ctx(211).int() == protocol.FINISHED

    @pytest.mark.parametrize("rpn, expected", [
        (term("public book", (1, 4)), ["A public book"]),
        (term("writer", (1, 1003)), ["A public book"]),
        (term("ritchie", (1, 1004)), ["The C programming language"]),
        (term("examples", (1, 21)), ["A public book"]),
        (term("978-0-13-110362-7", (1, 7)), ["The C programming language"]),
        (term("1975", (1, 31), (2, 3)), ["Journal of birds"]),
        (term("1988", (1, 31), (2, 4)), ["A public book", "Journal of birds", "The C programming language"]),
        (term("birds"), ["Journal of birds"]),
        (term("public book", (1, 1016), (4, 1)), ["A public book"]),
        (term("book public", (1, 4), (4, 1)), []),
        (term("book public", (1, 4), (4, 6)), ["A public book"]),
        (combine(term("birds"), term("programming"), 1), ["Journal of birds", "The C programming language"]),
        (combine(term("1900", (1, 31), (2, 5)), term("birds"), 2), ["A public book", "The C programming language"]),
        (combine(term("1900", (1, 31), (2, 5)), term("book"), 0), ["A public book"]),
    ])
    def test_searching_with_bib1(self, lib, rpn, expected):
        conn = session(lib)
        answer, _ = ask(conn, search_request(rpn, [lib.slug], small=10))
        assert diagnostic(answer) is None
        assert answer.ctx(22).bool() and answer.ctx(23).int() == len(expected)
        assert marc_titles(records(answer)) == expected

    def test_only_whats_public_and_present_in_each_syntax(self, lib):
        conn = session(lib)
        answer, _ = ask(conn, search_request(term("book"), [lib.slug]))
        # Larger than the small set: the count, no records.
        assert (answer.ctx(23).int(), records(answer), answer.ctx(24).int()) == (1, [], 0)
        answer, _ = ask(conn, present_request())
        assert answer.tag == protocol.PRESENT_RESPONSE and answer.ctx(27).int() == 0
        [(syntax, data)] = records(answer)
        marc = Record(data=data)
        assert syntax == protocol.USMARC and marc.leader[9] == "a" and marc["245"]["a"].startswith("A public book")
        text = data.decode("utf-8")
        assert "Bookplate of a known collector." in text
        for secret in ("Bought from a private seller.", "BARCODE-1", "SECRET-CALL", "STAFF-ONLY-NOTE", "A hidden book"):
            assert secret not in text
        assert answer.ctx(24).int() == 1 and answer.ctx(25).int() == 0
        [(syntax, xml)] = records(ask(conn, present_request(syntax=protocol.MARCXML))[0])
        assert syntax == protocol.MARCXML and b"<record" in xml and b"A public book" in xml
        [(syntax, sutrs)] = records(ask(conn, present_request(syntax=protocol.SUTRS))[0])
        assert syntax == protocol.SUTRS and b"=245" in sutrs

    def test_named_result_sets_and_paging(self, lib):
        conn = session(lib)
        ask(conn, search_request(term("1900", (1, 31), (2, 5)), [lib.slug], name="all"))
        ask(conn, search_request(term("birds"), [lib.slug], name="birds"))
        page, _ = ask(conn, present_request(1, 2, name="all"))
        assert marc_titles(records(page)) == ["A public book", "Journal of birds"] and page.ctx(25).int() == 3
        rest, _ = ask(conn, present_request(3, 50, name="all"))
        assert marc_titles(records(rest)) == ["The C programming language"] and rest.ctx(25).int() == 0
        assert marc_titles(records(ask(conn, present_request(name="birds"))[0])) == ["Journal of birds"]
        answer, _ = ask(conn, search_request(term("x"), [lib.slug], name="birds", replace=False))
        assert diagnostic(answer) == 21

    def test_paging_ends_with_the_records_kept(self, lib, monkeypatch):
        """A result set keeps at most MAX_KEPT records, however many are
        found: the next position stops at the last one kept, rather than
        pointing past it to a present that can only fail."""
        from app.z3950 import handlers

        monkeypatch.setattr(handlers, "MAX_KEPT", 2)
        conn = session(lib)
        found, _ = ask(conn, search_request(term("1900", (1, 31), (2, 5)), [lib.slug], name="all"))
        assert found.ctx(23).int() == 3
        page, _ = ask(conn, present_request(1, 1, name="all"))
        assert page.ctx(25).int() == 2
        last, _ = ask(conn, present_request(2, 1, name="all"))
        assert len(records(last)) == 1 and last.ctx(25).int() == 0
        assert diagnostic(ask(conn, present_request(3, 1, name="all"))[0]) == 13


class TestDiagnostics:
    @pytest.mark.parametrize("request_, number", [
        (lambda slug: search_request(term("x"), ["no-such-library"]), 235),
        (lambda slug: search_request(term("x"), [slug, slug]), 111),
        (lambda slug: search_request(term("x"), [slug], query_type=2), 107),
        (lambda slug: search_request(term("x", (1, 9999)), [slug]), 114),
        (lambda slug: search_request(term("x", (1, 4), (2, 1)), [slug]), 117),
        (lambda slug: search_request(term("x", (1, 4), (4, 999)), [slug]), 118),
        (lambda slug: search_request(term("x", (9, 1)), [slug]), 113),
        (lambda slug: search_request(term("x"), [slug], attribute_set="1.2.840.10003.3.2"), 121),
        (lambda slug: search_request(combine(term("a"), term("b"), 3), [slug]), 110),
        (lambda slug: search_request(term("x"), [slug], syntax="1.2.840.10003.5.16"), 239),
    ])
    def test_search(self, lib, request_, number):
        answer, done = ask(session(lib), request_(lib.slug))
        assert not done and answer.tag == protocol.SEARCH_RESPONSE
        assert (answer.ctx(22).bool(), answer.ctx(23).int(), diagnostic(answer)) == (False, 0, number)

    def test_present(self, lib):
        conn = session(lib)
        assert diagnostic(ask(conn, present_request(name="nothing"))[0]) == 30
        ask(conn, search_request(term("birds"), [lib.slug]))
        assert diagnostic(ask(conn, present_request(start=2))[0]) == 13
        assert diagnostic(ask(conn, present_request(start=0))[0]) == 13
        assert diagnostic(ask(conn, present_request(syntax="1.2.840.10003.5.16"))[0]) == 239

    def test_a_catalog_that_isnt_public(self, lib, db_session):
        closed = _seed(db_session, catalog_on=False)
        assert diagnostic(ask(session(lib), search_request(term("book"), [closed.slug]))[0]) == 235


@contextmanager
def listening(lib, idle_seconds=2):
    """The server on a port of its own, in a thread; the port."""
    server = Z3950Server(lambda: Connection(lib.sessions), idle_seconds=idle_seconds)
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    state = {}

    def run():
        asyncio.set_event_loop(loop)
        state["server"] = loop.run_until_complete(server.start("127.0.0.1", 0))
        state["port"] = state["server"].sockets[0].getsockname()[1]
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(5)
    try:
        yield state["port"]
    finally:
        loop.call_soon_threadsafe(state["server"].close)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)


class TestOverASocket:
    def test_a_session_close_and_what_gets_a_connection_closed(self, lib):
        def read(sock) -> ber.Node:
            data = b""
            while True:
                size = ber.element_size(data)
                if size is not None and len(data) >= size:
                    return ber.decode_all(data[:size])
                chunk = sock.recv(65536)
                if not chunk:
                    raise ConnectionError("closed")
                data += chunk

        with listening(lib) as port:
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.sendall(init_request())
                assert read(sock).tag == protocol.INIT_RESPONSE
                # A request sent in two pieces is read whole.
                request = search_request(term("public book", (1, 4)), [lib.slug], small=5)
                sock.sendall(request[:7])
                time.sleep(0.1)
                sock.sendall(request[7:])
                answer = read(sock)
                assert answer.ctx(23).int() == 1 and marc_titles(records(answer)) == ["A public book"]
                sock.sendall(close_request())
                assert read(sock).tag == protocol.CLOSE
                assert sock.recv(10) == b""
            # A connection left quiet is closed, saying why.
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                started = time.monotonic()
                closing = read(sock)
                assert closing.tag == protocol.CLOSE and closing.ctx(211).int() == protocol.LACK_OF_ACTIVITY
                assert time.monotonic() - started < 4.5
            # What isn't a request, and a request too large, are closed at once.
            for garbage in (b"GET / HTTP/1.1\r\n\r\n", b"\xb4\x80\x00\x00", b"\xb6\x03\x02\x01\x00",
                            ber.tlv(C, 22, b"x" * 70_000, constructed=True)[:100]):
                with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                    started = time.monotonic()
                    sock.sendall(garbage)
                    closing = read(sock)
                    assert closing.tag == protocol.CLOSE and closing.ctx(211).int() == protocol.PROTOCOL_ERROR
                    assert time.monotonic() - started < 1.5


class TestCopies:
    @staticmethod
    def ask(lib, title):
        """The one record with ``title`` in its title, as interlibrary loan asks for it."""
        from app.z3950 import client

        with listening(lib) as port, pytest.MonkeyPatch.context() as patch:
            patch.setattr(client, "private_addresses_allowed", lambda: True)
            target = client.Target("127.0.0.1", port, lib.slug, syntax="opac")
            [record] = asyncio.run(client.find(target, client.words(4, title), seconds=5)).records
        return record

    @pytest.fixture
    def branch(self, lib):
        """A branch with a room in it, where the public book has three more
        copies: on loan (due on a day that is another in UTC), being held for
        a patron, and in."""
        from datetime import datetime, timedelta, timezone

        from app.models import BibHolding, BibItem, LibraryLoan, ShelvingLocation

        db, oid, rec = lib.db, lib.seeded.org.organization_id, lib.seeded.rec
        lib.seeded.org.timezone = "America/New_York"
        east = ShelvingLocation(organization_id=oid, name="East Branch", code="EAST")
        db.add(east)
        db.flush()
        room = ShelvingLocation(organization_id=oid, name="Upstairs", parent_id=east.location_id)
        db.add(room)
        db.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=rec.bib_record_id, location_id=room.location_id,
                             call_number="QA2")
        db.add(holding)
        db.flush()
        out = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode="BARCODE-5", status="checked_out",
                      enumeration="a")
        db.add_all([out, *(
            BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=f"BARCODE-{n}", status=status, enumeration=e)
            for n, status, e in ((6, "awaiting_pickup", "b"), (7, "available", "c")))])
        db.flush()
        db.add(LibraryLoan(organization_id=oid, item_id=out.item_id,
                           loaned_at=datetime.now(timezone.utc) - timedelta(days=400),
                           due_at=datetime(2030, 5, 2, 3, 59, tzinfo=timezone.utc)))
        db.commit()
        # As a session of the server's own would find them.
        db.expire_all()

    def test_an_opac_record_says_which_copies_are_in(self, lib, branch):
        record = self.ask(lib, "public book")
        assert Record(data=record.data)["245"]["a"].startswith("A public book")
        said = [
            {k: v for k, v in h.items() if v and k != "circulation"}
            | {"copies": [{k: v for k, v in c.items() if v is not None} for c in h["circulation"]]}
            for h in record.holdings
        ]
        assert said == [
            # The one shown of its first two, at the desk: one stays in, the other is out.
            {"location": "RR", "shelving_location": "Reading Room", "call_number": "QA1", "note": "Ask at the desk",
             "enumeration": "v.1-2", "copies": [
                 {"available": True, "on_hold": False, "note": "Library use only", "enumeration": "v.1"},
                 {"available": False, "on_hold": False, "note": "Restricted access", "enumeration": "v.2"}]},
            # The branch it's at, and the day it's due there.
            {"location": "EAST", "shelving_location": "East Branch, Upstairs", "call_number": "QA2", "copies": [
                {"available": False, "on_hold": False, "due": "2030-05-01", "enumeration": "a"},
                {"available": False, "on_hold": True, "enumeration": "b"},
                {"available": True, "on_hold": False, "enumeration": "c"}]},
        ]
        assert b"BARCODE" not in record.data and "SECRET" not in str(record.holdings)

    def test_interlibrary_loan_asks_for_the_ones_that_may_leave(self, lib, branch):
        from app.connectors.core import library_system as ls

        record = self.ask(lib, "public book")
        copies = ls.copies_of(Record(data=record.data), record, {"copies": "opac", "record_syntax": "opac"})
        assert [(c.library, c.status, c.due) for c in copies] == [
            ("RR", ls.NOT_LENT, None), ("RR", ls.OUT, None),
            ("EAST", ls.OUT, "2030-05-01"), ("EAST", ls.OUT, None), ("EAST", ls.AVAILABLE, None),
        ]

    def test_a_record_with_no_copies(self, lib):
        record = self.ask(lib, "birds")
        assert record.holdings == [] and Record(data=record.data)["245"]["a"].startswith("Journal of birds")


class TestWithAStandardClient:
    """YAZ (Index Data), the toolkit most library systems' Z39.50 clients
    are built on: its zoomsh, through ZOOM, as they would search us."""

    @pytest.fixture
    def zoomsh(self):
        found = shutil.which("zoomsh")
        if found is None:
            if os.environ.get("REQUIRE_YAZ"):
                pytest.fail("REQUIRE_YAZ is set, but YAZ's zoomsh isn't installed")
            pytest.skip("YAZ's zoomsh isn't installed")
        return found

    @staticmethod
    def run(zoomsh, *commands) -> str:
        done = subprocess.run([zoomsh, *commands, "quit"], capture_output=True, text=True, timeout=30, check=False)
        return done.stdout + done.stderr

    def test_searching_and_reading_records_in_each_syntax(self, lib, zoomsh):
        with listening(lib, idle_seconds=10) as port:
            here = f"127.0.0.1:{port}/{lib.slug}"
            # ISBN, in either form, then the record as MARC 21.
            out = self.run(zoomsh, "set preferredRecordSyntax usmarc", "set elementSetName F",
                           f"connect {here}", "search @attr 1=7 978-0-13-110362-7", "show 0 1")
            assert f"{here}: 1 hits" in out and "syntax=USmarc" in out, out
            assert "245 " in out and "The C programming language" in out, out
            # The same as MARCXML.
            out = self.run(zoomsh, "set preferredRecordSyntax xml", f"connect {here}",
                           "search @attr 1=1003 kernighan", "show 0 1")
            assert f"{here}: 1 hits" in out and "syntax=XML" in out, out
            assert '<record xmlns="http://www.loc.gov/MARC21/slim"' in out and "The C programming language" in out, out
            # And as SUTRS, which the client must decode as ASN.1.
            out = self.run(zoomsh, "set preferredRecordSyntax sutrs", f"connect {here}",
                           "search @and @attr 1=4 public @attr 1=4 book", "show 0 1")
            assert f"{here}: 1 hits" in out and "syntax=SUTRS" in out, out
            assert "=245" in out and "A public book" in out and "error" not in out.lower(), out
            # As OPAC: the record, and its copies.
            out = self.run(zoomsh, "set preferredRecordSyntax opac", f"connect {here}",
                           "search @attr 1=4 public", "show 0 1")
            assert f"{here}: 1 hits" in out and "syntax=OPAC" in out, out
            assert "A public book" in out and "<callNumber>QA1</callNumber>" in out, out
            assert '<availableNow value="1"/>' in out and '<availableNow value="0"/>' in out, out
            # Only what is public; an unknown database is a diagnostic.
            out = self.run(zoomsh, f"connect {here}", "search @attr 1=4 hidden")
            assert f"{here}: 0 hits" in out, out
            out = self.run(zoomsh, f"connect 127.0.0.1:{port}/no-such-library", "search birds")
            assert "Database does not exist (Bib-1:235)" in out, out


class TestConnections:
    BASE = "https://catalog.example.org"

    @staticmethod
    def _url(org):
        return f"/api/organizations/{org.organization_id}/library/connections"

    @pytest.fixture(autouse=True)
    def _library(self, auth_setup, db_session, monkeypatch):
        from app.config import get_settings

        _, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library")
        db_session.commit()
        monkeypatch.setattr(get_settings(), "app_base_url", f"{self.BASE}/")
        monkeypatch.setattr(get_settings(), "z3950_public_address", "")
        monkeypatch.setattr(get_settings(), "z3950_host_port", 210)

    def test_the_addresses_which_answer_once_the_catalog_is_public(self, auth_setup, db_session, monkeypatch):
        from app.config import get_settings
        from app.models import DiscoverConfig, Organization

        client, org, _ = auth_setup
        slug = db_session.query(Organization.slug).filter_by(organization_id=org.organization_id).scalar()
        r = client.get(self._url(org))
        assert r.status_code == 200, r.get_json()
        api = f"{self.BASE}/api/discover/{slug}/library"
        assert r.get_json() == {
            "catalog_public": False,
            "catalog_url": f"{self.BASE}/c/{slug}/library",
            "oai_pmh_url": f"{api}/oai",
            "sru_url": f"{api}/sru",
            "z3950": {"address": None, "port": 210, "database": slug},
        }
        # Off, the addresses answer nothing.
        assert client.get(r.get_json()["sru_url"].removeprefix(self.BASE)).status_code == 404

        enable_app(db_session, org.organization_id, "discover")
        config = db_session.query(DiscoverConfig).filter_by(organization_id=org.organization_id).first()
        if config is None:
            db_session.add(DiscoverConfig(organization_id=org.organization_id, library_catalog_enabled=True))
        else:
            config.library_catalog_enabled = True
        db_session.commit()
        monkeypatch.setattr(get_settings(), "z3950_public_address", "  z3950.example.org:2210 ")
        got = client.get(self._url(org)).get_json()
        assert got["catalog_public"] is True
        assert got["z3950"] == {"address": "z3950.example.org:2210", "port": 210, "database": slug}
        sru = client.get(got["sru_url"].removeprefix(self.BASE))
        assert sru.status_code == 200 and b"explainResponse" in sru.content
        oai = client.get(got["oai_pmh_url"].removeprefix(self.BASE), params={"verb": "Identify"})
        assert oai.status_code == 200 and got["oai_pmh_url"].encode() in oai.content

    def test_library_staff_only(self, auth_setup, client, db_session):
        _, org, _ = auth_setup
        for keys, status in ((["library.view"], 200), (["org.manage_settings"], 200), (["collections.view"], 403)):
            token, _ = _Permissions()._member(db_session, org, keys)
            assert AuthenticatedClient(client, token).get(self._url(org)).status_code == status
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        admin, _, _ = auth_setup
        assert admin.get(self._url(org)).status_code == 403
