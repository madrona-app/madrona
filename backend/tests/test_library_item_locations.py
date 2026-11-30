"""Where a library copy is (services/library_holdings.py): its own shelving
location and call number, when shelved apart from its holding, and a
temporary location, with the effective values that follow.

A record is found under every location a holding of it is shelved at, or a
copy is shelved or kept at for now, staff and public alike (the public: only
holdings it shows and copies not withdrawn). MARC writes a copy shelved apart
as an 852 of its own, its temporary location as 876 $l, and reads each 876
as belonging to the 852 before it.
"""
from __future__ import annotations

import json
from types import SimpleNamespace as NS
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from pymarc import Field, Leader, Record, Subfield
from sqlalchemy import text

from app.services import library_holdings as shelving
from app.services import marc_crosswalk as mc
from tests.conftest import enable_app


def _send(client, method, url, body):
    return getattr(client, method)(url, data=json.dumps(body), content_type="application/json")


def _lib(org):
    return f"/api/organizations/{org.organization_id}/library"


def _f(tag, *subs):
    return Field(tag=tag, indicators=[" ", " "], subfields=[Subfield(c, v) for c, v in subs])


def _db_only(monkeypatch):
    """The list's database search: no search index."""
    from app.search.library import service as library_search

    def unavailable(*_a, **_k):
        raise library_search.LibrarySearchUnavailable()

    monkeypatch.setattr(library_search, "search", unavailable)


# ============================================================================
# The rules
# ============================================================================

class TestEffectiveValues:
    def test_a_copy_is_where_its_holding_is_unless_it_says_otherwise(self):
        room, shelf, display = uuid4(), uuid4(), uuid4()
        holding = NS(location_id=room, call_number="QA1")
        plain = NS(location_id=None, temporary_location_id=None, call_number=None)
        assert (shelving.permanent_location_id(plain, holding), shelving.effective_location_id(plain, holding),
                shelving.effective_call_number(plain, holding)) == (room, room, "QA1")
        apart = NS(location_id=shelf, temporary_location_id=None, call_number="QA1 c.2")
        assert (shelving.permanent_location_id(apart, holding), shelving.effective_location_id(apart, holding),
                shelving.effective_call_number(apart, holding)) == (shelf, shelf, "QA1 c.2")
        away = NS(location_id=None, temporary_location_id=display, call_number=None)
        assert (shelving.permanent_location_id(away, holding), shelving.effective_location_id(away, holding)) == (
            room, display,
        )

    def test_a_record_is_under_every_location_its_holdings_and_copies_are(self):
        main, annex, display, store, gone = (uuid4() for _ in range(5))
        record = NS(holdings=[
            NS(location_id=main, suppressed=False, items=[
                NS(location_id=None, temporary_location_id=display, withdrawn=False),
                NS(location_id=annex, temporary_location_id=None, withdrawn=False),
                NS(location_id=gone, temporary_location_id=None, withdrawn=True),
            ]),
            NS(location_id=store, suppressed=True, items=[
                NS(location_id=None, temporary_location_id=None, withdrawn=False),
            ]),
        ])
        assert shelving.record_location_ids(record, public=False) == {main, annex, display, store, gone}
        # The public: no hidden holding, no withdrawn copy.
        assert shelving.record_location_ids(record, public=True) == {main, annex, display}


# ============================================================================
# MARC
# ============================================================================

def _paths(**locations):
    return {loc_id: NS(path=path, code=code) for loc_id, (path, code) in locations.items()}


