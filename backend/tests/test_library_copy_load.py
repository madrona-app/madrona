"""Loading copies from another system's file (services/library_copy_load.py,
routers/library_loads.py /items/load).

Invariants under test:
  * a preview changes nothing and says what loading would do: copies added,
    copies left alone (their barcode is here already), holdings made, and
    counts by location, status and how each record was found;
  * each copy finds its record by the first identifier that finds one:
    this library's record id, the old system's record number (001, then
    999 $c, then 035), ISBN in either form, LCCN, OCLC number; one more than
    one record has is a problem, one none has goes on to the next;
  * a copy goes into its record's holding at its location, or its first
    holding when no location is given, or a new one (one for each record
    and place); it keeps a call number of its own only when it differs;
    locations by code, name or path, the branch saying which of two;
  * Koha's column names and values are read (itemlost, notforloan and the
    other flags as numbers, replacementprice of 0 as none); types by code
    or name; statuses a copy can load with;
  * any wrong row stops the whole load, each problem given by its line; a
    file that can't be read is refused; loading the same file again adds
    nothing; a whole export previews at once, and loads in parts;
  * it takes library.create.
"""
from __future__ import annotations

import io
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions

ZONE = ZoneInfo("America/New_York")


def _marc(*fields) -> dict:
    return {"leader": "00000nam a2200000 a 4500", "fields": list(fields)}


def _data(tag: str, **subfields) -> dict:
    return {tag: {"ind1": " ", "ind2": " ", "subfields": [{code: value} for code, value in subfields.items()]}}


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library in New York's time zone. Main Library (MAIN) holds Stacks
    (STK) and Reference (REF); Hill Branch (BR) holds another Reference
    (BREF). Records: The River at Night (ISBN 0306406152; it came with 001
    vt-1001), with a holding in the Stacks at PS3500 .R5 and copy R-0001;
    Birds of Vermont (LCCN 2009008593, OCLC 54321; 999 $c 2002); two
    atlases with one ISBN, the first with 035 (VtOLD)3003, the second with
    001 3003. Types: Book (BK), Standard (STD)."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryLoanType, LibraryMaterialType, Organization, ShelvingLocation,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"timezone": "America/New_York"})

    def place(name, code, parent=None):
        loc = ShelvingLocation(organization_id=oid, name=name, code=code,
                               parent_id=parent.location_id if parent else None)
        db_session.add(loc)
        db_session.flush()
        return loc

    main = place("Main Library", "MAIN")
    places = NS(main=main, stacks=place("Stacks", "STK", main), ref=place("Reference", "REF", main))
    places.branch = place("Hill Branch", "BR")
    places.branch_ref = place("Reference", "BREF", places.branch)

    def record(title, **values):
        made = BibRecord(organization_id=oid, title=title, **values)
        db_session.add(made)
        db_session.flush()
        return made

    records = NS(
        river=record("The River at Night", isbn="0306406152", marc_json=_marc({"001": "vt-1001"}, {"003": "VtOLD"})),
        birds=record("Birds of Vermont", lccn="2009008593", oclc_number="54321",
                     marc_json=_marc(_data("999", c="2002", d="2002"))),
        atlas1=record("Atlas of the Green Mountains", isbn="9781566199094",
                      marc_json=_marc(_data("035", a="(VtOLD)3003"))),
        atlas2=record("Atlas of the Green Mountains, second edition", isbn="978-1-56619-909-4",
                      marc_json=_marc({"001": "3003"})),
    )
    holding = BibHolding(organization_id=oid, bib_record_id=records.river.bib_record_id,
                         location_id=places.stacks.location_id, call_number="PS3500 .R5")
    db_session.add(holding)
    db_session.flush()
    db_session.add(BibItem(organization_id=oid, holding_id=holding.holding_id, barcode="R-0001"))
    book = LibraryMaterialType(organization_id=oid, name="Book", code="BK")
    standard = LibraryLoanType(organization_id=oid, name="Standard", code="STD")
    db_session.add_all([book, standard])
    db_session.commit()
    return NS(staff=staff, client=client, db=db_session, org=org, oid=oid, places=places, records=records,
              holding=holding, book=book, standard=standard, url=f"/api/organizations/{oid}/library/items/load")


