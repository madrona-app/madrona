"""Library patrons (routers/library_patrons.py) and patron categories
(routers/library_types.py): registering the people who use the library, with
their own permissions, a history that keeps no personal details, and
registrations that end and are renewed by their category's period.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.services.library_patrons import add_months, renewed_until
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
    return NS(
        client=client, org=org,
        patrons=f"{_lib(org)}/patrons", categories=f"{_lib(org)}/patron-categories",
    )


def _category(lib, name, **body):
    r = _send(lib.client, "post", lib.categories, {"name": name, **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _patron(lib, family_name, **body):
    r = _send(lib.client, "post", lib.patrons, {"family_name": family_name, **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _other_org(db_session):
    from app.models import Organization

    other = Organization(name="Elsewhere", slug=f"else-{uuid4().hex[:8]}", status="active", is_demo=False)
    db_session.add(other)
    db_session.flush()
    return other


# ============================================================================
# Registration periods
# ============================================================================

class TestPeriods:
    def test_months_end_on_the_same_day_or_the_last_of_a_short_month(self):
        assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
        assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
        assert add_months(date(2026, 11, 30), 14) == date(2028, 1, 30)
        assert add_months(date(2026, 3, 15), 12) == date(2027, 3, 15)

    def test_renewal_counts_from_the_end_date_or_from_today_once_it_has_passed(self):
        today = date(2026, 12, 1)
        running = NS(expires_on=date(2027, 1, 10))
        assert renewed_until(running, 12, today) == date(2028, 1, 10)
        last_day = NS(expires_on=today)
        assert renewed_until(last_day, 6, today) == date(2027, 6, 1)
        lapsed = NS(expires_on=date(2025, 5, 5))
        assert renewed_until(lapsed, 6, today) == date(2027, 6, 1)


# ============================================================================
# Patron categories
# ============================================================================

class TestCategories:
    def test_add_list_change_and_count_patrons(self, lib):
        staff = _category(lib, "Staff", sort_order=1)
        visiting = _category(lib, " Visiting researcher ", code="VR", registration_months=12)
        assert (visiting["name"], visiting["code"], visiting["registration_months"], visiting["patron_count"]) == (
            "Visiting researcher", "VR", 12, 0,
        )
        assert "item_count" not in visiting
        _patron(lib, "Okafor", category_id=visiting["patron_category_id"])
        listed = lib.client.get(lib.categories).get_json()
        assert [(c["name"], c["patron_count"], c["registration_months"]) for c in listed["items"]] == [
            ("Visiting researcher", 1, 12), ("Staff", 0, None),
        ]
        url = f"{lib.categories}/{visiting['patron_category_id']}"
        r = _send(lib.client, "patch", url, {"registration_months": None, "is_active": False})
        assert (r.get_json()["registration_months"], r.get_json()["is_active"]) == (None, False)
        assert [c["name"] for c in lib.client.get(lib.categories).get_json()["items"]] == ["Staff"]
        assert lib.client.get(f"{lib.categories}/{staff['patron_category_id']}").get_json()["name"] == "Staff"

    def test_names_codes_and_periods_are_checked(self, lib):
        _category(lib, "Student", code="ST")
        r = _send(lib.client, "post", lib.categories, {"name": "STUDENT"})
        assert r.status_code == 409 and "already a patron category called Student" in _detail(r)
        r = _send(lib.client, "post", lib.categories, {"name": "Pupil", "code": "st"})
        assert r.status_code == 409 and "already has the code ST" in _detail(r)
        for months in (0, 1201, "a year"):
            assert _send(lib.client, "post", lib.categories, {"name": "X", "registration_months": months}).status_code == 422

    def test_a_category_patrons_have_cannot_be_deleted(self, lib):
        category = _category(lib, "Reader by post")
        patron = _patron(lib, "Mendes", category_id=category["patron_category_id"])
        url = f"{lib.categories}/{category['patron_category_id']}"
        r = lib.client.delete(url)
        assert r.status_code == 409
        assert (
            "Reader by post cannot be deleted: 1 patron has it. Give them another patron category first"
            in _detail(r)
        )
        _send(lib.client, "patch", f"{lib.patrons}/{patron['patron_id']}", {"category_id": None})
        assert lib.client.delete(url).status_code == 200
        assert lib.client.get(url).status_code == 404


# ============================================================================
# Patrons
# ============================================================================

class TestRegistering:
    def test_register_with_the_categorys_period_unless_told_otherwise(self, lib):
        year = _category(lib, "Visiting researcher", registration_months=12)
        cid = year["patron_category_id"]
        today = date.today()

        jane = _patron(
            lib, " Smith ", given_names="Jane", card_number="R-0001", email="jane@example.org",
            category_id=cid, affiliation="University of Somewhere", research_topic="Ship plans",
            identity_checked_on=today.isoformat(), rules_accepted_on=today.isoformat(),
        )
        assert (jane["family_name"], jane["display_name"], jane["category_name"], jane["status"]) == (
            "Smith", "Smith, Jane", "Visiting researcher", "current",
        )
        assert jane["registered_on"] == today.isoformat()
        assert jane["expires_on"] == add_months(today, 12).isoformat()
        assert jane["category_registration_months"] == 12
        assert (jane["identity_checked_on"], jane["rules_accepted_on"]) == (today.isoformat(), today.isoformat())

        # An end date given wins; no end date given as empty means it does not end.
        fixed = _patron(lib, "Fixed", category_id=cid, registered_on="2026-01-10", expires_on="2026-03-01")
        assert (fixed["registered_on"], fixed["expires_on"]) == ("2026-01-10", "2026-03-01")
        assert fixed["status"] == ("expired" if today > date(2026, 3, 1) else "current")
        endless = _patron(lib, "Endless", category_id=cid, expires_on=None)
        assert endless["expires_on"] is None
        backdated = _patron(lib, "Backdated", category_id=cid, registered_on="2025-02-01")
        assert backdated["expires_on"] == "2026-02-01"
        # No category, or one without a period: no end date.
        assert _patron(lib, "Loose")["expires_on"] is None

    def test_validation(self, lib):
        for body, said in (
            ({"family_name": "  "}, "Family name is required"),
            ({}, "family_name"),
            ({"family_name": "A", "email": "not an address"}, "email address"),
            ({"family_name": "A", "registered_on": "2026-05-01", "expires_on": "2026-04-30"}, "cannot end before"),
            ({"family_name": "A", "colour": "red"}, "colour"),
            ({"family_name": "x" * 201}, "family_name"),
        ):
            r = _send(lib.client, "post", lib.patrons, body)
            assert r.status_code == 422 and said in _detail(r), body
        # Only an end date, before today, when the start defaults to today.
        r = _send(lib.client, "post", lib.patrons, {"family_name": "A", "expires_on": "2000-01-01"})
        assert r.status_code == 422 and "cannot end before it starts" in _detail(r)
        r = _send(lib.client, "post", lib.patrons, {"family_name": "A", "category_id": str(uuid4())})
        assert r.status_code == 400 and "Patron category not found" in _detail(r)
        assert _send(lib.client, "post", lib.patrons, {"family_name": "A", "category_id": "nope"}).status_code in (400, 422)

    def test_card_numbers_are_unique_whatever_their_case(self, lib):
        first = _patron(lib, "First", card_number="AB-12")
        r = _send(lib.client, "post", lib.patrons, {"family_name": "Second", "card_number": "ab-12"})
        assert r.status_code == 409 and "already has that card number" in _detail(r)
        second = _patron(lib, "Second", card_number="AB-13")
        r = _send(lib.client, "patch", f"{lib.patrons}/{second['patron_id']}", {"card_number": "AB-12"})
        assert r.status_code == 409
        r = _send(lib.client, "patch", f"{lib.patrons}/{first['patron_id']}", {"card_number": "ab-12"})
        assert r.status_code == 200 and r.get_json()["card_number"] == "ab-12"
        # Many patrons may have no card.
        _patron(lib, "No card")
        _patron(lib, "Nor this one", card_number="  ")

    def test_change_only_what_is_sent(self, lib):
        year = _category(lib, "Year", registration_months=12)
        staff = _category(lib, "Staff")
        patron = _patron(lib, "Ito", given_names="Ken", category_id=year["patron_category_id"], phone="555 0100")
        url = f"{lib.patrons}/{patron['patron_id']}"
        body = _send(lib.client, "patch", url, {"category_id": staff["patron_category_id"], "phone": ""}).get_json()
        # A new category does not move the end date.
        assert (body["category_name"], body["phone"], body["given_names"], body["expires_on"]) == (
            "Staff", None, "Ken", patron["expires_on"],
        )
        assert body["category_registration_months"] is None
        for field in ("family_name", "registered_on"):
            r = _send(lib.client, "patch", url, {field: None})
            assert r.status_code == 422 and "is required" in _detail(r), field
        r = _send(lib.client, "patch", url, {"expires_on": "2000-01-01"})
        assert r.status_code == 422 and "cannot end before it starts" in _detail(r)
        assert lib.client.get(url).get_json()["expires_on"] == patron["expires_on"]

    def test_renew(self, lib):
        year = _category(lib, "Year", registration_months=12)
        none = _category(lib, "No period")
        today = date.today()
        lapsed = _patron(lib, "Lapsed", category_id=year["patron_category_id"],
                         registered_on="2024-01-01", expires_on="2025-01-01")
        r = lib.client.post(f"{lib.patrons}/{lapsed['patron_id']}/renew")
        assert r.status_code == 200 and r.get_json()["expires_on"] == add_months(today, 12).isoformat()
        assert r.get_json()["status"] == "current"
        running = _patron(lib, "Running", category_id=year["patron_category_id"])
        r = lib.client.post(f"{lib.patrons}/{running['patron_id']}/renew")
        assert r.get_json()["expires_on"] == add_months(today, 24).isoformat()

        endless = _patron(lib, "Endless", category_id=year["patron_category_id"], expires_on=None)
        r = lib.client.post(f"{lib.patrons}/{endless['patron_id']}/renew")
        assert r.status_code == 409 and "does not end" in _detail(r)
        no_period = _patron(lib, "No period", category_id=none["patron_category_id"],
                            expires_on=(today + timedelta(days=5)).isoformat())
        r = lib.client.post(f"{lib.patrons}/{no_period['patron_id']}/renew")
        assert r.status_code == 409 and "no registration period" in _detail(r)
        no_category = _patron(lib, "No category", expires_on=(today + timedelta(days=5)).isoformat())
        r = lib.client.post(f"{lib.patrons}/{no_category['patron_id']}/renew")
        assert r.status_code == 409 and "no category to renew by" in _detail(r)

    def test_delete(self, lib):
        patron = _patron(lib, "Gone")
        url = f"{lib.patrons}/{patron['patron_id']}"
        assert lib.client.delete(url).status_code == 200
        assert lib.client.get(url).status_code == 404
        assert lib.client.delete(url).status_code == 404

    def test_another_librarys_patron_is_not_found(self, lib, db_session):
        from app.models import LibraryPatron, LibraryPatronCategory

        other = _other_org(db_session)
        category = LibraryPatronCategory(organization_id=other.organization_id, name="Theirs")
        db_session.add(category)
        db_session.flush()
        theirs = LibraryPatron(organization_id=other.organization_id, family_name="Theirs", card_number="C-1",
                               category_id=category.patron_category_id)
        db_session.add(theirs)
        db_session.commit()
        url = f"{lib.patrons}/{theirs.patron_id}"
        assert lib.client.get(url).status_code == 404
        assert _send(lib.client, "patch", url, {"family_name": "Mine"}).status_code == 404
        assert lib.client.post(f"{url}/renew").status_code == 404
        assert lib.client.delete(url).status_code == 404
        assert lib.client.get(lib.patrons).get_json()["total"] == 0
        r = _send(lib.client, "post", lib.patrons, {"family_name": "A", "category_id": str(category.patron_category_id)})
        assert r.status_code == 400
        # Their card number and category name are free here.
        _patron(lib, "Mine", card_number="c-1")
        _category(lib, "Theirs")


class TestFinding:
    @pytest.fixture
    def people(self, lib):
        visiting = _category(lib, "Visiting")
        staff = _category(lib, "Staff")
        today = date.today()
        _patron(lib, "Smith", given_names="Jane", card_number="R-100", email="jane@example.org",
                category_id=visiting["patron_category_id"], address="1 High Street", notes="Prefers mornings")
        _patron(lib, "smith", given_names="Adam", card_number="R-200", category_id=staff["patron_category_id"])
        _patron(lib, "Zola", card_number="S-1", registered_on="2020-01-01", expires_on="2021-01-01")
        _patron(lib, "100% Cotton", expires_on=today.isoformat())
        return NS(visiting=visiting, staff=staff)

    def _names(self, lib, query=""):
        return [p["display_name"] for p in lib.client.get(f"{lib.patrons}{query}").get_json()["items"]]

    def test_by_name_in_either_order_card_number_or_email(self, lib, people):
        assert self._names(lib) == ["100% Cotton", "smith, Adam", "Smith, Jane", "Zola"]
        assert self._names(lib, "?q=jane smith") == ["Smith, Jane"]
        assert self._names(lib, "?q=Smith, Jane") == ["Smith, Jane"]
        assert self._names(lib, "?q=smith adam") == ["smith, Adam"]
        assert self._names(lib, "?q=R-") == ["smith, Adam", "Smith, Jane"]
        assert self._names(lib, "?q=JANE@EXAMPLE") == ["Smith, Jane"]
        # Wildcards are searched for, not used.
        assert self._names(lib, "?q=%") == ["100% Cotton"]
        assert self._names(lib, "?q=_") == []

    def test_by_category_and_status(self, lib, people):
        assert self._names(lib, f"?category_id={people.staff['patron_category_id']}") == ["smith, Adam"]
        assert self._names(lib, "?status=expired") == ["Zola"]
        # On its last day a registration is still current.
        assert self._names(lib, "?status=current") == ["100% Cotton", "smith, Adam", "Smith, Jane"]
        assert lib.client.get(f"{lib.patrons}?status=lapsed").status_code == 422

    def test_pages(self, lib, people):
        body = lib.client.get(f"{lib.patrons}?limit=2&offset=1").get_json()
        assert ([p["display_name"] for p in body["items"]], body["total"], body["limit"], body["offset"]) == (
            ["smith, Adam", "Smith, Jane"], 4, 2, 1,
        )

    def test_the_list_leaves_out_addresses_and_notes(self, lib, people):
        body = lib.client.get(f"{lib.patrons}?q=jane").get_json()
        (jane,) = body["items"]
        assert jane["email"] == "jane@example.org"
        for kept_back in ("address", "notes", "research_topic", "phone", "affiliation"):
            assert kept_back not in jane
        assert "High Street" not in json.dumps(body) and "mornings" not in json.dumps(body)
        full = lib.client.get(f"{lib.patrons}/{jane['patron_id']}").get_json()
        assert (full["address"], full["notes"]) == ("1 High Street", "Prefers mornings")


# ============================================================================
# History
# ============================================================================

def test_the_history_keeps_no_personal_details(lib, db_session):
    from app.models import EntityAuditEvent, EntityAuditFieldDiff
    from tests.test_entity_audit_child_rows import _diffs, _events

    category = _category(lib, "Visiting")
    patron = _patron(lib, "Kowalczyk", given_names="Agnieszka", card_number="H-7", email="ak@example.org",
                     address="7 Secret Lane", category_id=category["patron_category_id"])
    url = f"{lib.patrons}/{patron['patron_id']}"
    _send(lib.client, "patch", url, {"address": "9 Hidden Road", "card_number": "H-8", "category_id": None})
    oid = lib.org.organization_id

    (created,) = _events(db_session, oid, "library_patron", patron["patron_id"], "created")
    diffs = _diffs(created)
    assert diffs["family_name"] == (None, "(hidden)") and diffs["email"] == (None, "(hidden)")
    assert diffs["card_number"] == (None, "H-7") and diffs["category_id"] == (None, "Visiting")
    (updated,) = _events(db_session, oid, "library_patron", patron["patron_id"], "updated")
    assert _diffs(updated) == {
        "address": ("(hidden)", "(hidden)"), "card_number": ("H-7", "H-8"), "category_id": ("Visiting", None),
    }
    assert updated.entity_display_key == "H-8"

    assert lib.client.delete(url).status_code == 200
    events = db_session.query(EntityAuditEvent).filter(
        EntityAuditEvent.organization_id == oid, EntityAuditEvent.entity_type == "library_patron",
    ).all()
    assert {e.change_type for e in events} >= {"created", "updated", "deleted"}
    kept = json.dumps([
        [e.entity_display_key, e.summary] for e in events
    ] + [
        [d.old_value, d.new_value] for d in db_session.query(EntityAuditFieldDiff).filter(
            EntityAuditFieldDiff.event_id.in_([e.event_id for e in events]),
        )
    ], default=str)
    for detail in ("Kowalczyk", "Agnieszka", "ak@example.org", "Secret Lane", "Hidden Road"):
        assert detail not in kept, detail


# ============================================================================
# The database
# ============================================================================

class TestDatabase:
    def test_card_numbers_are_unique_whatever_their_case_and_dates_in_order(self, lib, db_session):
        from app.models import LibraryPatron

        oid = lib.org.organization_id
        db_session.add(LibraryPatron(organization_id=oid, family_name="A", card_number="X1"))
        db_session.flush()
        nested = db_session.begin_nested()
        db_session.add(LibraryPatron(organization_id=oid, family_name="B", card_number="x1"))
        with pytest.raises(IntegrityError):
            db_session.flush()
        nested.rollback()
        nested = db_session.begin_nested()
        db_session.add(LibraryPatron(organization_id=oid, family_name="C", registered_on=date(2026, 5, 1),
                                     expires_on=date(2026, 4, 1)))
        with pytest.raises(IntegrityError):
            db_session.flush()
        nested.rollback()

    def test_a_category_in_use_cannot_be_deleted_and_an_organization_takes_both(self, db_session):
        from app.models import LibraryPatron, LibraryPatronCategory, Organization

        org = _other_org(db_session)
        oid = org.organization_id
        category = LibraryPatronCategory(organization_id=oid, name="Staff", registration_months=24)
        db_session.add(category)
        db_session.flush()
        db_session.add(LibraryPatron(organization_id=oid, family_name="Ng", category_id=category.patron_category_id))
        db_session.flush()

        nested = db_session.begin_nested()
        with pytest.raises(IntegrityError):
            db_session.execute(LibraryPatronCategory.__table__.delete().where(
                LibraryPatronCategory.patron_category_id == category.patron_category_id,
            ))
        nested.rollback()

        db_session.expunge_all()
        db_session.execute(Organization.__table__.delete().where(Organization.organization_id == oid))
        db_session.flush()
        assert db_session.query(LibraryPatron).filter(LibraryPatron.organization_id == oid).count() == 0
        assert db_session.query(LibraryPatronCategory).filter(LibraryPatronCategory.organization_id == oid).count() == 0


# ============================================================================
# Permissions and the app
# ============================================================================

def _member(db_session, org, permissions):
    from tests.test_api_library_authorities import TestPermissionsAndAppGate

    return TestPermissionsAndAppGate()._member(db_session, org, permissions)


def test_patrons_take_their_own_permissions(auth_setup, client, db_session):
    admin, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    patrons, categories = f"{_lib(org)}/patrons", f"{_lib(org)}/patron-categories"
    category = _send(admin, "post", categories, {"name": "Visiting"}).get_json()
    patron = _send(admin, "post", patrons, {"family_name": "Private"}).get_json()
    url = f"{patrons}/{patron['patron_id']}"
    category_url = f"{categories}/{category['patron_category_id']}"

    # Cataloguing, however much of it, shows no patron; the categories list is no secret.
    cataloguer = AuthenticatedClient(client, _member(
        db_session, org, ["library.view", "library.create", "library.edit", "library.delete"],
    ))
    assert cataloguer.get(patrons).status_code == 403
    assert cataloguer.get(url).status_code == 403
    assert _send(cataloguer, "post", patrons, {"family_name": "x"}).status_code == 403
    assert cataloguer.get(categories).status_code == 200
    assert _send(cataloguer, "post", categories, {"name": "x"}).status_code == 403
    assert _send(cataloguer, "patch", category_url, {"name": "x"}).status_code == 403
    assert cataloguer.delete(category_url).status_code == 403
    history = f"/api/organizations/{org.organization_id}/entity-history/library_patron/{patron['patron_id']}"
    assert cataloguer.get(history).status_code == 403

    reader = AuthenticatedClient(client, _member(db_session, org, ["library.view", "library.patrons.view"]))
    assert reader.get(patrons).get_json()["total"] == 1
    assert reader.get(url).status_code == 200
    assert _send(reader, "post", patrons, {"family_name": "x"}).status_code == 403
    assert _send(reader, "patch", url, {"notes": "x"}).status_code == 403
    assert reader.post(f"{url}/renew").status_code == 403

    desk = AuthenticatedClient(client, _member(
        db_session, org, ["library.view", "library.patrons.view", "library.patrons.edit"],
    ))
    assert _send(desk, "post", patrons, {"family_name": "Walk-in"}).status_code == 201
    assert _send(desk, "patch", url, {"notes": "Seen"}).status_code == 200
    assert _send(desk, "post", categories, {"name": "Student"}).status_code == 201
    assert desk.delete(url).status_code == 403
    assert desk.delete(category_url).status_code == 200


def test_the_system_roles_that_hold_patrons(db_session):
    from seeds.seed_roles_and_permissions import ROLE_PERMISSIONS

    keys = {"library.patrons.view", "library.patrons.edit", "library.patrons.delete"}
    for role in ("admin", "registrar"):
        assert keys <= set(ROLE_PERMISSIONS[role]), role
    for role in ("viewer", "publisher", "curator"):
        assert not keys & set(ROLE_PERMISSIONS[role]), role


def test_the_app_must_be_on(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library", enabled=False)
    db_session.commit()
    for path in ("patrons", "patron-categories"):
        r = client.get(f"{_lib(org)}/{path}")
        assert r.status_code == 403 and "app_not_enabled" in _detail(r), path
