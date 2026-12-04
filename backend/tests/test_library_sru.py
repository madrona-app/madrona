"""SRU search of a public Library catalog (services/library_sru.py,
GET /api/discover/{slug}/library/sru).

Invariants under test:
  * explain says what can be searched, in which schemas, at what server;
  * searchRetrieve finds records by CQL: anywhere, title, names, subjects,
    publisher, ISBN in either form, ISSN, LCCN however written, OCLC number,
    record id, year; with = all any adj ==; and, or, not, parentheses; an
    index named without its context set;
  * only what the public catalog shows: no hidden record, hidden holding,
    barcode, private copy note or local field, in MARCXML or Dublin Core,
    packed as XML or a string;
  * paging: startRecord, maximumRecords (at most 100; 0 counts only),
    recordPosition, nextRecordPosition;
  * every refusal is an SRU diagnostic: no query, bad syntax, unknown
    index, relation, schema, packing, version, operation, sorting, prox,
    a start past the end, a bad number;
  * the catalog's gate: with the library catalog off, there is no SRU.
"""
from __future__ import annotations

from urllib.parse import urlencode
from xml.etree import ElementTree as ET

import pytest

from app.services import library_sru
from tests.test_discover_library import _seed

NS = {"s": library_sru.SRW, "d": library_sru.DIAG, "z": library_sru.ZEEREX,
      "m": "http://www.loc.gov/MARC21/slim", "dc": "http://purl.org/dc/elements/1.1/",
      "oai_dc": "http://www.openarchives.org/OAI/2.0/oai_dc/"}


@pytest.fixture
def catalog(db_session):
    """The public catalog of tests/test_discover_library._seed ("A public
    book" by Ann Writer, subject Examples, 2001; "A hidden book"), with a
    private and a public copy note on the public book, and three more:
    The C programming language (ISBN 0131103628, 1988), Journal of birds
    (ISSN 1234-5679, 1950-1999) and Field notes (LCCN 85-2, OCLC 12345, 1985)."""
    from app.models import BibCopyNote, BibRecord

    seeded = _seed(db_session)
    oid = seeded.org.organization_id
    for text, private in (("Bought from a private seller.", True), ("Bookplate of a known collector.", False)):
        db_session.add(BibCopyNote(organization_id=oid, bib_record_id=seeded.rec.bib_record_id,
                                   note_type="provenance", text=text, is_private=private))
    seeded.c = BibRecord(organization_id=oid, title="The C programming language", isbn="0-13-110362-8",
                         statement_of_responsibility="Kernighan and Ritchie", date_earliest=1988, date_display="1988")
    seeded.journal = BibRecord(organization_id=oid, title="Journal of birds", record_type="serial", issn="1234-5679",
                               date_earliest=1950, date_latest=1999, publisher="Bird Society")
    seeded.notes = BibRecord(organization_id=oid, title="Field notes", lccn="85000002", oclc_number="(OCoLC)12345",
                             date_earliest=1985)
    db_session.add_all([seeded.c, seeded.journal, seeded.notes])
    db_session.commit()
    return seeded


def sru(client, slug, status=200, **args):
    r = client.get(f"/api/discover/{slug}/library/sru" + (f"?{urlencode(args)}" if args else ""))
    assert r.status_code == status, r.text[:300]
    if status != 200:
        return None
    assert r.headers["Content-Type"].startswith("text/xml")
    return ET.fromstring(r.content)


def search(client, slug, query, **args):
    return sru(client, slug, operation="searchRetrieve", version="1.2", query=query, **args)


def titles(root) -> list[str]:
    out = []
    for record in root.iter(f"{{{library_sru.SRW}}}record"):
        field = record.find(".//m:datafield[@tag='245']/m:subfield[@code='a']", NS)
        if field is None:
            field = record.find(".//dc:title", NS)
        out.append(field.text.rstrip(" /:") if field is not None else None)
    return out


def count(root) -> int:
    return int(root.findtext("s:numberOfRecords", namespaces=NS))


def diagnostic(root) -> str | None:
    uri = root.findtext(".//d:diagnostic/d:uri", namespaces=NS)
    return uri.rsplit("/", 1)[-1] if uri else None


