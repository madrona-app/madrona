"""Batch edits of copies (services/library_batch.py, routers/library_batch.py,
services/library_copy_changes.py).

Invariants under test:
  * the copies: by barcode in the order given (unknown ones named), or by
    location (and those inside it, where each is now), call numbers,
    material type and status, in shelf order;
  * a preview says copy by copy what would change, as staff read it, and
    changes nothing; applying changes every copy it can, records who and
    when, and leaves alone a copy already as asked;
  * the rules of a copy's own edit hold: a copy on loan keeps its status
    and isn't withdrawn, a copy declared lost stays lost, a status set by
    circulation can't be set by hand; a flag set is dated today with its
    reason, a flag cleared loses both; refused copies stay as they were
    while the rest change;
  * a note can be added to each copy, private or not as its kind says;
  * locations and types must be this library's; nothing chosen, nothing
    to change, are refused;
  * a copy's own edit still refuses as it did; library.edit only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions


@pytest.fixture
def lib(auth_setup, db_session):
    """Stacks (with Oversize inside it) and the Reading Room; Book and DVD
    material types; Standard and Reserve loan types. Copies, all Books:
    A1 QA76.73 .P98 and A2 QA76.9 .D3 in the Stacks, A4 QB1 .C1 in
    Oversize, R1 G1253 .C3 in the Reading Room (a DVD), L1 on loan to Ada,
    X1 declared lost on a loan, N1 not for loan ("Reference")."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryLoan, LibraryLoanType, LibraryMaterialType, LibraryPatron,
        ShelvingLocation,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    stacks = ShelvingLocation(organization_id=oid, name="Stacks")
    room = ShelvingLocation(organization_id=oid, name="Reading Room")
    book = LibraryMaterialType(organization_id=oid, name="Book")
    dvd = LibraryMaterialType(organization_id=oid, name="DVD")
    standard = LibraryLoanType(organization_id=oid, name="Standard")
    reserve = LibraryLoanType(organization_id=oid, name="Reserve")
    db_session.add_all([stacks, room, book, dvd, standard, reserve])
    db_session.flush()
    oversize = ShelvingLocation(organization_id=oid, name="Oversize", parent_id=stacks.location_id)
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1")
    db_session.add_all([oversize, ada])
    db_session.flush()

    def copy(barcode, title, call_number, location, **extra):
        record = BibRecord(organization_id=oid, title=title)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id,
                             location_id=location.location_id, call_number=call_number)
        db_session.add(holding)
        db_session.flush()
        item = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=barcode,
                       material_type_id=extra.pop("material_type_id", book.material_type_id), **extra)
        db_session.add(item)
        db_session.flush()
        return item

    copies = NS(
        a1=copy("A1", "Programming Python", "QA76.73 .P98", stacks),
        a2=copy("A2", "Data structures", "QA76.9 .D3", stacks),
        a4=copy("A4", "Atlas", "QB1 .C1", oversize),
        r1=copy("R1", "Atlas of the Catskills", "G1253 .C3", room, material_type_id=dvd.material_type_id),
        l1=copy("L1", "On loan", "QA77 .L1", stacks, status="checked_out"),
        x1=copy("X1", "Lost one", "QA78 .X1", stacks, status="lost"),
        n1=copy("N1", "Reference one", "QA79 .N1", stacks, not_for_loan=True, not_for_loan_reason="Reference"),
    )
    now = datetime.now(timezone.utc)
    db_session.add_all([
        LibraryLoan(organization_id=oid, patron_id=ada.patron_id, item_id=copies.l1.item_id,
                    loaned_at=now - timedelta(days=3), due_at=now + timedelta(days=18)),
        LibraryLoan(organization_id=oid, patron_id=ada.patron_id, item_id=copies.x1.item_id,
                    loaned_at=now - timedelta(days=90), due_at=now - timedelta(days=60),
                    returned_at=now - timedelta(days=10), lost_at=now - timedelta(days=10)),
    ])
    db_session.commit()
    return NS(client=staff, org=org, db=db_session, stacks=stacks, room=room, oversize=oversize, book=book, dvd=dvd,
              standard=standard, reserve=reserve, copies=copies,
              url=f"/api/organizations/{oid}/library/items/batch")