class TestMarcHoldings:
    def _record(self):
        room, annex, display, store = uuid4(), uuid4(), uuid4(), uuid4()
        paths = {
            room: NS(path="Main, Reading Room", code="RR"), annex: NS(path="Annex", code=None),
            display: NS(path="Main, Exhibition Hall", code="EXH"), store: NS(path="Store", code=None),
        }

        def item(barcode, **kw):
            values = dict(location_id=None, temporary_location_id=None, call_number=None, copy_number=None,
                          enumeration=None, withdrawn=False)
            return NS(barcode=barcode, **{**values, **kw})

        record = NS(holdings=[
            # A holding with no copies of its own comes first in the database ...
            NS(location_id=store, call_number="ST 1", public_note=None, staff_note=None, suppressed=False, items=[]),
            NS(location_id=room, call_number="QA1", public_note="Ask", staff_note="Staff", suppressed=False, items=[
                item("B1", copy_number="1"),
                item("B2", copy_number="2", location_id=annex),
                item("B3", copy_number="3", call_number="QA1 c.3"),
                item("B4", copy_number="4", temporary_location_id=display),
                item("B5", copy_number="5", location_id=room, call_number="QA1"),  # its own, the same: no 852 of its own
                item("B6", copy_number="6", withdrawn=True),
                item("B7", copy_number="7", temporary_location_id=store),
            ]),
            NS(location_id=annex, call_number=None, public_note=None, staff_note=None, suppressed=True,
               items=[item("B8")]),
        ])
        return record, paths

    def test_a_copy_shelved_apart_has_an_852_of_its_own_after_its_holding(self):
        record, paths = self._record()
        holdings = shelving.marc_holdings(record, paths, public=False)
        assert [(h.location_code, h.location_name, h.call_number, [i.barcode for i in h.items]) for h in holdings] == [
            ("RR", "Main, Reading Room", "QA1", ["B1", "B4", "B5", "B6", "B7"]),
            (None, "Annex", "QA1", ["B2"]),
            ("RR", "Main, Reading Room", "QA1 c.3", ["B3"]),
            (None, "Annex", None, ["B8"]),
            # ... and goes last, so an 876 comes between the 852s.
            (None, "Store", "ST 1", []),
        ]
        assert (holdings[0].public_note, holdings[0].staff_note) == ("Ask", "Staff")
        assert (holdings[1].public_note, holdings[1].staff_note) == (None, None)  # the holding's, said once
        # A temporary location: its code, else its path.
        assert [(i.barcode, i.temporary_location) for i in holdings[0].items if i.temporary_location] == [
            ("B4", "EXH"), ("B7", "Store"),
        ]

    def test_the_public_gets_what_the_catalog_shows(self):
        record, paths = self._record()
        holdings = shelving.marc_holdings(record, paths, public=True)
        assert [(h.location_name, h.call_number, [i.copy_number for i in h.items]) for h in holdings] == [
            ("Main, Reading Room", "QA1", ["1", "4", "5", "7"]),
            ("Annex", "QA1", ["2"]),
            ("Main, Reading Room", "QA1 c.3", ["3"]),
            ("Store", "ST 1", []),
        ]
        items = [i for h in holdings for i in h.items]
        assert {i.barcode for i in items} == {None} and {i.temporary_location for i in items} == {None}
        assert {h.staff_note for h in holdings} == {None}

    def test_written_and_read_back_each_copy_is_at_its_own_852(self):
        record, paths = self._record()
        holdings = shelving.marc_holdings(record, paths, public=False)
        bib = NS(bib_record_id=uuid4(), marc_json=None, record_type="book", title="Copies apart", subtitle=None,
                 statement_of_responsibility=None, edition=None, place=None, publisher=None, date_display=None,
                 date_earliest=None, date_latest=None, extent=None, series_statement=None, language=None, isbn=None,
                 issn=None, lccn=None, oclc_number=None, call_number=None, format_notes=None, notes=None,
                 created_at=None, updated_at=None)
        out = mc.to_marc(bib, [], [], holdings, copy_notes=[], org_code=None)
        assert [str(f) for f in out.get_fields("852", "876")] == [
            "=852  \\\\$bRR$cMain, Reading Room$hQA1$zAsk$xStaff",
            "=876  \\\\$pB1$t1", "=876  \\\\$pB4$t4$lEXH", "=876  \\\\$pB5$t5", "=876  \\\\$pB6$t6",
            "=876  \\\\$pB7$t7$lStore",
            "=852  \\\\$cAnnex$hQA1", "=876  \\\\$pB2$t2",
            "=852  \\\\$bRR$cMain, Reading Room$hQA1 c.3", "=876  \\\\$pB3$t3",
            "=852  \\\\$cAnnex", "=876  \\\\$pB8",
            "=852  \\\\$cStore$hST 1",
        ]
        warnings: list[str] = []
        read = mc._holdings(out, warnings)
        assert warnings == []
        assert [(h.location_name, h.call_number, [(i.barcode, i.temporary_location) for i in h.items])
                for h in read] == [
            ("Main, Reading Room", "QA1",
             [("B1", None), ("B4", "EXH"), ("B5", None), ("B6", None), ("B7", "Store")]),
            ("Annex", "QA1", [("B2", None)]),
            ("Main, Reading Room", "QA1 c.3", [("B3", None)]),
            ("Annex", None, [("B8", None)]),
            ("Store", "ST 1", []),
        ]


