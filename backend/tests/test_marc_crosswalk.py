"""MARC 21 <-> library records: reading, the field map, and writing back.

Every record here is made up for the test; no third-party catalog data.
"""
from __future__ import annotations

import unicodedata
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest
from pymarc import Field, Leader, Record, Subfield

from app.services import marc_crosswalk as mc


def _f(tag, ind="  ", *subs):
    return Field(tag=tag, indicators=list(ind), subfields=[Subfield(c, v) for c, v in subs])


def _record(leader="00000cam a2200000 i 4500", f008="020808s2003    enk      b    000 f eng d", *fields):
    r = Record()
    r.leader = Leader(leader)
    r.add_field(Field(tag="001", data="test-1"))
    if f008 is not None:
        r.add_field(Field(tag="008", data=f008))
    for f in fields:
        r.add_field(f)
    return r


def _book():
    return _record(
        "00000cam a2200000 i 4500", "020808s2003    enk      b    000 f eng d",
        _f("010", "  ", ("a", "  2002027283")),
        _f("020", "  ", ("a", "9780140449136 (pbk.)")),
        _f("035", "  ", ("a", "(OCoLC)ocm50803541")),
        _f("050", "00", ("a", "PG3326.P7"), ("b", "M33 2003")),
        _f("100", "1 ", ("a", "Writer, Ann,"), ("d", "1821-1881,"), ("e", "author."),
           ("0", "http://id.loc.gov/authorities/names/n79130807")),
        _f("245", "10", ("a", "A made-up title :"), ("b", "a subtitle /"), ("c", "Ann Writer ; translated by Tom Turner.")),
        _f("250", "  ", ("a", "2nd ed.")),
        _f("264", " 1", ("a", "London :"), ("b", "Example Press,"), ("c", "2003.")),
        _f("300", "  ", ("a", "xliii, 718 pages ;"), ("c", "20 cm.")),
        _f("490", "0 ", ("a", "Example classics")),
        _f("504", "  ", ("a", "Includes bibliographical references.")),
        _f("650", " 0", ("a", "Murder"), ("z", "Russia"), ("v", "Fiction."),
           ("0", "http://id.loc.gov/authorities/subjects/sh85088454")),
        _f("655", " 7", ("a", "Psychological fiction."), ("2", "lcgft")),
        _f("700", "1 ", ("a", "Turner, Tom,"), ("d", "1945-"), ("4", "trl")),
        _f("852", "  ", ("b", "MAIN"), ("c", "Reading Room"), ("h", "PG3326.P7 M33 2003"), ("x", "Staff only")),
        _f("876", "  ", ("p", "39000012345678"), ("t", "1"), ("3", "v. 1")),
        _f("999", "  ", ("a", "local data")),
    )


def _iso2709(leader9: bytes, fields: list[tuple[str, bytes]]) -> bytes:
    """A binary record built by hand, for encodings pymarc will not write."""
    directory, data = b"", b""
    for tag, body in fields:
        body += b"\x1e"
        directory += tag.encode() + b"%04d" % len(body) + b"%05d" % len(data)
        data += body
    directory += b"\x1e"
    base = 24 + len(directory)
    leader = b"%05d" % (base + len(data) + 1) + b"cam " + leader9 + b"22" + b"%05d" % base + b" a 4500"
    return leader + directory + data + b"\x1d"


