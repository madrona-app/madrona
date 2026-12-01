"""The library's material types and loan types (routers/library_types.py),
and a copy's of each: its material type, its loan type, and a loan type for
now, which is how it lends until cleared.
"""
from __future__ import annotations

import json
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import AuthenticatedClient, enable_app


def _lib(org):
    return f"/api/organizations/{org.organization_id}/library"


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _detail(r) -> str:
    return json.dumps(r.get_json())


@pytest.fixture
def lib(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    rid = _send(client, "post", f"{_lib(org)}/records", {"title": "Typed copies"}).get_json()["bib_record_id"]
    hid = _send(client, "post", f"{_lib(org)}/records/{rid}/holdings", {}).get_json()["holding_id"]
    return NS(client=client, org=org, rid=rid, hid=hid, items=f"{_lib(org)}/records/{rid}/holdings/{hid}/items")


def _type(lib, kind, name, **body):
    r = _send(lib.client, "post", f"{_lib(lib.org)}/{kind}", {"name": name, **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


# ============================================================================
# The lists
# ============================================================================

@pytest.mark.parametrize("kind,key", [("material-types", "material_type_id"), ("loan-types", "loan_type_id")])
class TestLists:
    def test_add_list_change_and_order(self, lib, kind, key):
        base = f"{_lib(lib.org)}/{kind}"
        second = _type(lib, kind, "  Zeta ", code="Z", sort_order=1)
        first = _type(lib, kind, "Alpha", description="The first")
        assert (second["name"], second["code"], second["is_active"], second["item_count"]) == ("Zeta", "Z", True, 0)
        listed = lib.client.get(base).get_json()
        assert [t["name"] for t in listed["items"]] == ["Alpha", "Zeta"] and listed["total"] == 2
        r = _send(lib.client, "patch", f"{base}/{first[key]}", {"is_active": False, "code": " A "})
        assert (r.get_json()["is_active"], r.get_json()["code"], r.get_json()["name"]) == (False, "A", "Alpha")
        assert [t["name"] for t in lib.client.get(base).get_json()["items"]] == ["Zeta"]
        assert [t["name"] for t in lib.client.get(f"{base}?include_inactive=true").get_json()["items"]] == [
            "Alpha", "Zeta",
        ]
        assert lib.client.get(f"{base}/{first[key]}").get_json()["description"] == "The first"

    def test_names_and_codes_are_unique_whatever_their_case(self, lib, kind, key):
        base = f"{_lib(lib.org)}/{kind}"
        book = _type(lib, kind, "Book", code="BK")
        r = _send(lib.client, "post", base, {"name": "BOOK"})
        assert r.status_code == 409 and "already a" in _detail(r) and "called Book" in _detail(r)
        r = _send(lib.client, "post", base, {"name": "Volume", "code": "bk"})
        assert r.status_code == 409 and "already has the code BK" in _detail(r)
        other = _type(lib, kind, "Other")
        assert _send(lib.client, "patch", f"{base}/{other[key]}", {"name": "book"}).status_code == 409
        # Its own name, in another case, is no clash.
        r = _send(lib.client, "patch", f"{base}/{book[key]}", {"name": "BOOK"})
        assert r.status_code == 200 and r.get_json()["name"] == "BOOK"

    def test_validation(self, lib, kind, key):
        base = f"{_lib(lib.org)}/{kind}"
        assert _send(lib.client, "post", base, {"name": "  "}).status_code == 422
        assert _send(lib.client, "post", base, {"name": "x" * 101}).status_code == 422
        assert _send(lib.client, "post", base, {"name": "Ok", "colour": "red"}).status_code == 422
        made = _type(lib, kind, "Kept")
        assert _send(lib.client, "patch", f"{base}/{made[key]}", {"name": None}).status_code == 422
        assert lib.client.get(f"{base}/{uuid4()}").status_code == 404

    def test_another_librarys_type_is_not_found(self, lib, kind, key, db_session):
        from app.models import LibraryLoanType, LibraryMaterialType, Organization

        other = Organization(name="Elsewhere", slug=f"else-{uuid4().hex[:8]}", status="active", is_demo=False)
        db_session.add(other)
        db_session.flush()
        model = LibraryMaterialType if kind == "material-types" else LibraryLoanType
        theirs = model(organization_id=other.organization_id, name="Theirs")
        db_session.add(theirs)
        db_session.commit()
        url = f"{_lib(lib.org)}/{kind}/{getattr(theirs, key)}"
        assert lib.client.get(url).status_code == 404
        assert _send(lib.client, "patch", url, {"name": "Mine"}).status_code == 404
        assert lib.client.delete(url).status_code == 404
        assert "Theirs" not in _detail(lib.client.get(f"{_lib(lib.org)}/{kind}?include_inactive=true"))
        # A name another library uses is free here.
        _type(lib, kind, "Theirs")


# ============================================================================
# On copies
# ============================================================================

class TestCopies:
    def test_a_copy_has_a_material_type_a_loan_type_and_one_for_now(self, lib):
        cd = _type(lib, "material-types", "Audio CD")
        standard = _type(lib, "loan-types", "Standard loan")
        reserve = _type(lib, "loan-types", "Two-hour reserve")
        r = _send(lib.client, "post", lib.items, {
            "barcode": "T1", "material_type_id": cd["material_type_id"], "loan_type_id": standard["loan_type_id"],
        })
        assert r.status_code == 201, r.get_json()
        body = r.get_json()
        assert (body["material_type_name"], body["loan_type_name"], body["temporary_loan_type_id"],
                body["effective_loan_type_name"]) == ("Audio CD", "Standard loan", None, "Standard loan")

        url = f"{lib.items}/{body['item_id']}"
        body = _send(lib.client, "patch", url, {"temporary_loan_type_id": reserve["loan_type_id"]}).get_json()
        assert (body["loan_type_name"], body["temporary_loan_type_name"], body["effective_loan_type_name"]) == (
            "Standard loan", "Two-hour reserve", "Two-hour reserve",
        )
        # A partial update keeps them; clearing one goes back to the other.
        body = _send(lib.client, "patch", url, {"barcode": "T1b"}).get_json()
        assert (body["material_type_name"], body["effective_loan_type_name"]) == ("Audio CD", "Two-hour reserve")
        body = _send(lib.client, "patch", url, {"temporary_loan_type_id": None, "material_type_id": ""}).get_json()
        assert (body["material_type_id"], body["effective_loan_type_name"]) == (None, "Standard loan")

        (holding,) = lib.client.get(f"{_lib(lib.org)}/records/{lib.rid}").get_json()["holdings"]
        (item,) = holding["items"]
        assert (item["loan_type_name"], item["effective_loan_type_id"]) == ("Standard loan", standard["loan_type_id"])

    def test_only_this_librarys_types(self, lib, db_session):
        from app.models import LibraryLoanType, LibraryMaterialType, Organization

        other = Organization(name="Elsewhere", slug=f"else-{uuid4().hex[:8]}", status="active", is_demo=False)
        db_session.add(other)
        db_session.flush()
        material = LibraryMaterialType(organization_id=other.organization_id, name="Theirs")
        loan = LibraryLoanType(organization_id=other.organization_id, name="Theirs")
        db_session.add_all([material, loan])
        db_session.commit()
        for key, value, noun in (
            ("material_type_id", material.material_type_id, "Material type"),
            ("loan_type_id", loan.loan_type_id, "Loan type"),
            ("temporary_loan_type_id", loan.loan_type_id, "Loan type"),
            ("loan_type_id", uuid4(), "Loan type"),
        ):
            r = _send(lib.client, "post", lib.items, {key: str(value)})
            assert r.status_code == 400 and f"{noun} not found" in _detail(r), key
        assert _send(lib.client, "post", lib.items, {"material_type_id": "nope"}).status_code in (400, 422)

    def test_a_type_copies_have_cannot_be_deleted(self, lib):
        book = _type(lib, "material-types", "Book")
        short = _type(lib, "loan-types", "Short loan")
        item = _send(lib.client, "post", lib.items, {
            "material_type_id": book["material_type_id"],
            "loan_type_id": short["loan_type_id"], "temporary_loan_type_id": short["loan_type_id"],
        }).get_json()
        book_url = f"{_lib(lib.org)}/material-types/{book['material_type_id']}"
        short_url = f"{_lib(lib.org)}/loan-types/{short['loan_type_id']}"
        assert lib.client.get(book_url).get_json()["item_count"] == 1
        assert lib.client.get(short_url).get_json()["item_count"] == 1  # once, though it is both
        r = lib.client.delete(book_url)
        assert r.status_code == 409
        assert "Book cannot be deleted: 1 copy has it. Give them another material type first" in _detail(r)
        r = lib.client.delete(short_url)
        assert r.status_code == 409 and "1 copy has it" in _detail(r)

        _send(lib.client, "patch", f"{lib.items}/{item['item_id']}", {"temporary_loan_type_id": None})
        assert lib.client.delete(short_url).status_code == 409  # still its own
        _send(lib.client, "patch", f"{lib.items}/{item['item_id']}", {"loan_type_id": None, "material_type_id": None})
        assert lib.client.delete(short_url).status_code == 200
        assert lib.client.delete(book_url).status_code == 200
        assert lib.client.get(book_url).status_code == 404

    def test_the_history_names_the_types(self, lib, db_session):
        from tests.test_entity_audit_child_rows import _diffs, _events

        cd = _type(lib, "material-types", "Audio CD")
        reserve = _type(lib, "loan-types", "Reserve")
        item = _send(lib.client, "post", lib.items, {"barcode": "H1"}).get_json()
        _send(lib.client, "patch", f"{lib.items}/{item['item_id']}", {
            "material_type_id": cd["material_type_id"], "temporary_loan_type_id": reserve["loan_type_id"],
        })
        (update,) = _events(db_session, lib.org.organization_id, "bib_record", lib.rid, "link_updated", "bib_item")
        assert _diffs(update) == {"material_type_id": (None, "Audio CD"), "temporary_loan_type_id": (None, "Reserve")}
        (added,) = _events(db_session, lib.org.organization_id, "library_material_type", cd["material_type_id"],
                           "created")
        assert _diffs(added)["name"] == (None, "Audio CD")


# ============================================================================
# The database
# ============================================================================

class TestDatabase:
    def test_names_are_unique_whatever_their_case(self, lib, db_session):
        from app.models import LibraryMaterialType

        db_session.add(LibraryMaterialType(organization_id=lib.org.organization_id, name="Map"))
        db_session.flush()
        db_session.add(LibraryMaterialType(organization_id=lib.org.organization_id, name="MAP"))
        with pytest.raises(IntegrityError):
            db_session.flush()
        db_session.rollback()

    def test_a_type_in_use_cannot_be_deleted_and_an_organization_takes_both(self, db_session):
        from app.models import BibHolding, BibItem, BibRecord, LibraryLoanType, Organization

        org = Organization(name="Short-lived", slug=f"gone-{uuid4().hex[:8]}", status="active", is_demo=False)
        db_session.add(org)
        db_session.flush()
        oid = org.organization_id
        loan = LibraryLoanType(organization_id=oid, name="Standard")
        record = BibRecord(organization_id=oid, title="Lent")
        db_session.add_all([loan, record])
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
        db_session.add(holding)
        db_session.flush()
        db_session.add(BibItem(organization_id=oid, holding_id=holding.holding_id, loan_type_id=loan.loan_type_id))
        db_session.flush()

        nested = db_session.begin_nested()
        with pytest.raises(IntegrityError):
            db_session.execute(LibraryLoanType.__table__.delete().where(LibraryLoanType.loan_type_id == loan.loan_type_id))
        nested.rollback()

        db_session.expunge_all()
        db_session.execute(Organization.__table__.delete().where(Organization.organization_id == oid))
        db_session.flush()
        assert db_session.query(LibraryLoanType).filter(LibraryLoanType.organization_id == oid).count() == 0
        assert db_session.query(BibItem).filter(BibItem.organization_id == oid).count() == 0


# ============================================================================
# The public catalog, permissions and the app
# ============================================================================

def test_the_public_record_says_what_each_copy_is(client, db_session):
    from app.models import BibItem, LibraryLoanType, LibraryMaterialType
    from tests.test_discover_library import _api, _seed

    s = _seed(db_session)
    braille = LibraryMaterialType(organization_id=s.org.organization_id, name="Braille volume")
    loan = LibraryLoanType(organization_id=s.org.organization_id, name="SECRET-LOAN-TYPE")
    db_session.add_all([braille, loan])
    db_session.flush()
    item = db_session.query(BibItem).filter(
        BibItem.organization_id == s.org.organization_id, BibItem.barcode == "BARCODE-1",
    ).one()
    item.material_type_id, item.loan_type_id = braille.material_type_id, loan.loan_type_id
    db_session.commit()
    body = client.get(f"{_api(s.slug)}/records/{s.rec.bib_record_id}").get_json()
    assert [i["material_type"] for i in body["holdings"][0]["items"]] == ["Braille volume", None]
    assert "SECRET-LOAN-TYPE" not in json.dumps(body)  # loan types are for circulation, not shown yet


def test_view_only_can_read_the_lists_but_not_change_them(auth_setup, client, db_session):
    from tests.test_api_library_authorities import TestPermissionsAndAppGate

    admin, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    made = _send(admin, "post", f"{_lib(org)}/loan-types", {"name": "Standard"}).get_json()
    viewer = AuthenticatedClient(client, TestPermissionsAndAppGate()._member(db_session, org, ["library.view"]))
    for kind in ("material-types", "loan-types"):
        assert viewer.get(f"{_lib(org)}/{kind}").status_code == 200
        assert _send(viewer, "post", f"{_lib(org)}/{kind}", {"name": "x"}).status_code == 403
    url = f"{_lib(org)}/loan-types/{made['loan_type_id']}"
    assert _send(viewer, "patch", url, {"name": "x"}).status_code == 403
    assert viewer.delete(url).status_code == 403


def test_the_app_must_be_on(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library", enabled=False)
    db_session.commit()
    for kind in ("material-types", "loan-types"):
        r = client.get(f"{_lib(org)}/{kind}")
        assert r.status_code == 403 and "app_not_enabled" in _detail(r), kind