class TestReadingHoldings:
    def _read(self, *fields):
        r = Record()
        r.leader = Leader("00000cam a2200000 i 4500")
        r.add_field(_f("245", ("a", "Copies")))
        for f in fields:
            r.add_field(f)
        warnings: list[str] = []
        return mc._holdings(r, warnings), warnings

    def test_each_876_belongs_to_the_852_before_it(self):
        holdings, warnings = self._read(
            _f("852", ("b", "A")), _f("876", ("p", "1")), _f("876", ("p", "2")),
            _f("852", ("b", "B")), _f("876", ("p", "3")),
        )
        assert [(h.location_code, [i.barcode for i in h.items]) for h in holdings] == [("A", ["1", "2"]), ("B", ["3"])]
        assert warnings == []

    def test_876s_after_every_852_go_on_the_first_and_the_import_says_so(self):
        """Sorted by tag, a record says nothing of which location its copies
        are at."""
        holdings, warnings = self._read(
            _f("852", ("b", "A")), _f("852", ("b", "B")), _f("876", ("p", "1")), _f("876", ("p", "2")),
        )
        assert [(h.location_code, [i.barcode for i in h.items]) for h in holdings] == [("A", ["1", "2"]), ("B", [])]
        assert warnings == ["The record has several 852 holdings; its 876 items were all put on the first."]

    def test_one_852_has_every_876_and_876_l_is_the_temporary_location(self):
        holdings, warnings = self._read(_f("852", ("b", "A")), _f("876", ("p", "1"), ("l", "Reserve Room.")))
        (holding,) = holdings
        assert [(i.barcode, i.temporary_location) for i in holding.items] == [("1", "Reserve Room")]
        assert warnings == []


# ============================================================================
# Through the API
# ============================================================================

@pytest.fixture
def lib(auth_setup, db_session):
    """A record with a holding in Main > Reading Room (QA1), and the
    library's other locations."""
    from app.models import ShelvingLocation

    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    oid = org.organization_id
    main = ShelvingLocation(organization_id=oid, name="Main", code="MAIN")
    db_session.add(main)
    db_session.flush()
    room = ShelvingLocation(organization_id=oid, name="Reading Room", code="RR", parent_id=main.location_id)
    display = ShelvingLocation(organization_id=oid, name="Exhibition Hall", code="EXH", parent_id=main.location_id)
    annex = ShelvingLocation(organization_id=oid, name="Annex")
    bindery = ShelvingLocation(organization_id=oid, name="Bindery")
    db_session.add_all([room, display, annex, bindery])
    db_session.commit()
    rid = _send(client, "post", f"{_lib(org)}/records", {"title": "Where copies are"}).get_json()["bib_record_id"]
    hid = _send(client, "post", f"{_lib(org)}/records/{rid}/holdings",
                {"location_id": str(room.location_id), "call_number": "QA1"}).get_json()["holding_id"]
    return NS(client=client, org=org, rid=rid, hid=hid, items=f"{_lib(org)}/records/{rid}/holdings/{hid}/items",
              main=main, room=room, display=display, annex=annex, bindery=bindery)