def _post(client, lib, data: bytes, dry_run=True):
    body = {"file": (io.BytesIO(data), "copies.csv"), "dry_run": "true" if dry_run else "false"}
    return client.post(lib.url, data=body, content_type="multipart/form-data")


def _load(lib, text: str, status=200, dry_run=True) -> dict:
    r = _post(lib.staff, lib, text.encode("utf-8"), dry_run=dry_run)
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _said(r) -> str:
    body = r.get_json()
    return body.get("detail") or body.get("error", {}).get("message", "")


def _copy(lib, barcode):
    from app.models import BibItem

    lib.db.expire_all()
    return lib.db.query(BibItem).filter(BibItem.organization_id == lib.oid, BibItem.barcode == barcode).one_or_none()


def _copies(lib) -> int:
    from app.models import BibItem

    lib.db.expire_all()
    return lib.db.query(BibItem).filter(BibItem.organization_id == lib.oid).count()


KOHA = (
    "biblionumber,barcode,homebranch,location,itemcallnumber,itype,notforloan,itemlost,withdrawn,damaged,"
    "replacementprice,dateaccessioned,datelastseen,enumchron,copynumber,itemnotes\n"
    "vt-1001,R-0002,MAIN,STK,PS3500 .R5,BK,0,0,0,0,24.95,2019-03-04,2026-11-01 10:30:00,,2,Gift of the Friends\n"
    "2002,B-0001,BR,Reference,QL684.V5,,1,0,0,0,0.00,,,,,\n"
    "3003,A-0001,,,,,,,,,,,,v.2 1999,,\n"
    "vt-1001,r-0001,,,,,,,,,,,,,,\n"
    '2002,B-0002,MAIN,REF,,,0,2,1,1,"1,250.00",,,,,\n'
)


class TestKohaItems:
    def test_preview_then_load(self, lib):
        got = _load(lib, KOHA)
        assert got["dry_run"] is True
        assert (got["rows"], got["create"], got["skip"], got["new_holdings"]) == (5, 4, 1, 3)
        assert got["ignored_columns"] == ["itemnotes"] and got["problems"] == []
        assert got["matched_by"] == [{"key": "record_number", "label": "Record number", "copies": 4}]
        assert got["by_location"] == [
            {"location": "Hill Branch, Reference", "copies": 1}, {"location": "Main Library, Reference", "copies": 1},
            {"location": "Main Library, Stacks", "copies": 1}, {"location": None, "copies": 1},
        ]
        assert got["by_status"] == [{"status": "available", "label": "Available", "copies": 3},
                                    {"status": "lost", "label": "Lost", "copies": 1}]
        assert got["withdrawn"] == 1
        assert got["copies"][0] == {"line": 2, "barcode": "R-0002", "title": "The River at Night",
                                    "location": "Main Library, Stacks", "matched_by": "Record number"}
        assert _copies(lib) == 1

        assert _load(lib, KOHA, dry_run=False)["create"] == 4
        river = _copy(lib, "R-0002")
        # Into the River's holding in the Stacks, whose call number it shares.
        assert river.holding_id == lib.holding.holding_id and river.call_number is None
        assert (river.copy_number, river.material_type_id, river.replacement_cost) == ("2", lib.book.material_type_id,
                                                                                      Decimal("24.95"))
        assert river.created_at == datetime(2019, 3, 4, tzinfo=ZONE)
        assert river.last_seen_at == datetime(2026, 11, 1, 10, 30, tzinfo=ZONE)
        assert river.status == "available" and not river.not_for_loan

        birds = _copy(lib, "B-0001")
        # The Reference inside Hill Branch: a new holding there, with the call number.
        assert birds.holding.location_id == lib.places.branch_ref.location_id
        assert birds.holding.bib_record_id == lib.records.birds.bib_record_id
        assert birds.holding.call_number == "QL684.V5" and birds.call_number is None
        assert birds.not_for_loan and birds.not_for_loan_on is None and birds.replacement_cost is None

        lost = _copy(lib, "B-0002")
        assert lost.holding.location_id == lib.places.ref.location_id
        assert lost.holding_id != birds.holding_id
        assert (lost.status, lost.withdrawn, lost.damaged, lost.replacement_cost) == ("lost", True, True,
                                                                                      Decimal("1250.00"))
        # 3003 is the second atlas's 001: found there before the first's 035.
        atlas = _copy(lib, "A-0001")
        assert atlas.holding.bib_record_id == lib.records.atlas2.bib_record_id
        assert atlas.holding.location_id is None and atlas.enumeration == "v.2 1999"

        again = _load(lib, KOHA, dry_run=False)
        assert (again["create"], again["skip"], again["new_holdings"]) == (0, 5, 0)
        assert _copies(lib) == 5