def _batch(lib, select, changes, *, apply=False, status=200, client=None):
    r = (client or lib.client).post(lib.url, json={"select": select, "changes": changes, "apply": apply})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _said(body) -> str:
    return body.get("detail") or body.get("error", {}).get("message", "")


def _item(lib, key):
    from app.models import BibItem

    lib.db.expire_all()
    return lib.db.get(BibItem, getattr(lib.copies, key).item_id)


def _by_barcode(result) -> dict:
    return {c["barcode"]: c for c in result["copies"]}


class TestChoosing:
    def test_by_barcode_in_the_order_given(self, lib):
        got = _batch(lib, {"barcodes": ["R1", " A1 ", "A1", "A2"]}, {"loan_type_id": str(lib.reserve.loan_type_id)})
        assert [c["barcode"] for c in got["copies"]] == ["R1", "A1", "A2"]
        r = lib.client.post(lib.url, json={"select": {"barcodes": ["A1", "NOPE"]}, "changes": {"status": "missing"}})
        assert r.status_code == 422 and _said(r.get_json()) == "No copy has this barcode: NOPE."

    def test_by_location_call_numbers_type_and_status_in_shelf_order(self, lib):
        changes = {"status": "in_processing"}
        everything = _batch(lib, {"location_id": str(lib.stacks.location_id)}, changes)
        assert [c["barcode"] for c in everything["copies"]] == ["A1", "A2", "L1", "X1", "N1", "A4"]
        some = _batch(lib, {"location_id": str(lib.stacks.location_id), "call_number_from": "QA76",
                            "call_number_to": "QA77", "status": "available"}, changes)
        assert [c["barcode"] for c in some["copies"]] == ["A1", "A2"]
        dvds = _batch(lib, {"material_type_id": str(lib.dvd.material_type_id)}, changes)
        assert [c["barcode"] for c in dvds["copies"]] == ["R1"]

    @pytest.mark.parametrize("select, changes, said", [
        ({}, {"status": "missing"}, "Choose the copies"),
        ({"barcodes": ["  "]}, {"status": "missing"}, "at least one barcode"),
        ({"barcodes": ["A1"]}, {}, "Choose what to change."),
        ({"barcodes": ["A1"]}, {"status": None}, "Choose a status."),
        ({"barcodes": ["A1"]}, {"status": "checked_out"}, "set by circulation"),
        ({"barcodes": ["A1"]}, {"location_id": "nope"}, "shelving location isn't this library's"),
        ({"location_id": "nope"}, {"status": "missing"}, "shelving location isn't this library's"),
        ({"barcodes": ["A1"]}, {"note": {"note_type": "gossip", "text": "x"}}, "A copy note is about"),
        ({"barcodes": ["A1"]}, {"note": {"note_type": "action", "text": "   "}}, "Write the note."),
        ({"location_id": "STACKS", "call_number_from": "QB", "call_number_to": "QA"}, {"status": "missing"}, None),
        ({"status": "paged"}, {"status": "missing"}, "No copies are chosen."),
    ])
    def test_refused(self, lib, select, changes, said):
        if select.get("location_id") == "STACKS":
            select = {**select, "location_id": str(lib.stacks.location_id)}
            said = "QB files after QA"
        r = lib.client.post(lib.url, json={"select": select, "changes": changes})
        assert r.status_code == 422 and said in _said(r.get_json()), r.get_json()

    def test_another_librarys_location_and_types(self, lib, db_session):
        from app.models import LibraryLoanType, Organization, ShelvingLocation

        other = Organization(name="Other", slug=f"other-{lib.org.organization_id.hex[:6]}", status="active",
                             is_demo=False)
        db_session.add(other)
        db_session.flush()
        theirs = ShelvingLocation(organization_id=other.organization_id, name="Theirs")
        their_type = LibraryLoanType(organization_id=other.organization_id, name="Theirs")
        db_session.add_all([theirs, their_type])
        db_session.commit()
        for changes, said in (({"location_id": str(theirs.location_id)}, "shelving location isn't"),
                              ({"loan_type_id": str(their_type.loan_type_id)}, "loan type isn't")):
            r = lib.client.post(lib.url, json={"select": {"barcodes": ["A1"]}, "changes": changes})
            assert r.status_code == 422 and said in _said(r.get_json())