class TestReading:
    def test_binary_utf8(self):
        records, errors = mc.read_records(_book().as_marc())
        assert errors == [] and len(records) == 1 and records[0][0] == 1
        assert records[0][1]["245"]["a"] == "A made-up title :"

    def test_marc8_is_decoded_and_normalized(self):
        data = _iso2709(b" ", [("001", b"m8"), ("245", b"10\x1faCaf\xe2e /\x1fcAnn.")])
        (_, record), = mc.read_records(data)[0]
        title = mc.to_library(record).columns["title"]
        assert title == "Café"
        assert unicodedata.is_normalized("NFC", title)

    def test_marcxml(self):
        xml = mc.write_marcxml([_book(), _book()])
        records, errors = mc.read_records(xml)
        assert [i for i, _ in records] == [1, 2] and errors == []

    def test_marcxml_entity_expansion_is_refused(self):
        bomb = (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
                b'<collection xmlns="http://www.loc.gov/MARC21/slim"><record><leader>&b;</leader></record></collection>')
        with pytest.raises(mc.MARCError, match="not valid MARCXML"):
            mc.read_records(bomb)

    def test_unreadable_record_is_reported_and_others_kept(self):
        good = _book().as_marc()
        records, errors = mc.read_records(good + b"00026garbage-not-a-record\x1d" + good)
        assert len(records) >= 1
        assert errors and errors[0].startswith("Record 2 could not be read")

    def test_empty_and_oversized(self, monkeypatch):
        with pytest.raises(mc.MARCError, match="empty"):
            mc.read_records(b"   ")
        monkeypatch.setattr(mc, "MAX_RECORDS", 2)
        with pytest.raises(mc.MARCError, match="more than 2 records"):
            mc.read_records(_book().as_marc() * 3)


class TestPunctuation:
    @pytest.mark.parametrize("raw, clean", [
        ("A made-up title /", "A made-up title"),
        ("London :", "London"),
        ("Example Press,", "Example Press"),
        ("2003.", "2003"),
        ("c2009.", "c2009"),
        ("The art of war.", "The art of war"),
        ("Writer, Ann, 1821-1881.", "Writer, Ann, 1821-1881"),
        ("Thomas H. Cormen ... [et al.].", "Thomas H. Cormen ... [et al.]"),
        ("[1999?].", "[1999?]"),
        # A point that belongs to the last word stays.
        ("2nd ed.", "2nd ed."),
        ("Cormen, Thomas H.", "Cormen, Thomas H."),
        ("xi, 312 p. :", "xi, 312 p."),
        ("20 cm.", "20 cm"),
        ("Example Co.,", "Example Co."),
        ("Printed in the U.S.", "Printed in the U.S."),
        ("   ", None),
        (" /", None),
    ])
    def test_closing_punctuation(self, raw, clean):
        assert mc._clean(raw) == clean