class TestApi:
    def test_a_plain_copy_takes_its_holdings_values(self, lib):
        body = _send(lib.client, "post", lib.items, {"barcode": "L1"}).get_json()
        assert (body["location_id"], body["temporary_location_id"], body["call_number"]) == (None, None, None)
        assert (body["effective_location_id"], body["effective_location_name"], body["effective_location_code"],
                body["effective_call_number"]) == (str(lib.room.location_id), "Main, Reading Room", "RR", "QA1")

    def test_its_own_location_and_call_number_and_a_temporary_location(self, lib):
        r = _send(lib.client, "post", lib.items, {
            "barcode": "L2", "location_id": str(lib.annex.location_id), "call_number": " QA1 c.2 ",
            "temporary_location_id": str(lib.display.location_id),
        })
        assert r.status_code == 201, r.get_json()
        body = r.get_json()
        assert (body["location_name"], body["call_number"], body["temporary_location_name"],
                body["temporary_location_code"]) == ("Annex", "QA1 c.2", "Main, Exhibition Hall", "EXH")
        assert (body["effective_location_name"], body["effective_call_number"]) == ("Main, Exhibition Hall", "QA1 c.2")

        url = f"{lib.items}/{body['item_id']}"
        # A partial update leaves the rest as it was.
        body = _send(lib.client, "patch", url, {"barcode": "L2b"}).get_json()
        assert (body["location_name"], body["temporary_location_name"]) == ("Annex", "Main, Exhibition Hall")
        # Back: the temporary location cleared, then the copy with its holding again.
        body = _send(lib.client, "patch", url, {"temporary_location_id": None}).get_json()
        assert (body["temporary_location_id"], body["effective_location_name"]) == (None, "Annex")
        body = _send(lib.client, "patch", url, {"location_id": "", "call_number": ""}).get_json()
        assert (body["location_id"], body["call_number"], body["effective_location_name"],
                body["effective_call_number"]) == (None, None, "Main, Reading Room", "QA1")

    def test_the_record_shows_each_copy_where_it_is(self, lib):
        _send(lib.client, "post", lib.items, {"barcode": "L3", "temporary_location_id": str(lib.bindery.location_id)})
        (holding,) = lib.client.get(f"{_lib(lib.org)}/records/{lib.rid}").get_json()["holdings"]
        (item,) = holding["items"]
        assert (item["temporary_location_name"], item["effective_location_name"]) == ("Bindery", "Bindery")

    def test_only_this_librarys_locations(self, lib, db_session):
        from app.models import Organization, ShelvingLocation

        other = Organization(name="Elsewhere", slug=f"else-{uuid4().hex[:8]}", status="active", is_demo=False)
        db_session.add(other)
        db_session.flush()
        theirs = ShelvingLocation(organization_id=other.organization_id, name="Their room")
        db_session.add(theirs)
        db_session.commit()
        for key in ("location_id", "temporary_location_id"):
            r = _send(lib.client, "post", lib.items, {key: str(theirs.location_id)})
            assert r.status_code == 400 and "Shelving location not found" in json.dumps(r.get_json()), key
        item = _send(lib.client, "post", lib.items, {}).get_json()
        r = _send(lib.client, "patch", f"{lib.items}/{item['item_id']}", {"temporary_location_id": str(uuid4())})
        assert r.status_code == 400
        r = _send(lib.client, "patch", f"{lib.items}/{item['item_id']}", {"location_id": "not-an-id"})
        assert r.status_code in (400, 422)
        assert _send(lib.client, "post", lib.items, {"call_number": "x" * 101}).status_code == 422

    def test_the_list_finds_a_copys_own_call_number(self, lib, monkeypatch):
        _db_only(monkeypatch)
        _send(lib.client, "post", lib.items, {"call_number": "OVERSIZE 7"})
        found = lib.client.get(f"{_lib(lib.org)}/records?q=oversize").get_json()["items"]
        assert [i["bib_record_id"] for i in found] == [lib.rid]

    def test_the_location_filter_finds_copies_shelved_or_kept_there(self, lib, monkeypatch):
        _db_only(monkeypatch)

        def found(path):
            r = lib.client.get(f"{_lib(lib.org)}/records?{urlencode({'location': path})}")
            assert r.status_code == 200, r.get_json()
            return lib.rid in [i["bib_record_id"] for i in r.get_json()["items"]]

        assert [found(p) for p in ("Main", "Main, Reading Room", "Annex", "Bindery")] == [True, True, False, False]
        _send(lib.client, "post", lib.items, {"location_id": str(lib.annex.location_id),
                                              "temporary_location_id": str(lib.bindery.location_id)})
        # Its holding's location, the copy's own, and where it is for now.
        assert [found(p) for p in ("Main, Reading Room", "Annex", "Bindery", "Main, Exhibition Hall")] == [
            True, True, True, False,
        ]

    def test_a_location_copies_use_cannot_be_deleted(self, lib):
        item = _send(lib.client, "post", lib.items, {"temporary_location_id": str(lib.bindery.location_id),
                                                     "location_id": str(lib.bindery.location_id)}).get_json()
        loc_url = f"{_lib(lib.org)}/locations/{lib.bindery.location_id}"
        assert lib.client.get(loc_url).get_json()["item_count"] == 1  # once, though it is both
        r = lib.client.delete(loc_url)
        assert r.status_code == 409
        assert "1 copy has it as their own or temporary location" in json.dumps(r.get_json())
        _send(lib.client, "patch", f"{lib.items}/{item['item_id']}", {"temporary_location_id": None, "location_id": None})
        assert lib.client.get(loc_url).get_json()["item_count"] == 0
        assert lib.client.delete(loc_url).status_code == 200

    def test_the_refusal_lists_every_reason(self, lib):
        _send(lib.client, "post", lib.items, {"temporary_location_id": str(lib.main.location_id)})
        r = lib.client.delete(f"{_lib(lib.org)}/locations/{lib.main.location_id}")
        assert r.status_code == 409
        assert (
            "Main cannot be deleted: 1 copy has it as their own or temporary location and it has 2 sub-locations. "
            "Move them first, or mark it inactive."
        ) in json.dumps(r.get_json())

    def test_the_history_names_the_locations(self, lib, db_session):
        from tests.test_entity_audit_child_rows import _diffs, _events

        item = _send(lib.client, "post", lib.items, {"barcode": "L-H"}).get_json()
        url = f"{lib.items}/{item['item_id']}"
        _send(lib.client, "patch", url, {"temporary_location_id": str(lib.bindery.location_id)})
        _send(lib.client, "patch", url, {"location_id": str(lib.annex.location_id), "temporary_location_id": None})
        updates = _events(db_session, lib.org.organization_id, "bib_record", lib.rid, "link_updated", "bib_item")
        diffs = [_diffs(e) for e in updates]
        assert len(diffs) == 2
        assert {"temporary_location_id": (None, "Bindery")} in diffs
        assert {"location_id": (None, "Annex"), "temporary_location_id": ("Bindery", None)} in diffs
        # A holding's move is in its history too.
        _send(lib.client, "patch", f"{_lib(lib.org)}/records/{lib.rid}/holdings/{lib.hid}",
              {"location_id": str(lib.annex.location_id)})
        (moved,) = _events(db_session, lib.org.organization_id, "bib_record", lib.rid, "link_updated", "bib_holding")
        assert _diffs(moved) == {"location_id": ("Reading Room", "Annex")}