class TestChanging:
    def test_preview_changes_nothing_then_apply_does(self, lib):
        select = {"barcodes": ["A1", "A4", "R1", "L1", "X1"]}
        changes = {"location_id": str(lib.room.location_id), "status": "missing"}
        before = _batch(lib, select, changes)
        copies = _by_barcode(before)
        assert copies["A1"]["changes"] == [
            {"field": "Location", "before": "As its holding (Stacks)", "after": "Reading Room"},
            {"field": "Status", "before": "Available", "after": "Missing"},
        ]
        assert copies["A4"]["changes"][0]["before"] == "As its holding (Stacks, Oversize)"
        assert "on loan" in copies["L1"]["refused"] and copies["L1"]["changes"] == []
        assert "declared lost" in copies["X1"]["refused"]
        assert (before["total"], before["changed"], before["refused"], before["unchanged"], before["applied"]) == (
            5, 3, 2, 0, False)
        assert _item(lib, "a1").status == "available" and _item(lib, "a1").location_id is None

        done = _batch(lib, select, changes, apply=True)
        assert (done["changed"], done["refused"], done["applied"]) == (3, 2, True)
        a1 = _item(lib, "a1")
        assert (a1.status, a1.location_id) == ("missing", lib.room.location_id)
        assert a1.updated_by_id is not None and a1.status_changed_at > datetime.now(timezone.utc) - timedelta(minutes=1)
        # Refused copies are as they were.
        assert (_item(lib, "l1").status, _item(lib, "l1").location_id) == ("checked_out", None)
        assert _item(lib, "x1").status == "lost"
        # Again: nothing left to change.
        again = _batch(lib, {"barcodes": ["A1", "A4", "R1"]}, changes)
        assert (again["changed"], again["unchanged"]) == (0, 3)
        assert all(c["changes"] == [] for c in again["copies"])

    def test_flags_dated_with_reasons_and_cleared(self, lib):
        from app.services import library_time

        today = library_time.today(lib.db, lib.org.organization_id)
        got = _batch(lib, {"barcodes": ["A1", "N1", "L1"]},
                     {"withdrawn": {"set": True, "reason": "Worn out"}, "not_for_loan": {"set": False}}, apply=True)
        copies = _by_barcode(got)
        assert copies["A1"]["changes"] == [{"field": "Withdrawn", "before": "No", "after": "Yes"},
                                           {"field": "Withdrawn: reason", "before": "None", "after": "Worn out"}]
        assert copies["N1"]["changes"] == [
            {"field": "Withdrawn", "before": "No", "after": "Yes"},
            {"field": "Not for loan", "before": "Yes", "after": "No"},
            {"field": "Withdrawn: reason", "before": "None", "after": "Worn out"},
        ]
        assert "on loan" in copies["L1"]["refused"]
        a1, n1, l1 = _item(lib, "a1"), _item(lib, "n1"), _item(lib, "l1")
        assert (a1.withdrawn, a1.withdrawn_on, a1.withdrawn_reason) == (True, today, "Worn out")
        assert (n1.not_for_loan, n1.not_for_loan_on, n1.not_for_loan_reason) == (False, None, None)
        assert (n1.withdrawn, l1.withdrawn) == (True, False)

    def test_types_and_clearing_a_temporary_location(self, lib):
        _batch(lib, {"barcodes": ["A1"]}, {"temporary_location_id": str(lib.room.location_id),
                                           "temporary_loan_type_id": str(lib.reserve.loan_type_id)}, apply=True)
        assert _item(lib, "a1").temporary_location_id == lib.room.location_id
        got = _batch(lib, {"barcodes": ["A1", "A2"]}, {"temporary_location_id": None, "temporary_loan_type_id": None,
                                                       "material_type_id": str(lib.dvd.material_type_id)}, apply=True)
        copies = _by_barcode(got)
        assert {"field": "Temporary location", "before": "Reading Room", "after": "None"} in copies["A1"]["changes"]
        assert {"field": "Temporary loan type", "before": "Reserve", "after": "None"} in copies["A1"]["changes"]
        assert copies["A2"]["changes"] == [{"field": "Material type", "before": "Book", "after": "DVD"}]
        a1 = _item(lib, "a1")
        assert (a1.temporary_location_id, a1.temporary_loan_type_id, a1.material_type_id) == (
            None, None, lib.dvd.material_type_id)

    def test_a_note_on_each(self, lib):
        from app.models import BibCopyNote

        got = _batch(lib, {"barcodes": ["A1", "A2", "L1"]},
                     {"note": {"note_type": "action", "text": " Rebound 2026 "}}, apply=True)
        assert (got["changed"], got["refused"]) == (3, 0)
        assert all(c["note_added"] for c in got["copies"])
        notes = lib.db.query(BibCopyNote).filter_by(organization_id=lib.org.organization_id).all()
        assert sorted((n.item_id, n.text, n.is_private) for n in notes) == sorted(
            (getattr(lib.copies, k).item_id, "Rebound 2026", True) for k in ("a1", "a2", "l1"))
        _batch(lib, {"barcodes": ["A1"]}, {"note": {"note_type": "provenance", "text": "Gift"}}, apply=True)
        assert lib.db.query(BibCopyNote).filter_by(text="Gift").one().is_private is False

    def test_recorded_in_the_records_history(self, lib):
        _batch(lib, {"barcodes": ["A1"]}, {"status": "missing"}, apply=True)
        record_id = _item(lib, "a1").holding.bib_record_id
        r = lib.client.get(f"/api/organizations/{lib.org.organization_id}/entity-history/bib_record/{record_id}")
        assert r.status_code == 200, r.get_json()
        text = str(r.get_json())
        assert "missing" in text and "status" in text, text[:800]