class TestFieldMap:
    def test_book_columns(self):
        lib = mc.to_library(_book())
        assert lib.columns == {
            "record_type": "book",
            "title": "A made-up title",
            "subtitle": "a subtitle",
            "statement_of_responsibility": "Ann Writer ; translated by Tom Turner",
            "edition": "2nd ed.",
            "place": "London",
            "publisher": "Example Press",
            "date_display": "2003",
            "date_earliest": 2003,
            "date_latest": 2003,
            "extent": "xliii, 718 pages ; 20 cm",
            "series_statement": "Example classics",
            "language": "English",
            "isbn": "9780140449136",
            "issn": None,
            "lccn": "2002027283",
            "oclc_number": "50803541",
            "call_number": "PG3326.P7 M33 2003",
            "format_notes": None,
            "notes": "Includes bibliographical references.",
        }
        assert lib.warnings == []
        assert lib.marc_json["fields"][-1] == {"999": {"ind1": " ", "ind2": " ", "subfields": [{"a": "local data"}]}}

    def test_names_subjects_holdings(self):
        lib = mc.to_library(_book())
        assert [(n.heading, n.name_type, n.dates, n.lcnaf_id, n.role) for n in lib.names] == [
            ("Writer, Ann, 1821-1881", "personal", "1821-1881", "n79130807", "author"),
            ("Turner, Tom, 1945-", "personal", "1945-", None, "translator"),
        ]
        assert [(s.heading, s.subject_type, s.vocabulary, s.authority_id) for s in lib.subjects] == [
            ("Murder -- Russia -- Fiction", "topical", "lcsh", "sh85088454"),
            ("Psychological fiction", "genre_form", "lcgft", None),
        ]
        (h,) = lib.holdings
        assert (h.location_code, h.location_name, h.call_number, h.staff_note) == ("MAIN", "Reading Room", "PG3326.P7 M33 2003", "Staff only")
        assert [(i.barcode, i.copy_number, i.enumeration) for i in h.items] == [("39000012345678", "1", "v. 1")]

    @pytest.mark.parametrize("leader,f008,f007,expected", [
        ("00000cam a2200000 i 4500", "020808s2003    enk           000 f eng d", None, "book"),
        ("00000cam a2200000 i 4500", "020808s2003    enk     f     000 f eng d", None, "braille"),
        ("00000cam a2200000 i 4500", "020808s2003    enk     d     000 f eng d", None, "large_print"),
        ("00000cam a2200000 i 4500", "020808s2003    enk           000 f eng d", "fb|a", "braille"),
        ("00000cas a2200000 i 4500", "020808c19579999mdu          0   a0eng d", None, "serial"),
        ("00000cim a2200000 i 4500", "020808s2003    enk           000 f eng d", None, "audio"),
        ("00000cgm a2200000 i 4500", "020808s2003    enk           000 f eng d", None, "video"),
        ("00000ctm a2200000 i 4500", "020808s2003    enk           000 f eng d", None, "manuscript"),
        ("00000ckm a2200000 i 4500", "020808s2003    enk           000 f eng d", None, "other"),
    ])
    def test_record_type(self, leader, f008, f007, expected):
        fields = [_f("245", "00", ("a", "T"))]
        record = _record(leader, f008, *fields)
        if f007:
            record.add_ordered_field(Field(tag="007", data=f007))
        assert mc.record_type_of(record) == expected

    @pytest.mark.parametrize("f008,expected", [
        ("020808s2003    enk           000 f eng d", (2003, 2003)),
        ("020808m19501960enk           000 f eng d", (1950, 1960)),
        ("020808q19uu    enk           000 f eng d", (1900, 1999)),
        ("020808c19579999mdu          0   a0eng d", (1957, None)),
        ("020808d19571970mdu          0   a0eng d", (1957, 1970)),
        ("020808nuuuuuuuuenk           000 f eng d", (None, None)),
    ])
    def test_years_from_008(self, f008, expected):
        record = _record("00000cam a2200000 i 4500", f008, _f("245", "00", ("a", "T")))
        cols = mc.to_library(record).columns
        assert (cols["date_earliest"], cols["date_latest"]) == expected

    def test_year_from_imprint_when_008_is_missing(self):
        record = _record("00000cam a2200000 i 4500", None, _f("245", "00", ("a", "T")),
                         _f("260", "  ", ("a", "Boston :"), ("b", "Pub,"), ("c", "c1999.")))
        cols = mc.to_library(record).columns
        assert (cols["place"], cols["publisher"], cols["date_earliest"]) == ("Boston", "Pub", 1999)

    def test_name_kinds_and_relators(self):
        record = _record("00000cam a2200000 i 4500", None, _f("245", "00", ("a", "T")),
                         _f("110", "2 ", ("a", "National Association of Handweavers."), ("b", "Research Division.")),
                         _f("700", "3 ", ("a", "Keller family."), ("e", "editor.")),
                         _f("711", "2 ", ("a", "Example Conference"), ("n", "(3rd :"), ("d", "1990)")),
                         _f("700", "1 ", ("a", "Smith, Jo."), ("0", "(DLC)n  86012345")))
        names = [(n.heading, n.name_type, n.role, n.lcnaf_id) for n in mc.to_library(record).names]
        assert names == [
            ("National Association of Handweavers. Research Division", "corporate", "author", None),
            ("Keller family", "family", "editor", None),
            ("Example Conference (3rd : 1990)", "meeting", "contributor", None),
            ("Smith, Jo", "personal", "contributor", "n86012345"),
        ]

    def test_subject_vocabularies(self):
        record = _record("00000cam a2200000 i 4500", None, _f("245", "00", ("a", "T")),
                         _f("650", " 2", ("a", "Blindness.")),
                         _f("650", " 7", ("a", "Braille."), ("2", "fast"), ("0", "(OCoLC)fst00838551")),
                         _f("651", " 0", ("a", "Maryland"), ("x", "History.")),
                         _f("650", " 4", ("a", "Local topic.")))
        subjects = [(s.heading, s.subject_type, s.vocabulary, s.authority_id) for s in mc.to_library(record).subjects]
        assert subjects == [
            ("Blindness", "topical", "mesh", None),
            ("Braille", "topical", "fast", "fst00838551"),
            ("Maryland -- History", "geographic", "lcsh", None),
            ("Local topic", "topical", "local", None),
        ]