class TestPlainColumns:
    def test_every_identifier(self, lib):
        text = (
            "Barcode,ISBN,LCCN,OCLC number,Record,Location,Status,Call number,Loan type,Material type\n"
            'R-0003,9780306406157,,,,"Main Library, Stacks",,PS3500 .R5 c.3,Standard,book\n'
            "B-0003,,2009-8593,,,,,,,\n"
            "B-0004,,,(OCoLC)ocm00054321,,,in processing,,,\n"
            f"A-0002,,,,{lib.records.atlas1.bib_record_id},Hill Branch,Missing,,STD,\n"
        )
        got = _load(lib, text, dry_run=False)
        assert (got["create"], got["new_holdings"]) == (4, 2) and got["problems"] == []
        assert {m["key"]: m["copies"] for m in got["matched_by"]} == {"record_id": 1, "isbn": 1, "lccn": 1,
                                                                       "oclc_number": 1}
        river = _copy(lib, "R-0003")
        # The ISBN-13 form of the record's ISBN-10; a call number of its own.
        assert river.holding_id == lib.holding.holding_id and river.call_number == "PS3500 .R5 c.3"
        assert river.loan_type_id == lib.standard.loan_type_id and river.material_type_id == lib.book.material_type_id
        first, second = _copy(lib, "B-0003"), _copy(lib, "B-0004")
        # One new holding for the record with no location.
        assert first.holding_id == second.holding_id and first.holding.location_id is None
        assert second.status == "in_processing"
        atlas = _copy(lib, "A-0002")
        assert atlas.holding.bib_record_id == lib.records.atlas1.bib_record_id
        assert (atlas.holding.location_id, atlas.status) == (lib.places.branch.location_id, "missing")

    def test_an_identifier_none_has_goes_on_to_the_next(self, lib):
        got = _load(lib, "Record number;ISBN;Barcode\n9999;0306406152;R-0009\n", dry_run=False)
        assert got["matched_by"] == [{"key": "isbn", "label": "ISBN", "copies": 1}]
        assert _copy(lib, "R-0009").holding_id == lib.holding.holding_id
        # A record with no holding and no location given: a new holding.
        got = _load(lib, "Record number\tBarcode\n2002\tB-0009\n", dry_run=False)
        assert got["new_holdings"] == 1


class TestParts:
    def test_previewed_whole_loaded_in_parts(self, lib, monkeypatch):
        from app.services import library_copy_load

        monkeypatch.setattr(library_copy_load, "MAX_LOAD", 2)
        text = "Barcode,ISBN\nX-1,0306406152\nX-2,0306406152\nX-3,0306406152\n"
        assert _load(lib, text)["create"] == 3
        r = _post(lib.staff, lib, text.encode(), dry_run=False)
        assert r.status_code == 422 and "at most 2 rows" in _said(r)
        assert _copies(lib) == 1
        assert _load(lib, "Barcode,ISBN\nX-1,0306406152\nX-2,0306406152\n", dry_run=False)["create"] == 2
        # A part overlapping one loaded already adds only what isn't here.
        got = _load(lib, "Barcode,ISBN\nX-2,0306406152\nX-3,0306406152\n", dry_run=False)
        assert (got["create"], got["skip"]) == (1, 1) and _copies(lib) == 4