# ============================================================================
# Search
# ============================================================================

def test_search_documents_carry_each_copys_locations_and_call_number(lib, db_session):
    from app.search.library.transformer import build_documents

    _send(lib.client, "post", lib.items, {"location_id": str(lib.annex.location_id), "call_number": "QA1 c.2"})
    _send(lib.client, "post", lib.items, {"temporary_location_id": str(lib.display.location_id)})
    _send(lib.client, "post", lib.items, {"location_id": str(lib.bindery.location_id), "call_number": "GONE 1",
                                          "withdrawn": True})
    (doc,) = build_documents(db_session, [lib.rid])
    assert doc["locations"] == ["Annex", "Bindery", "Main", "Main, Exhibition Hall", "Main, Reading Room"]
    # The public: not where a withdrawn copy was.
    assert doc["public_locations"] == ["Annex", "Main", "Main, Exhibition Hall", "Main, Reading Room"]
    assert doc["call_numbers"] == ["GONE 1", "QA1", "QA1 c.2"]
    assert doc["public_call_numbers"] == ["QA1", "QA1 c.2"]


def test_renaming_a_location_reindexes_records_whose_copies_are_there(lib, db_session, monkeypatch):
    from app.search.library import service as library_search

    sent: list = []
    monkeypatch.setattr(library_search, "is_available", lambda: True)
    monkeypatch.setattr(library_search, "push", lambda docs, deleted: sent.append(docs))
    _send(lib.client, "post", lib.items, {"temporary_location_id": str(lib.bindery.location_id)})
    sent.clear()
    r = _send(lib.client, "patch", f"{_lib(lib.org)}/locations/{lib.bindery.location_id}", {"name": "Conservation"})
    assert r.status_code == 200
    assert [d["bib_record_id"] for docs in sent for d in docs] == [lib.rid]
    assert "Conservation" in sent[-1][0]["locations"]