def _bib(lib, **overrides):
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    values = {**lib.columns, **overrides}
    return NS(bib_record_id=uuid.uuid4(), marc_json=lib.marc_json, created_at=now, updated_at=now, **values)


def _links(lib):
    names = [(NS(heading=n.heading, name_type=n.name_type, lcnaf_id=n.lcnaf_id), n.role) for n in lib.names]
    subjects = [NS(heading=s.heading, subject_type=s.subject_type, vocabulary=s.vocabulary, authority_id=s.authority_id)
                for s in lib.subjects]
    return names, subjects


class TestWriting:
    def test_an_unchanged_record_comes_back_field_for_field(self):
        original = _book()
        lib = mc.to_library(original)
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib), names, subjects, lib.holdings, copy_notes=lib.copy_notes, org_code=None)
        kept = {str(f) for f in out.fields}
        for f in original.fields:
            assert str(f) in kept, f"{f.tag} changed: {f}"
        assert out["005"].data.startswith("20261129")

    def test_a_changed_value_replaces_the_fields_it_came_from(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib, title="A corrected title", call_number="LOCAL 1", notes="New note\nSecond"), names, subjects, lib.holdings, copy_notes=lib.copy_notes, org_code=None)
        assert out["245"]["a"].startswith("A corrected title")
        assert out["245"]["b"].startswith("a subtitle")
        assert [f["a"] for f in out.get_fields("090")] == ["LOCAL 1"]
        assert not out.get_fields("050")
        assert [f["a"] for f in out.get_fields("500")] == ["New note", "Second"]
        assert not out.get_fields("504")
        # Untouched fields are still verbatim.
        assert str(out["300"]) == str(_book()["300"])

    def test_dates_and_language_patch_008_in_place(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib, date_earliest=1999, date_latest=2001, language="French"), names, subjects, lib.holdings, copy_notes=lib.copy_notes, org_code=None)
        data = out["008"].data
        assert data[6:15] == "m19992001" and data[35:38] == "fre"
        assert data[18:35] == "020808s2003    enk      b    000 f eng d"[18:35]  # other codes kept

    def test_hidden_columns_leave_their_fields_out(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib), names, subjects, lib.holdings, copy_notes=lib.copy_notes, org_code=None, hidden={"notes", "isbn", "call_number"})
        assert not out.get_fields("504", "020", "050", "090")
        assert out.get_fields("245")

    def test_changed_names_and_subjects_are_rewritten(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        names = names[:1] + [(NS(heading="Reader, Ray", name_type="personal", lcnaf_id=None), "narrator")]
        subjects = subjects[:1]
        out = mc.to_marc(_bib(lib), names, subjects, lib.holdings, copy_notes=lib.copy_notes, org_code=None)
        assert out["100"]["0"] == "http://id.loc.gov/authorities/names/n79130807"
        assert [(f["a"], f["e"], f["4"]) for f in out.get_fields("700")] == [("Reader, Ray,", "narrator.", "nrt")]
        assert [f["a"] for f in out.get_fields("650", "655")] == ["Murder"]

    def test_holdings_are_always_written_from_madrona(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        holdings = [mc.HoldingData("ANX", "Annex", "X 1", "Ask at desk", None, [mc.ItemData("B2", "2", None)])]
        out = mc.to_marc(_bib(lib), names, subjects, holdings, copy_notes=lib.copy_notes, org_code=None)
        assert [str(f) for f in out.get_fields("852", "876")] == [
            "=852  \\\\$bANX$cAnnex$hX 1$zAsk at desk", "=876  \\\\$pB2$t2",
        ]

    def test_a_record_made_in_madrona(self):
        bib = NS(bib_record_id=uuid.uuid4(), marc_json=None, record_type="braille", title="Hand made",
                 subtitle=None, statement_of_responsibility="By me", edition=None, place="Baltimore", publisher="Guild Press",
                 date_display="1990", date_earliest=1990, date_latest=None, extent="3 v.", series_statement=None,
                 language="English", isbn=None, issn=None, lccn=None, oclc_number=None, call_number="HV1",
                 format_notes=None, notes=None, created_at=None, updated_at=None)
        out = mc.to_marc(bib, [], [], [], copy_notes=[], org_code=None)
        assert str(out.leader)[6:8] == "am" and str(out.leader)[9] == "a"
        assert out["001"].data == str(bib.bib_record_id)
        assert out["008"].data[6:11] == "s1990" and out["008"].data[23] == "f" and out["008"].data[35:38] == "eng"
        assert out["245"]["a"] == "Hand made /" and out["245"]["c"] == "By me."
        assert str(out["264"]) == "=264  \\1$aBaltimore :$bGuild Press,$c1990."
        assert out["090"]["a"] == "HV1"

    def test_round_trip_through_both_formats(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib), names, subjects, lib.holdings, copy_notes=lib.copy_notes, org_code=None)
        for data in (mc.write_marc([out]), mc.write_marcxml([out])):
            (_, back), = mc.read_records(data)[0]
            again = mc.to_library(back)
            assert again.columns == lib.columns
            assert [n.heading for n in again.names] == [n.heading for n in lib.names]

    def test_binary_refuses_an_oversized_record(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib, notes="x" * 9000 + "\n" + ("y" * 9000 + "\n") * 11), names, subjects, lib.holdings, copy_notes=lib.copy_notes, org_code=None)
        with pytest.raises(mc.MARCError, match="Export it as MARCXML"):
            mc.write_marc([out])
        assert mc.write_marcxml([out])


