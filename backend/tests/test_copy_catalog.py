"""Copy cataloging without the API: identifiers, the two sources' responses,
what is left out of a copied record, and how a source failing is reported.

No test reaches the network: requests.get is replaced, and every record is
made up for the test.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
import requests
from pymarc import Field, Leader, Record, Subfield
from pymarc.marcxml import record_to_xml

from app.config import get_settings
from app.services import copy_catalog as cc
from app.services import marc_crosswalk as mc


def _f(tag, ind, *subs):
    return Field(tag=tag, indicators=list(ind), subfields=[Subfield(c, v) for c, v in subs])


def made_up_record(*, isbn="9780000000002", lccn="  2001000002", title="A made-up book"):
    r = Record()
    r.leader = Leader("00000cam a2200000 i 4500")
    r.add_field(Field(tag="001", data="12345"))
    r.add_field(Field(tag="008", data="010101s2001    nyu           000 0 eng  "))
    if lccn:
        r.add_field(_f("010", "  ", ("a", lccn)))
    if isbn:
        r.add_field(_f("020", "  ", ("a", f"{isbn} (hardcover)")))
    r.add_field(_f("100", "1 ", ("a", "Writer, Ann,"), ("e", "author."),
                   ("0", "http://id.loc.gov/authorities/names/n00000001")))
    r.add_field(_f("245", "10", ("a", f"{title} /"), ("c", "Ann Writer.")))
    r.add_field(_f("264", " 1", ("a", "New York :"), ("b", "Example Press,"), ("c", "2001.")))
    r.add_field(_f("650", " 0", ("a", "Examples.")))
    r.add_field(_f("852", "  ", ("b", "THEIRS"), ("h", "QA1")))
    r.add_field(_f("906", "  ", ("a", "7")))
    r.add_field(_f("955", "  ", ("a", "their processing note")))
    return r


def sru_response(*records: Record) -> bytes:
    body = b"".join(
        b"<zs:record><zs:recordSchema>marcxml</zs:recordSchema><zs:recordPacking>xml</zs:recordPacking><zs:recordData>"
        + record_to_xml(r, namespace=True)
        + b"</zs:recordData></zs:record>"
        for r in records
    )
    return (
        b'<?xml version="1.0"?><zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/">'
        b"<zs:version>1.1</zs:version><zs:numberOfRecords>" + str(len(records)).encode()
        + b"</zs:numberOfRecords><zs:records>" + body + b"</zs:records></zs:searchRetrieveResponse>"
    )


class FakeResponse:
    def __init__(self, status=200, content=b"", json_data=None):
        self.status_code = status
        self.content = content if json_data is None else json.dumps(json_data).encode()
        self.text = self.content.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.content)


@pytest.fixture
def http(monkeypatch):
    """Record each outbound request and answer with whatever the test queues."""
    calls: list[dict] = []
    answers: list = []

    def fake_get(url, params=None, timeout=None, headers=None):
        calls.append({"url": url, "params": params, "timeout": timeout, "headers": headers})
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(cc.requests, "get", fake_get)
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)
    return calls, answers


class TestIdentifiers:
    @pytest.mark.parametrize("raw, isbn", [
        ("978-0-262-03384-8", "9780262033848"),
        ("0 262 03384 4", "0262033844"),
        ("080442957x", "080442957X"),
    ])
    def test_isbn_normalized(self, raw, isbn):
        assert cc.normalize_isbn(raw) == isbn

    @pytest.mark.parametrize("raw", ["", "12345", "97802620338489", "ISBN 0262033844", "026203384Y"])
    def test_not_an_isbn(self, raw):
        with pytest.raises(cc.CopyCatalogError):
            cc.normalize_isbn(raw)

    def test_isbn_forms(self):
        assert cc.isbn_forms("0262033844") == {"0262033844", "9780262033848"}
        assert cc.isbn_forms("9780262033848") == {"0262033844", "9780262033848"}
        # A wrong check digit, or a 979 ISBN, has no other form.
        assert cc.isbn_forms("0262033845") == {"0262033845"}
        assert cc.isbn_forms("9791034304236") == {"9791034304236"}

    # The Library of Congress's own examples of LCCN normalization.
    @pytest.mark.parametrize("raw, lccn", [
        ("n78-890351", "n78890351"),
        ("n78-89035", "n78089035"),
        ("n 78890351 ", "n78890351"),
        (" 85000002 ", "85000002"),
        ("85-2 ", "85000002"),
        ("2001-000002", "2001000002"),
        ("75-425165//r75", "75425165"),
        (" 79139101 /AC/r932", "79139101"),
    ])
    def test_lccn_normalized(self, raw, lccn):
        assert cc.normalize_lccn(raw) == lccn

    @pytest.mark.parametrize("raw", ["", "abc", "85-x2", "123", "abcd12345678"])
    def test_not_an_lccn(self, raw):
        with pytest.raises(cc.CopyCatalogError):
            cc.normalize_lccn(raw)


class TestLibraryOfCongress:
    def test_searches_both_isbn_forms_and_reads_the_records(self, http, db_session, auth_setup):
        calls, answers = http
        _, org, _ = auth_setup
        answers.append(FakeResponse(content=sru_response(made_up_record(isbn="9780262033848"))))
        result = cc.search(db_session, org.organization_id, "loc", isbn="978-0-262-03384-8", lccn=None)
        (call,) = calls
        assert call["url"] == cc.LOC_SRU_URL
        assert call["params"]["query"] == "bath.isbn=0262033844 or bath.isbn=9780262033848"
        assert call["params"]["recordSchema"] == "marcxml"
        assert call["timeout"] == get_settings().library_copy_catalog_timeout_seconds
        assert call["headers"]["User-Agent"].startswith("Madrona/")
        assert result["query"] == {"isbn": "9780262033848"}
        (c,) = result["candidates"]
        assert (c["title"], c["publisher"], c["isbn"], c["lccn"]) == (
            "A made-up book", "Example Press", "9780262033848", "2001000002",
        )
        assert c["names"] == [{"heading": "Writer, Ann", "role": "author"}]
        assert c["subjects"] == ["Examples"]
        assert c["existing"] == []

    def test_leaves_out_the_source_librarys_own_fields(self, http, db_session, auth_setup):
        _, answers = http
        _, org, _ = auth_setup
        answers.append(FakeResponse(content=sru_response(made_up_record())))
        (c,) = cc.search(db_session, org.organization_id, "loc", isbn="9780000000002", lccn=None)["candidates"]
        tags = [next(iter(f)) for f in c["marc"]["fields"]]
        assert "852" not in tags and not any(t.startswith("9") for t in tags)
        assert "Left out Library of Congress's own fields: 852, 906, 955." in c["notes"]
        assert {"tag": "245", "indicators": "10", "text": "$a A made-up book / $c Ann Writer."} in c["fields"]

    def test_leaves_out_what_the_source_library_says_about_its_own_copy(self, http, db_session, auth_setup):
        _, answers = http
        _, org, _ = auth_setup
        record = made_up_record()
        for tag in ("541", "561", "562", "563", "583", "590"):
            record.add_ordered_field(_f(tag, "1 ", ("a", f"their {tag}")))
        answers.append(FakeResponse(content=sru_response(record)))
        (c,) = cc.search(db_session, org.organization_id, "loc", isbn="9780000000002", lccn=None)["candidates"]
        tags = [next(iter(f)) for f in c["marc"]["fields"]]
        assert not {"541", "561", "562", "563", "583", "590"} & set(tags)
        assert "Left out Library of Congress's own fields: 541, 561, 562, 563, 583, 590, 852, 906, 955." in c["notes"]
        # Saved, the record has no notes about a copy this library does not hold.
        lib = mc.to_library(cc.record_from_json(c["marc"]))
        assert lib.copy_notes == []

    def test_a_record_without_the_searched_identifier_is_not_offered(self, http, db_session, auth_setup):
        _, answers = http
        _, org, _ = auth_setup
        answers.append(FakeResponse(content=sru_response(
            made_up_record(isbn="9780000000002", title="Has it"),
            made_up_record(isbn="9780000000019", title="Loose match"),
        )))
        result = cc.search(db_session, org.organization_id, "loc", isbn="9780000000002", lccn=None)
        assert [c["title"] for c in result["candidates"]] == ["Has it"]

    def test_lccn_search(self, http, db_session, auth_setup):
        calls, answers = http
        _, org, _ = auth_setup
        answers.append(FakeResponse(content=sru_response(made_up_record(lccn="  2001000002"))))
        result = cc.search(db_session, org.organization_id, "loc", isbn=None, lccn="2001-2")
        assert calls[0]["params"]["query"] == "bath.lccn=2001000002"
        assert len(result["candidates"]) == 1

    @pytest.mark.parametrize("answer, message", [
        (requests.Timeout(), "did not answer within 15 seconds"),
        (FakeResponse(status=404), r"answered with an error \(HTTP 404\)"),
        (FakeResponse(content=b"<not xml"), "could not be read"),
        (FakeResponse(content=b'<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/"><zs:diagnostics>'
                              b"<diagnostic>Unsupported index</diagnostic></zs:diagnostics></zs:searchRetrieveResponse>"),
         "could not run the search"),
    ])
    def test_failures_are_reported(self, http, db_session, auth_setup, answer, message):
        _, answers = http
        _, org, _ = auth_setup
        answers.append(answer)
        with pytest.raises(cc.SourceUnavailable, match=message):
            cc.search(db_session, org.organization_id, "loc", isbn="9780000000002", lccn=None)
        assert answers == []  # not tried again

    @pytest.mark.parametrize("first", [FakeResponse(status=502), requests.ConnectionError()])
    def test_a_dropped_request_is_tried_once_more(self, http, db_session, auth_setup, first):
        calls, answers = http
        _, org, _ = auth_setup
        answers.extend([first, FakeResponse(content=sru_response(made_up_record()))])
        result = cc.search(db_session, org.organization_id, "loc", isbn="9780000000002", lccn=None)
        assert len(calls) == 2 and len(result["candidates"]) == 1

    @pytest.mark.parametrize("answer, message", [
        (FakeResponse(status=503), r"answered with an error \(HTTP 503\)"),
        (requests.ConnectionError(), "could not be reached"),
    ])
    def test_only_once(self, http, db_session, auth_setup, answer, message):
        calls, answers = http
        _, org, _ = auth_setup
        answers.extend([answer, answer])
        with pytest.raises(cc.SourceUnavailable, match=message):
            cc.search(db_session, org.organization_id, "loc", isbn="9780000000002", lccn=None)
        assert len(calls) == 2


OPEN_LIBRARY_ENTRY = {
    "key": "/books/OL1M",
    "title": "A made-up book",
    "subtitle": "with a subtitle",
    "authors": [{"name": "Ann Writer"}, {"name": "Tom Turner"}],
    "by_statement": "by Ann Writer and Tom Turner.",
    "publishers": [{"name": "Example Press"}],
    "publish_places": [{"name": "New York"}],
    "publish_date": "March 2001",
    "number_of_pages": 312,
    "identifiers": {"isbn_13": ["9780000000002"], "isbn_10": ["0000000000"], "lccn": ["2001000002"],
                    "oclc": ["123456"]},
    "classifications": {"lc_classifications": ["QA1 .W7 2001"], "dewey_decimal_class": ["510"]},
    "subjects": [{"name": "Examples"}, {"name": "open_syllabus_project"}, {"name": "nyt:fiction=2001-01-01"},
                 {"name": "examples"}],
    "subject_places": [{"name": "New York"}],
    "notes": "Includes index.",
}


class TestOpenLibrary:
    def test_builds_a_short_marc_record(self):
        record = cc.record_from_openlibrary(OPEN_LIBRARY_ENTRY, today=date(2026, 11, 29))
        leader = str(record.leader)
        assert leader[5:10] == "nam a" and leader[17:19] == "3n"
        f008 = record["008"].data
        assert len(f008) == 40 and f008[:15] == "261129s2001    " and f008[35:38] == "|||" and f008[39] == "d"
        assert [f["a"] for f in record.get_fields("020")] == ["9780000000002", "0000000000"]
        assert record["035"]["a"] == "(OCoLC)123456"
        assert str(record["050"]) == "=050  \\4$aQA1 .W7 2001"
        assert record["245"].get_subfields("a", "b", "c") == [
            "A made-up book", "with a subtitle", "by Ann Writer and Tom Turner.",
        ]
        assert str(record["264"]) == "=264  \\1$aNew York$bExample Press$cMarch 2001"
        assert record["300"]["a"] == "312 pages"
        assert record["588"]["a"] == "Description based on Open Library record OL1M."
        # Machine tags and repeats are not subjects; names stay uncontrolled.
        assert [(f.indicator2, f["a"]) for f in record.get_fields("653")] == [("0", "Examples"), ("5", "New York")]
        assert [f["a"] for f in record.get_fields("720")] == ["Ann Writer", "Tom Turner"]

    def test_maps_like_any_other_record(self):
        lib = mc.to_library(cc.record_from_openlibrary(OPEN_LIBRARY_ENTRY))
        cols = lib.columns
        assert (cols["title"], cols["subtitle"], cols["statement_of_responsibility"]) == (
            "A made-up book", "with a subtitle", "by Ann Writer and Tom Turner",
        )
        assert (cols["record_type"], cols["date_earliest"], cols["language"], cols["call_number"]) == (
            "book", 2001, None, "QA1 .W7 2001",
        )
        assert (cols["isbn"], cols["lccn"], cols["oclc_number"]) == ("9780000000002", "2001000002", "123456")
        # Not authority headings: they are not turned into the library's names or subjects.
        assert lib.names == [] and lib.subjects == []

    def test_sparse_entry(self):
        record = cc.record_from_openlibrary({"title": "Only a title", "authors": [{"name": "Someone"}]})
        assert record["008"].data[6:11] == "nuuuu"
        assert record["245"].get_subfields("a", "c") == ["Only a title", "Someone"]
        assert record.get_fields("264", "300", "588") == []

    def test_search(self, http, db_session, auth_setup):
        calls, answers = http
        _, org, _ = auth_setup
        answers.append(FakeResponse(json_data={"ISBN:9780000000002": OPEN_LIBRARY_ENTRY}))
        result = cc.search(db_session, org.organization_id, "openlibrary", isbn="9780000000002", lccn=None)
        assert calls[0]["url"] == cc.OPEN_LIBRARY_URL
        assert calls[0]["params"] == {"bibkeys": "ISBN:9780000000002", "format": "json", "jscmd": "data"}
        (c,) = result["candidates"]
        assert c["source_label"] == "Open Library" and c["title"] == "A made-up book"
        assert any("not linked to the library's names" in n for n in c["notes"])

    def test_nothing_found(self, http, db_session, auth_setup):
        _, answers = http
        _, org, _ = auth_setup
        answers.append(FakeResponse(json_data={}))
        assert cc.search(db_session, org.organization_id, "openlibrary", isbn="9780000000002", lccn=None)[
            "candidates"] == []

    def test_unreadable_answer(self, http, db_session, auth_setup):
        _, answers = http
        _, org, _ = auth_setup
        answers.append(FakeResponse(content=b"<html>busy</html>"))
        with pytest.raises(cc.SourceUnavailable, match="could not be read"):
            cc.search(db_session, org.organization_id, "openlibrary", isbn="9780000000002", lccn=None)


class TestSources:
    def test_setting_chooses_and_orders_them(self, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "library_copy_catalog_sources", " openlibrary, loc ,nowhere,loc")
        assert [s.key for s in cc.enabled_sources()] == ["openlibrary", "loc"]
        monkeypatch.setattr(settings, "library_copy_catalog_sources", "")
        assert cc.enabled_sources() == []

    def test_a_source_that_is_off_cannot_be_searched(self, monkeypatch, db_session, auth_setup):
        _, org, _ = auth_setup
        monkeypatch.setattr(get_settings(), "library_copy_catalog_sources", "openlibrary")
        with pytest.raises(cc.CopyCatalogError, match="not one this server searches"):
            cc.search(db_session, org.organization_id, "loc", isbn="9780000000002", lccn=None)

    @pytest.mark.parametrize("isbn, lccn", [(None, None), ("9780000000002", "2001000002")])
    def test_one_identifier(self, db_session, auth_setup, isbn, lccn):
        _, org, _ = auth_setup
        with pytest.raises(cc.CopyCatalogError, match="an ISBN or an LCCN"):
            cc.search(db_session, org.organization_id, "loc", isbn=isbn, lccn=lccn)


class TestRecordFromJson:
    def test_checks_and_strips_again(self):
        record = cc.record_from_json(made_up_record().as_dict())
        assert record.get_fields("852", "906", "955") == []
        assert record["245"]["a"] == "A made-up book /"

    @pytest.mark.parametrize("marc, message", [
        ({"leader": "x", "fields": "not a list"}, "not a MARC record"),
        ({"fields": [{"245": {"ind1": "0", "ind2": "0", "subfields": [{"c": "no title"}]}}],
          "leader": "00000nam a2200000 a 4500"}, "no title"),
        ({"leader": "00000nam a2200000 a 4500", "fields": [{"500": {"ind1": " ", "ind2": " ",
          "subfields": [{"a": "x" * 400_000}]}}]}, "too large"),
    ])
    def test_rejects(self, marc, message):
        with pytest.raises(cc.CopyCatalogError, match=message):
            cc.record_from_json(marc)
