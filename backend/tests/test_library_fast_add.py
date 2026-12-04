"""Fast add at the loan desk (services/library_fast_add.py,
routers/library_fast_add.py).

Invariants under test:
  * a barcode no copy has gets a brief record (title, and if given author,
    kind, call number, location and types), its holding and the copy,
    available; hidden from the public catalog and waiting to be catalogued;
  * the copy can be lent at once, as any copy;
  * a barcode a copy has, no title, another library's location or type are
    refused, and nothing is made;
  * the waiting list, oldest first, with barcodes and who added each; a
    record's own edit clears the flag and shows it in the catalog;
  * making one takes library.create; the list, library.view.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions


@pytest.fixture
def lib(auth_setup, db_session):
    """The Stacks; Book material and Standard loan types; a policy that
    lends everything for three weeks; Ada, a patron; one copy, OLD-1."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryCirculationRule, LibraryLoanPolicy, LibraryLoanType,
        LibraryMaterialType, LibraryPatron, ShelvingLocation,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    stacks = ShelvingLocation(organization_id=oid, name="Stacks")
    book = LibraryMaterialType(organization_id=oid, name="Book")
    standard = LibraryLoanType(organization_id=oid, name="Standard")
    policy = LibraryLoanPolicy(organization_id=oid, name="Three weeks", loan_period=3, loan_period_unit="weeks")
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1")
    db_session.add_all([stacks, book, standard, policy, ada])
    db_session.flush()
    db_session.add(LibraryCirculationRule(organization_id=oid, loan_policy_id=policy.loan_policy_id))
    record = BibRecord(organization_id=oid, title="Already here")
    db_session.add(record)
    db_session.flush()
    holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
    db_session.add(holding)
    db_session.flush()
    db_session.add(BibItem(organization_id=oid, holding_id=holding.holding_id, barcode="OLD-1"))
    db_session.commit()
    return NS(client=staff, org=org, db=db_session, stacks=stacks, book=book, standard=standard,
              base=f"/api/organizations/{oid}/library")


def _add(lib, status=201, client=None, **body):
    r = (client or lib.client).post(f"{lib.base}/fast-add", json={"barcode": "NEW-1", "title": "A gift", **body})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _said(body) -> str:
    return body.get("detail") or body.get("error", {}).get("message", "")


class TestAdding:
    def test_a_brief_record_its_holding_and_the_copy(self, lib):
        from app.models import BibHolding, BibItem, BibRecord

        got = _add(lib, barcode=" NEW-1 ", title=" A gift ", author="Ann Writer", call_number="QA76 .G5",
                   record_type="large_print", location_id=str(lib.stacks.location_id),
                   material_type_id=str(lib.book.material_type_id), loan_type_id=str(lib.standard.loan_type_id))
        assert (got["barcode"], got["title"]) == ("NEW-1", "A gift")
        record = lib.db.get(BibRecord, got["bib_record_id"])
        assert (record.title, record.statement_of_responsibility, record.record_type) == (
            "A gift", "Ann Writer", "large_print")
        assert (record.suppressed, record.needs_cataloging) == (True, True)
        assert record.created_by_id is not None
        holding = lib.db.get(BibHolding, got["holding_id"])
        assert (holding.location_id, holding.call_number) == (lib.stacks.location_id, "QA76 .G5")
        item = lib.db.get(BibItem, got["item_id"])
        assert (item.barcode, item.status, item.material_type_id, item.loan_type_id) == (
            "NEW-1", "available", lib.book.material_type_id, lib.standard.loan_type_id)
        # The staff catalog shows the flag.
        shown = lib.client.get(f"{lib.base}/records/{got['bib_record_id']}").get_json()
        assert (shown["needs_cataloging"], shown["suppressed"]) == (True, True)

    def test_lent_at_once(self, lib):
        _add(lib)
        r = lib.client.post(f"{lib.base}/loans", json={"card_number": "P-1", "barcode": "NEW-1"})
        assert r.status_code == 201, r.get_json()

    @pytest.mark.parametrize("body, status, said", [
        ({"barcode": "OLD-1"}, 422, "A copy already has the barcode OLD-1."),
        ({"title": "   "}, 422, "Give the title"),
        ({"barcode": "   "}, 422, "Scan the copy's barcode."),
        ({"location_id": "nope"}, 422, "shelving location isn't this library's"),
        ({"record_type": "scroll"}, 422, None),
    ])
    def test_refused(self, lib, body, status, said):
        from app.models import BibRecord

        before = lib.db.query(BibRecord).count()
        r = lib.client.post(f"{lib.base}/fast-add", json={"barcode": "NEW-1", "title": "A gift", **body})
        assert r.status_code == status, r.get_json()
        if said:
            assert said in _said(r.get_json())
        assert lib.db.query(BibRecord).count() == before

    def test_another_librarys_location_and_type(self, lib, db_session):
        from app.models import LibraryMaterialType, Organization, ShelvingLocation

        other = Organization(name="Other", slug=f"other-{lib.org.organization_id.hex[:6]}", status="active",
                             is_demo=False)
        db_session.add(other)
        db_session.flush()
        theirs = ShelvingLocation(organization_id=other.organization_id, name="Theirs")
        their_type = LibraryMaterialType(organization_id=other.organization_id, name="Theirs")
        db_session.add_all([theirs, their_type])
        db_session.commit()
        for body, said in (({"location_id": str(theirs.location_id)}, "shelving location isn't"),
                           ({"material_type_id": str(their_type.material_type_id)}, "material type isn't")):
            r = lib.client.post(f"{lib.base}/fast-add", json={"barcode": "NEW-1", "title": "A gift", **body})
            assert r.status_code == 422 and said in _said(r.get_json())