class TestLanguage:
    @pytest.mark.parametrize("code, name", [
        ("eng", "English"),
        ("FRE", "French"),
        ("nav", "nav"),  # a code without a name in the table is kept
        ("engfre", "English"),  # older records run several codes together
        ("|||", None),  # no attempt to code
        ("   ", None),
        ("en", None),
        (None, None),
    ])
    def test_language_name(self, code, name):
        assert mc.language_name(code) == name


def _copy_book():
    return _record(
        "00000cam a2200000 i 4500", "020808s1667    enk           000 1 eng d",
        _f("245", "10", ("a", "A made-up poem.")),
        _f("541", "  ", ("a", "Example Books,"), ("c", "Purchase,"), ("d", "1999."), ("h", "$400")),
        _f("541", "1 ", ("a", "Gift of the author.")),
        _f("561", "  ", ("3", "Copy 2:"), ("a", "Bookplate of a made-up collector."), ("5", "XxU")),
        _f("561", "0 ", ("a", "Bought from a private owner who asked not to be named.")),
        _f("562", "  ", ("a", "Annotated in a contemporary hand."), ("b", "Copy 2.")),
        _f("563", "  ", ("a", "Contemporary calf, rebacked."), ("u", "https://example.org/binding")),
        _f("583", "1 ", ("a", "rebacked"), ("c", "2019"), ("x", "Cost charged to the conservation fund."),
           ("z", "Ask at the desk.")),
        _f("700", "1 ", ("a", "Collector, Made Up,"), ("e", "former owner.")),
        _f("700", "1 ", ("a", "Binder, Example,"), ("4", "bnd")),
    )