class TestCopysOwnEdit:
    def test_still_refused_as_it_was(self, lib):
        l1 = lib.copies.l1
        url = (f"/api/organizations/{lib.org.organization_id}/library/records/{l1.holding.bib_record_id}"
               f"/holdings/{l1.holding_id}/items/{l1.item_id}")
        r = lib.client.patch(url, json={"status": "missing"})
        assert r.status_code == 409 and _said(r.get_json()) == (
            "This copy is on loan, so its status is checked out; check it in first")
        x1 = lib.copies.x1
        url = (f"/api/organizations/{lib.org.organization_id}/library/records/{x1.holding.bib_record_id}"
               f"/holdings/{x1.holding_id}/items/{x1.item_id}")
        r = lib.client.patch(url, json={"status": "available"})
        assert r.status_code == 409 and "declared lost on a loan" in _said(r.get_json())


class TestAccess:
    def test_library_edit_only(self, lib, client, db_session):
        for keys, status in ((["library.view"], 403), (["library.view", "library.edit"], 200)):
            token, _ = _Permissions()._member(db_session, lib.org, keys)
            r = AuthenticatedClient(client, token).post(
                lib.url, json={"select": {"barcodes": ["A1"]}, "changes": {"status": "missing"}})
            assert r.status_code == status
        enable_app(db_session, lib.org.organization_id, "library", enabled=False)
        db_session.commit()
        assert lib.client.post(lib.url, json={"select": {"barcodes": ["A1"]},
                                              "changes": {"status": "missing"}}).status_code == 403