class TestExplain:
    def test_what_can_be_searched(self, client, catalog):
        for root in (sru(client, catalog.slug), sru(client, catalog.slug, operation="explain", version="1.1")):
            assert root.tag == f"{{{library_sru.SRW}}}explainResponse"
            assert root.findtext(".//z:databaseInfo/z:title", namespaces=NS) == "Catalog Museum: library catalog"
            assert root.findtext(".//z:serverInfo/z:database", namespaces=NS) == f"api/discover/{catalog.slug}/library/sru"
            indexes = {el.text for el in root.iterfind(".//z:indexInfo/z:index/z:title", NS)}
            assert {"dc.title", "bath.isbn", "bath.lccn", "cql.serverchoice", "rec.id"} <= indexes
            assert {el.get("name") for el in root.iterfind(".//z:schemaInfo/z:schema", NS)} == {"marcxml", "dc"}


class TestSearching:
    def test_anywhere_only_whats_public(self, client, catalog):
        root = search(client, catalog.slug, "book")
        assert (count(root), titles(root)) == (1, ["A public book"])
        text = ET.tostring(root, encoding="unicode")
        assert "Bookplate of a known collector." in text
        for secret in ("Bought from a private seller.", "BARCODE-1", "SECRET-CALL", "STAFF-ONLY-NOTE", "secret",
                       "A hidden book"):
            assert secret not in text
        assert root.find(".//m:datafield[@tag='999']", NS) is None
        assert root.findtext(".//s:recordPosition", namespaces=NS) == "1"
        assert root.find("s:nextRecordPosition", NS) is None

    @pytest.mark.parametrize("query, expected", [
        ('dc.title = "public book"', ["A public book"]),
        ("title = programming", ["The C programming language"]),
        ("dc.creator = writer", ["A public book"]),
        ("bath.author = ritchie", ["The C programming language"]),
        ("dc.subject = examples", ["A public book"]),
        ('dc.publisher = "bird society"', ["Journal of birds"]),
        ("bath.isbn = 0131103628", ["The C programming language"]),
        ("bath.isbn = 978-0-13-110362-7", ["The C programming language"]),
        ("isbn = 9999999999", []),
        ("bath.issn = 12345679", ["Journal of birds"]),
        ("bath.lccn = 85-2", ["Field notes"]),
        ("bath.standardIdentifier = 12345", ["Field notes"]),
        ("dc.date = 1975", ["Journal of birds"]),
        ("dc.date < 1960", ["Journal of birds"]),
        ("dc.date >= 1988", ["A public book", "Journal of birds", "The C programming language"]),
        ('dc.title all "field notes"', ["Field notes"]),
        ('dc.title any "birds programming"', ["Journal of birds", "The C programming language"]),
        ('dc.title adj "notes field"', []),
        ('dc.title == "programming language"', ["The C programming language"]),
        ("birds or programming", ["Journal of birds", "The C programming language"]),
        ("dc.date > 1900 and (birds or notes)", ["Field notes", "Journal of birds"]),
        ("dc.date > 1900 not birds", ["A public book", "Field notes", "The C programming language"]),
    ])
    def test_cql(self, client, catalog, query, expected):
        root = search(client, catalog.slug, query, maximumRecords=10)
        assert diagnostic(root) is None, ET.tostring(root)[:400]
        assert (titles(root), count(root)) == (expected, len(expected))

    def test_by_record_id(self, client, catalog):
        root = search(client, catalog.slug, f"rec.id = {catalog.c.bib_record_id}")
        assert titles(root) == ["The C programming language"]
        assert count(search(client, catalog.slug, f"rec.id = {catalog.hidden.bib_record_id}")) == 0
        assert count(search(client, catalog.slug, "rec.id = not-an-id")) == 0