# ============================================================================
# The public catalog
# ============================================================================

def test_the_public_record_and_filter(client, db_session, monkeypatch):
    from app.models import BibHolding, BibItem, ShelvingLocation
    from tests.test_discover_library import _api, _seed

    _db_only(monkeypatch)
    s = _seed(db_session)
    oid = s.org.organization_id
    annex = ShelvingLocation(organization_id=oid, name="Annex")
    hall = ShelvingLocation(organization_id=oid, name="Hall")
    bindery = ShelvingLocation(organization_id=oid, name="Bindery")
    db_session.add_all([annex, hall, bindery])
    db_session.flush()
    shown = db_session.query(BibHolding).filter(
        BibHolding.bib_record_id == s.rec.bib_record_id, BibHolding.suppressed == False,  # noqa: E712
    ).one()
    secret = db_session.query(BibHolding).filter(
        BibHolding.bib_record_id == s.rec.bib_record_id, BibHolding.suppressed == True,  # noqa: E712
    ).one()
    by_enum = {i.enumeration: i for i in db_session.query(BibItem).filter(BibItem.holding_id == shown.holding_id)}
    by_enum["v.1"].location_id, by_enum["v.1"].call_number = annex.location_id, "QA1 v.1"
    by_enum["v.2"].temporary_location_id = hall.location_id
    by_enum["v.3"].temporary_location_id = bindery.location_id  # withdrawn
    db_session.query(BibItem).filter(BibItem.holding_id == secret.holding_id).update(
        {"temporary_location_id": bindery.location_id})  # a hidden holding's copy
    db_session.commit()

    record = client.get(f"{_api(s.slug)}/records/{s.rec.bib_record_id}").get_json()
    (holding,) = record["holdings"]
    assert [(i["enumeration"], i["location"], i["temporary_location"], i["call_number"]) for i in holding["items"]] == [
        ("v.1", "Annex", None, "QA1 v.1"),
        ("v.2", "Reading Room", "Hall", "QA1"),  # the record's call number, as the holding has none
    ]

    def titles(location):
        return [i["title"] for i in client.get(f"{_api(s.slug)}/search?{urlencode({'location': location})}")
                .get_json()["items"]]

    assert titles("Annex") == ["A public book"]
    assert titles("Hall") == ["A public book"]
    assert titles("Reading Room") == ["A public book"]
    assert titles("Bindery") == []  # only a withdrawn copy and a hidden holding's copy are there


# ============================================================================
# Datestamps
# ============================================================================

def test_a_copys_own_location_and_call_number_move_the_datestamp_but_not_its_temporary_one(db_session):
    from app.models import BibItem, ShelvingLocation
    from tests.test_discover_library import _seed
    from tests.test_library_triggers import _backdate, _touched

    s = _seed(db_session)
    hall = ShelvingLocation(organization_id=s.org.organization_id, name="Hall")
    db_session.add(hall)
    db_session.flush()
    item = db_session.query(BibItem).filter(
        BibItem.organization_id == s.org.organization_id, BibItem.barcode == "BARCODE-1",
    ).one()

    _backdate(db_session)
    item.temporary_location_id = hall.location_id
    db_session.flush()
    assert _touched(db_session, s.rec) == [False]  # harvested records leave temporary locations out

    hall.name = "Great Hall"
    db_session.flush()
    assert _touched(db_session, s.rec) == [False]

    item.location_id = hall.location_id
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]

    _backdate(db_session)
    hall.name = "The Hall"  # now where a copy is shelved
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]

    _backdate(db_session)
    item.call_number = "QA1 c.1"
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]