class TestCopyNotes:
    def test_each_field_is_a_note_with_its_privacy(self):
        notes = mc.to_library(_copy_book()).copy_notes
        assert [(n.note_type, n.is_private, n.materials_specified, n.text) for n in notes] == [
            # 541 with no privacy information: private, the kind's default.
            ("acquisition", True, None, "Example Books, Purchase, 1999. $400"),
            ("acquisition", False, None, "Gift of the author."),
            ("provenance", False, "Copy 2", "Bookplate of a made-up collector."),
            ("provenance", True, None, "Bought from a private owner who asked not to be named."),
            ("copy_identification", False, None, "Annotated in a contemporary hand. Copy 2."),
            ("binding", False, None, "Contemporary calf, rebacked. https://example.org/binding"),
            # 583 $x is a nonpublic note: kept apart, private, so the public part can be shown.
            ("action", False, None, "rebacked 2019 Ask at the desk."),
            ("action", True, None, "Cost charged to the conservation fund."),
        ]

    def test_an_unedited_note_is_written_back_as_it_came_in(self):
        original = _copy_book()
        lib = mc.to_library(original)
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib), names, subjects, [], copy_notes=lib.copy_notes, org_code=None)
        assert [str(f) for f in out.get_fields("541", "561", "562", "563", "583")] == [
            # The privacy indicator is now always stated. $5 is written only
            # with the library's own code (TestOrganizationCode).
            "=541  0\\$aExample Books,$cPurchase,$d1999.$h$400",
            "=541  1\\$aGift of the author.",
            "=561  1\\$3Copy 2$aBookplate of a made-up collector.",
            "=561  0\\$aBought from a private owner who asked not to be named.",
            "=562  \\\\$aAnnotated in a contemporary hand.$bCopy 2.",
            "=563  \\\\$aContemporary calf, rebacked.$uhttps://example.org/binding",
            "=583  1\\$arebacked$c2019$zAsk at the desk.",
            "=583  0\\$xCost charged to the conservation fund.",
        ]
        # Read again, the notes are the same: stable on a second round trip.
        again = mc.to_library(out).copy_notes
        assert [(n.note_type, n.is_private, n.text) for n in again] == [
            (n.note_type, n.is_private, n.text) for n in lib.copy_notes
        ]

    def test_an_edited_note_is_written_as_its_text(self):
        lib = mc.to_library(_copy_book())
        names, subjects = _links(lib)
        binding = next(n for n in lib.copy_notes if n.note_type == "binding")
        binding.text = "Contemporary calf, rebacked in 1950."
        binding.is_private = True
        out = mc.to_marc(_bib(lib), names, subjects, [], copy_notes=[binding], org_code=None)
        assert [str(f) for f in out.get_fields("541", "561", "562", "563", "583")] == [
            "=563  \\\\$aContemporary calf, rebacked in 1950.",
        ]

    def test_notes_are_written_from_madrona_not_kept_from_the_import(self):
        lib = mc.to_library(_copy_book())
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib), names, subjects, [], copy_notes=[], org_code=None)
        assert out.get_fields("541", "561", "562", "563", "583") == []

    def test_provenance_roles(self):
        original = _copy_book()
        lib = mc.to_library(original)
        assert [(n.heading, n.role) for n in lib.names] == [
            ("Collector, Made Up", "former_owner"), ("Binder, Example", "binder"),
        ]
        names, subjects = _links(lib)
        names = [(n, "former_owner") for n, _ in names[:1]]  # changed, so rewritten
        out = mc.to_marc(_bib(lib), names, subjects, [], copy_notes=[], org_code=None)
        (f,) = out.get_fields("700")
        assert f.get_subfields("e", "4") == ["former owner.", "fmo"]


CODE = "XxMadT"  # a made-up MARC organization code


def _with(record: Record, *fields) -> Record:
    for f in fields:
        record.add_ordered_field(f)
    return record