class TestRecords:
    def test_dublin_core_and_string_packing(self, client, catalog):
        root = search(client, catalog.slug, "programming", recordSchema="dc")
        assert root.findtext(".//s:recordSchema", namespaces=NS) == "info:srw/schema/1/dc-v1.1"
        assert root.findtext(".//oai_dc:dc/dc:title", namespaces=NS) == "The C programming language"
        packed = search(client, catalog.slug, "programming", recordPacking="string")
        data = packed.find(".//s:recordData", NS)
        assert len(data) == 0 and "The C programming language" in data.text and "<" in data.text

    def test_paging(self, client, catalog):
        first = search(client, catalog.slug, "dc.date > 1900", maximumRecords=2)
        assert (count(first), titles(first)) == (4, ["A public book", "Field notes"])
        assert first.findtext("s:nextRecordPosition", namespaces=NS) == "3"
        last = search(client, catalog.slug, "dc.date > 1900", maximumRecords=2, startRecord=3)
        assert titles(last) == ["Journal of birds", "The C programming language"]
        assert [p.text for p in last.iterfind(".//s:recordPosition", NS)] == ["3", "4"]
        assert last.find("s:nextRecordPosition", NS) is None
        only = search(client, catalog.slug, "dc.date > 1900", maximumRecords=0)
        assert (count(only), titles(only)) == (4, [])


class TestDiagnostics:
    @pytest.mark.parametrize("args, number", [
        ({"operation": "searchRetrieve", "version": "1.2"}, "7"),
        ({"query": "title ="}, "10"),
        ({"query": "(birds"}, "10"),
        ({"query": "dc.color = red"}, "16"),
        ({"query": "dc.date any 1980"}, "19"),
        ({"query": "dc.date = nineteen"}, "36"),
        ({"query": "dc.title all/stem birds"}, "20"),
        ({"query": "birds prox notes"}, "37"),
        ({"query": "birds", "recordSchema": "mods"}, "66"),
        ({"query": "birds", "recordPacking": "json"}, "71"),
        ({"query": "birds", "maximumRecords": "500"}, "6"),
        ({"query": "birds", "startRecord": "0"}, "6"),
        ({"query": "birds", "startRecord": "abc"}, "6"),
        ({"query": "birds", "startRecord": "9"}, "61"),
        ({"query": "birds", "sortKeys": "title"}, "80"),
    ])
    def test_refused_as_diagnostics(self, client, catalog, args, number):
        root = sru(client, catalog.slug, **{"operation": "searchRetrieve", "version": "1.2", **args})
        assert root.tag == f"{{{library_sru.SRW}}}searchRetrieveResponse"
        assert (diagnostic(root), count(root)) == (number, 0)

    @pytest.mark.parametrize("query, number", [
        # Nested deeper than the parser goes, and more booleans than it takes:
        # diagnostics, not an error from running out of stack.
        ("(" * 600 + "birds" + ")" * 600, "10"),
        ("(" * (library_sru.MAX_NESTING + 1) + "birds" + ")" * (library_sru.MAX_NESTING + 1), "10"),
        (" and ".join(["birds"] * 1500)[: library_sru.MAX_QUERY_LENGTH], "38"),
        (" or ".join(["a"] * (library_sru.MAX_BOOLEANS + 2)), "38"),
        ("birds " * 1000, "10"),
    ])
    def test_queries_too_large_are_diagnostics(self, client, catalog, query, number):
        root = search(client, catalog.slug, query)
        assert (diagnostic(root), count(root)) == (number, 0)

    def test_as_deep_and_long_as_allowed(self, client, catalog):
        depth = library_sru.MAX_NESTING
        assert diagnostic(search(client, catalog.slug, "(" * depth + "birds" + ")" * depth)) is None
        assert diagnostic(search(client, catalog.slug, " or ".join(["birds"] * (library_sru.MAX_BOOLEANS + 1)))) is None

    def test_a_start_past_anything_found(self, client, catalog):
        """Nothing found: no diagnostic, and nothing fetched from a start the
        database couldn't count to."""
        root = search(client, catalog.slug, "zzzqqqxx", startRecord="99999999999999999999")
        assert (diagnostic(root), count(root)) == (None, 0)
        root = search(client, catalog.slug, "birds", startRecord="99999999999999999999")
        assert diagnostic(root) == "61"

    def test_version_and_operation(self, client, catalog):
        assert diagnostic(sru(client, catalog.slug, operation="searchRetrieve", version="2.0", query="x")) == "5"
        assert diagnostic(sru(client, catalog.slug, operation="scan", version="1.2", scanClause="x")) == "4"


class TestGate:
    def test_no_sru_when_the_catalog_is_off(self, client, db_session):
        seeded = _seed(db_session, catalog_on=False)
        sru(client, seeded.slug, status=404)
        sru(client, "no-such-library", status=404)