class TestProblems:
    def test_a_quotation_mark_never_closed(self, lib):
        import csv

        data = b'Barcode,ISBN\n"X-1\n' + b"x" * (csv.field_size_limit() + 10) + b"\n"
        r = _post(lib.staff, lib, data)
        assert r.status_code == 422
        assert _said(r) == (
            f"From line 2, a cell runs on for more than {csv.field_size_limit():,} characters: "
            "a quotation mark there is probably never closed."
        )

    def test_every_problem_by_line_and_nothing_loads(self, lib):
        rows = [
            ",vt-1001,,,,,,,,,",
            "X-1,vt-1001,,,,,,,,,",
            "x-1,vt-1001,,,,,,,,,",
            "X-2,,9781566199094,,,,,,,,",
            "X-3,9999,,,,,,,,,",
            "X-4,vt-1001,,Attic,,,,,,,",
            "X-5,vt-1001,,Reference,,,,,,,",
            "X-6,vt-1001,,,,DVD,,,,,",
            "X-7,vt-1001,,,,,checked out,,,,",
            "X-8,vt-1001,,,,,,maybe,,,",
            'X-9,vt-1001,,,,,,,"12,50",,',
            "X-10,vt-1001,,,,,,,,04/03/2019,",
            f"X-11,vt-1001,,,,,,,,,{'9' * 51}",
            "X-12,,,,,,,,,,",
            "X-13,vt-1001,,,,,,,,,,surplus",
        ]
        text = ("Barcode,Record number,ISBN,Location,Branch,Material type,Status,Withdrawn,Replacement cost,"
                "Added on,Copy number\n" + "\n".join(rows) + "\n")
        got = _load(lib, text)
        expected = [
            (2, "No barcode: every copy loaded needs one."),
            (4, "Barcode x-1 is on line 3 too."),
            (5, "2 records have ISBN 9781566199094"),
            (6, "No record in the library has Record number 9999."),
            (7, "No shelving location is called “Attic” (location)."),
            (8, "2 shelving locations are called “Reference”: name one by its path, as “Hill Branch, Reference”"),
            (9, "No material type is called “DVD”."),
            (10, "Status “checked out” isn't one a copy loads with"),
            (11, "Withdrawn “maybe” isn't yes or no."),
            (12, "Replacement cost “12,50” isn't an amount such as 24.95."),
            (13, "Added on “04/03/2019” isn't a date written YYYY-MM-DD."),
            (14, "Copy number is longer than 50 characters."),
            (15, "Nothing says which record this copy belongs to."),
            (16, "This line has more cells than the first line has columns."),
        ]
        problems = [(p["line"], p["message"]) for p in got["problems"]]
        assert len(problems) == len(expected) and got["problems_total"] == len(expected)
        for (line, message), (want_line, want) in zip(problems, expected, strict=True):
            assert line == want_line and message.startswith(want), (line, message)
        assert (got["rows"], got["create"]) == (15, 1)

        r = _post(lib.staff, lib, text.encode(), dry_run=False)
        assert r.status_code == 422 and "nothing was loaded" in _said(r)
        assert _copies(lib) == 1

    @pytest.mark.parametrize("data, said", [
        (b"ISBN,Location\n0306406152,STK\n", "No column is the barcode"),
        (b"Barcode,Location\nX-1,STK\n", "No column says which record"),
        (b"", "The file is empty"),
        (b"Barcode,itembarcode,ISBN\nX-1,X-1,0306406152\n", "Two columns are the barcode"),
        ("Barcode,ISBN\nÉ-1,0306406152\n".encode("latin-1"), "isn't UTF-8 text"),
    ])
    def test_files_refused(self, lib, data, said):
        r = _post(lib.staff, lib, data)
        assert r.status_code == 422 and said in _said(r)


class TestAccess:
    def test_takes_library_create(self, lib, client, db_session):
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view"])
        assert _post(AuthenticatedClient(client, token), lib, b"Barcode,ISBN\nX-1,0306406152\n").status_code == 403
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view", "library.create"])
        r = _post(AuthenticatedClient(client, token), lib, b"Barcode,ISBN\nX-1,0306406152\n")
        assert r.status_code == 200 and r.get_json()["create"] == 1