class TestOrganizationCode:
    def test_codes_match_without_case_or_hyphens(self):
        assert mc.same_code("XxMadT", "xxmadt")
        assert mc.same_code("Xx-MadT", "XxMadT")
        assert not mc.same_code("XxMadT", "XxMad")
        assert not mc.same_code(None, None) and not mc.same_code("", "")

    def test_every_column_read_from_the_description_counts_as_an_edit(self):
        assert set(mc._BIBLIOGRAPHIC_COLUMNS) == set(mc.mapped_columns(_book()))

    def test_a_record_made_here(self):
        bib = NS(bib_record_id=uuid.uuid4(), marc_json=None, record_type="book", title="Hand made",
                 subtitle=None, statement_of_responsibility=None, edition=None, place=None, publisher=None,
                 date_display=None, date_earliest=None, date_latest=None, extent=None, series_statement=None,
                 language=None, isbn=None, issn=None, lccn=None, oclc_number=None, call_number=None,
                 format_notes=None, notes=None, created_at=None, updated_at=None)
        holdings = [mc.HoldingData("MAIN", "Main", "X 1", None, None, [])]
        out = mc.to_marc(bib, [], [], holdings, copy_notes=[], org_code=CODE)
        assert out["001"].data == str(bib.bib_record_id)
        assert out["003"].data == CODE
        assert str(out["040"]) == f"=040  \\\\$a{CODE}$c{CODE}"
        assert str(out["852"]) == f"=852  \\\\$a{CODE}$bMAIN$cMain$hX 1"
        assert not out.get_fields("035")

    def test_the_number_from_another_system_moves_to_035(self):
        lib = mc.to_library(_with(_book(), Field(tag="003", data="XxSrc")))
        names, subjects = _links(lib)
        bib = _bib(lib)
        out = mc.to_marc(bib, names, subjects, lib.holdings, copy_notes=[], org_code=CODE)
        assert out["001"].data == str(bib.bib_record_id) and out["003"].data == CODE
        assert [f["a"] for f in out.get_fields("035")] == ["(OCoLC)ocm50803541", "(XxSrc)test-1"]
        # Read back, the record maps to the same values: 035 adds no OCLC number.
        assert mc.to_library(out).columns == lib.columns

    def test_a_number_that_does_not_say_whose_it_is_is_not_carried(self):
        lib = mc.to_library(_book())  # 001 with no 003
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib), names, subjects, lib.holdings, copy_notes=[], org_code=CODE)
        assert [f["a"] for f in out.get_fields("035")] == ["(OCoLC)ocm50803541"]
        assert out["003"].data == CODE

    def test_this_librarys_own_number_does_not_move(self):
        # Exported from here once: 003 is the library's code, however written.
        lib = mc.to_library(_with(_book(), Field(tag="003", data="xx-madt")))
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib), names, subjects, lib.holdings, copy_notes=[], org_code=CODE)
        assert [f["a"] for f in out.get_fields("035")] == ["(OCoLC)ocm50803541"]

    def test_an_oclc_number_moves_only_when_the_record_has_none(self):
        def export(*fields, **overrides):
            record = _record("00000cam a2200000 i 4500", "020808s2003    enk      b    000 f eng d",
                             _f("245", "10", ("a", "A made-up title.")), *fields)
            record.remove_fields("001")
            record.add_ordered_field(Field(tag="001", data="ocm123"))
            record.add_ordered_field(Field(tag="003", data="OCoLC"))
            lib = mc.to_library(record)
            out = mc.to_marc(_bib(lib, **overrides), [], [], [], copy_notes=[], org_code=CODE)
            return [f["a"] for f in out.get_fields("035")]

        assert export() == ["(OCoLC)ocm123"]
        assert export(_f("035", "  ", ("a", "(OCoLC)123"))) == ["(OCoLC)123"]
        assert export(oclc_number="456") == ["(OCoLC)456"]  # staff changed it: the old one is wrong

    def test_a_library_of_congress_number_already_in_010_is_not_repeated(self):
        lib = mc.to_library(_with(_book(), Field(tag="003", data="DLC")))  # 010 is there
        out = mc.to_marc(_bib(lib), [], [], [], copy_notes=[], org_code=CODE)
        assert [f["a"] for f in out.get_fields("035")] == ["(OCoLC)ocm50803541"]
        assert out["010"]["a"].strip() == "2002027283"
        record = _with(_book(), Field(tag="003", data="DLC"))
        record.remove_fields("010")
        out = mc.to_marc(_bib(mc.to_library(record)), [], [], [], copy_notes=[], org_code=CODE)
        assert [f["a"] for f in out.get_fields("035")] == ["(OCoLC)ocm50803541", "(DLC)test-1"]

    def test_a_hidden_oclc_number_does_not_come_back_through_035(self):
        record = _with(_book(), Field(tag="003", data="OCoLC"))
        record.remove_fields("035")  # the OCLC number is only in 001
        lib = mc.to_library(record)
        shown = mc.to_marc(_bib(lib), [], [], [], copy_notes=[], org_code=CODE)
        assert [f["a"] for f in shown.get_fields("035")] == ["(OCoLC)test-1"]
        hidden = mc.to_marc(_bib(lib), [], [], [], copy_notes=[], org_code=CODE, hidden={"oclc_number"})
        assert hidden.get_fields("035") == []

    def test_040_gains_the_library_when_the_description_changes(self):
        lib = mc.to_library(_with(_book(), _f("040", "  ", ("a", "XxSrc"), ("b", "eng"), ("c", "XxSrc"))))
        names, subjects = _links(lib)
        unedited = mc.to_marc(_bib(lib), names, subjects, lib.holdings, copy_notes=[], org_code=CODE)
        assert str(unedited["040"]) == "=040  \\\\$aXxSrc$beng$cXxSrc"
        # Holdings are the library's own: changing them is not changing the record.
        moved = [mc.HoldingData("ANX", "Annex", "X 1", None, None, [])]
        assert str(mc.to_marc(_bib(lib), names, subjects, moved, copy_notes=[], org_code=CODE)["040"]) == (
            "=040  \\\\$aXxSrc$beng$cXxSrc"
        )
        for edit in ({"title": "A corrected title"}, {"language": "French"}):
            out = mc.to_marc(_bib(lib, **edit), names, subjects, lib.holdings, copy_notes=[], org_code=CODE)
            assert str(out["040"]) == f"=040  \\\\$aXxSrc$beng$cXxSrc$d{CODE}", edit
        renamed = names[:1] + [(NS(heading="Reader, Ray", name_type="personal", lcnaf_id=None), "narrator")]
        out = mc.to_marc(_bib(lib), renamed, subjects, lib.holdings, copy_notes=[], org_code=CODE)
        assert out["040"].get_subfields("d") == [CODE]

    def test_040_does_not_name_the_library_twice_in_a_row(self):
        lib = mc.to_library(_with(_book(), _f("040", "  ", ("a", "XxSrc"), ("c", "XxSrc"), ("d", "xxmadt"))))
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib, title="Changed"), names, subjects, lib.holdings, copy_notes=[], org_code=CODE)
        assert out["040"].get_subfields("d") == ["xxmadt"]

    def test_a_record_that_came_without_040_is_not_given_one(self):
        lib = mc.to_library(_book())
        names, subjects = _links(lib)
        out = mc.to_marc(_bib(lib, title="Changed"), names, subjects, lib.holdings, copy_notes=[], org_code=CODE)
        assert out.get_fields("040") == []

    def test_notes_about_copies_name_the_library_in_5(self):
        lib = mc.to_library(_copy_book())
        names, subjects = _links(lib)
        edited = next(n for n in lib.copy_notes if n.note_type == "binding")
        edited.text = "Rebacked in 1950."
        unedited = next(n for n in lib.copy_notes if n.note_type == "provenance")
        out = mc.to_marc(_bib(lib), names, subjects, [], copy_notes=[unedited, edited], org_code=CODE)
        assert [str(f) for f in out.get_fields("561", "563")] == [
            f"=561  1\\$3Copy 2$aBookplate of a made-up collector.$5{CODE}",
            f"=563  \\\\$aRebacked in 1950.$5{CODE}",
        ]
        # Read back, they are this library's notes.
        assert {n.institution for n in mc.to_library(out).copy_notes} == {CODE}

    def test_the_library_a_note_names_is_read(self):
        notes = mc.to_library(_copy_book()).copy_notes
        assert [(n.note_type, n.institution) for n in notes if n.institution] == [("provenance", "XxU")]

    def test_control_number(self):
        assert mc.control_number(_with(_book(), Field(tag="003", data=" XxSrc "))) == ("test-1", "XxSrc")
        bare = Record()
        assert mc.control_number(bare) == (None, None)


class TestBinaryLimits:
    def test_a_field_over_the_format_limit_is_refused(self):
        lib = mc.to_library(_copy_book())
        names, subjects = _links(lib)
        note = mc.CopyNoteData("provenance", "é" * 5100, None, False)  # 10,200 bytes in UTF-8
        out = mc.to_marc(_bib(lib), names, subjects, [], copy_notes=[note], org_code=None)
        with pytest.raises(mc.MARCError, match="561 field longer than binary MARC allows"):
            mc.write_marc([out])
        assert b"<datafield" in mc.write_marcxml([out])