def test_the_trigger_function_reads_a_copys_location(db_session):
    """The datestamp function is the seed's (the migration's downgrade puts
    back the one before)."""
    body = db_session.execute(text(
        "SELECT prosrc FROM pg_proc WHERE oid = to_regprocedure('library.touch_bib_records()')"
    )).scalar()
    assert "i.location_id IN (SELECT location_id FROM tree)" in body


# ============================================================================
# MARC import and export through the API
# ============================================================================

class TestMarcApi:
    def _upload(self, client, org, data, dry_run):
        import io

        return client.post(f"{_lib(org)}/import", data={
            "file": (io.BytesIO(data), "records.mrc"), "dry_run": str(dry_run).lower(),
        }, content_type="multipart/form-data")

    def _file(self, *fields):
        r = Record()
        r.leader = Leader("00000cam a2200000 i 4500")
        r.add_field(Field(tag="008", data="020808s2003    enk           000 f eng d"))
        r.add_field(_f("245", ("a", "Imported copies /")))
        for f in fields:
            r.add_field(f)
        return r.as_marc()

    def test_876_l_places_a_copy_for_now_by_code_name_or_path(self, lib):
        data = self._file(
            _f("852", ("c", "Main, Reading Room"), ("h", "QA9")),  # a path, as an export from here writes it
            _f("876", ("p", f"I-{uuid4().hex[:6]}"), ("l", "EXH")),
            _f("876", ("p", f"I-{uuid4().hex[:6]}"), ("l", "Bindery")),
            _f("876", ("p", f"I-{uuid4().hex[:6]}"), ("l", "Main, Exhibition Hall")),
            _f("876", ("p", f"I-{uuid4().hex[:6]}"), ("l", "Nowhere known")),
        )
        preview = self._upload(lib.client, lib.org, data, True).get_json()
        assert preview["unknown_locations"] == ["Nowhere known"]
        result = self._upload(lib.client, lib.org, data, False).get_json()
        assert result["items"] == 4
        assert result["warnings"] == [
            "Record 1: temporary location Nowhere known is not one of the library's shelving locations; "
            "the copy was added without it."
        ]
        rid = next(i["bib_record_id"] for i in lib.client.get(f"{_lib(lib.org)}/records?q=imported").get_json()["items"])
        (holding,) = lib.client.get(f"{_lib(lib.org)}/records/{rid}").get_json()["holdings"]
        assert holding["location_name"] == "Main, Reading Room"
        assert sorted(i["temporary_location_name"] or "-" for i in holding["items"]) == [
            "-", "Bindery", "Main, Exhibition Hall", "Main, Exhibition Hall",
        ]

    def test_an_export_brought_back_keeps_each_copy_where_it_was(self, lib, db_session):
        from app.models import BibRecord

        base = f"B-{uuid4().hex[:6]}"
        _send(lib.client, "post", lib.items, {"barcode": f"{base}-1"})
        _send(lib.client, "post", lib.items, {"barcode": f"{base}-2", "location_id": str(lib.annex.location_id),
                                              "call_number": "QA1 c.2"})
        _send(lib.client, "post", lib.items, {"barcode": f"{base}-3", "temporary_location_id": str(lib.bindery.location_id)})
        exported = lib.client.get(f"{_lib(lib.org)}/export?format=marc")
        data = exported.data if hasattr(exported, "data") else exported.content
        # Read back as new copies: the barcodes go, so they can be reused.
        db_session.query(BibRecord).filter(BibRecord.organization_id == lib.org.organization_id).delete()
        db_session.commit()
        result = self._upload(lib.client, lib.org, data, False).get_json()
        assert result["warnings"] == [] and result["items"] == 3, result
        rid = lib.client.get(f"{_lib(lib.org)}/records").get_json()["items"][0]["bib_record_id"]
        holdings = lib.client.get(f"{_lib(lib.org)}/records/{rid}").get_json()["holdings"]
        where = sorted(
            (i["barcode"], h["location_name"], h["call_number"], i["temporary_location_name"])
            for h in holdings for i in h["items"]
        )
        assert where == [
            (f"{base}-1", "Main, Reading Room", "QA1", None),
            (f"{base}-2", "Annex", "QA1 c.2", None),  # a holding of its own now: MARC's way
            (f"{base}-3", "Main, Reading Room", "QA1", "Bindery"),
        ]