class TestToCatalog:
    def test_the_waiting_list_then_catalogued(self, lib):
        from app.models import BibRecord

        first = _add(lib, barcode="NEW-1", title="First gift")
        second = _add(lib, barcode="NEW-2", title="Second gift", author="B. Author")
        lib.db.query(BibRecord).filter_by(bib_record_id=first["bib_record_id"]).update(
            {"created_at": datetime.now(timezone.utc) - timedelta(days=2)})
        lib.db.commit()
        listed = lib.client.get(f"{lib.base}/to-catalog").get_json()
        assert listed["total"] == 2
        assert [(i["title"], i["barcodes"]) for i in listed["items"]] == [
            ("First gift", ["NEW-1"]), ("Second gift", ["NEW-2"])]
        assert listed["items"][1]["statement_of_responsibility"] == "B. Author" and listed["items"][0]["created_by"]

        # Catalogued, and shown in the public catalog: the record's own edit.
        r = lib.client.patch(f"{lib.base}/records/{second['bib_record_id']}",
                             json={"needs_cataloging": False, "suppressed": False, "publisher": "Example Press"})
        assert r.status_code == 200, r.get_json()
        assert (r.get_json()["needs_cataloging"], r.get_json()["suppressed"]) == (False, False)
        listed = lib.client.get(f"{lib.base}/to-catalog").get_json()
        assert [i["title"] for i in listed["items"]] == ["First gift"] and listed["total"] == 1

    def test_records_made_otherwise_dont_wait(self, lib):
        r = lib.client.post(f"{lib.base}/records", json={"title": "Catalogued properly"})
        assert r.status_code == 201, r.get_json()
        assert r.get_json()["needs_cataloging"] is False
        assert lib.client.get(f"{lib.base}/to-catalog").get_json() == {"items": [], "total": 0}


class TestAccess:
    def test_permissions(self, lib, client, db_session):
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view", "library.circulation.view"])
        desk = AuthenticatedClient(client, token)
        assert desk.post(f"{lib.base}/fast-add", json={"barcode": "N", "title": "T"}).status_code == 403
        assert desk.get(f"{lib.base}/to-catalog").status_code == 200
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view", "library.create"])
        creator = AuthenticatedClient(client, token)
        assert creator.post(f"{lib.base}/fast-add", json={"barcode": "N", "title": "T"}).status_code == 201
        enable_app(db_session, lib.org.organization_id, "library", enabled=False)
        db_session.commit()
        assert lib.client.get(f"{lib.base}/to-catalog").status_code == 403
