"""Loan policies and circulation rules (routers/library_circulation.py,
services/library_circulation_rules.py): named policies, chosen by rules
that match on shelving location (and the locations above it), patron
category, loan type and material type, the most specific winning; with no
rule nothing is lent, and a copy marked for library use only is never lent.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_library_requests import _member


def _send(client, method, url, body=None):
    return getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json")


def _ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _detail(r) -> str:
    return json.dumps(r.get_json())


@pytest.fixture
def lib(auth_setup, db_session):
    """Locations Main > Stacks > Range 3 and Annex; categories, loan and
    material types; copies of one record in different places."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryLoanType, LibraryMaterialType, LibraryPatron,
        LibraryPatronCategory, ShelvingLocation,
    )

    client, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    main = ShelvingLocation(organization_id=oid, name="Main")
    annex = ShelvingLocation(organization_id=oid, name="Annex")
    db_session.add_all([main, annex])
    db_session.flush()
    stacks = ShelvingLocation(organization_id=oid, name="Stacks", parent_id=main.location_id)
    db_session.add(stacks)
    db_session.flush()
    range3 = ShelvingLocation(organization_id=oid, name="Range 3", parent_id=stacks.location_id)
    staff = LibraryPatronCategory(organization_id=oid, name="Staff")
    visitor = LibraryPatronCategory(organization_id=oid, name="Visitor")
    standard = LibraryLoanType(organization_id=oid, name="Standard")
    short = LibraryLoanType(organization_id=oid, name="Short loan")
    book = LibraryMaterialType(organization_id=oid, name="Book")
    dvd = LibraryMaterialType(organization_id=oid, name="DVD")
    db_session.add_all([range3, staff, visitor, standard, short, book, dvd])
    db_session.flush()
    record = BibRecord(organization_id=oid, title="Field guide")
    db_session.add(record)
    db_session.flush()
    holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id, location_id=range3.location_id)
    in_annex = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id, location_id=annex.location_id)
    db_session.add_all([holding, in_annex])
    db_session.flush()

    def copy(barcode, at=holding, **kw):
        item = BibItem(organization_id=oid, holding_id=at.holding_id, barcode=barcode, **kw)
        db_session.add(item)
        return item

    copies = NS(
        book=copy("C-BOOK", loan_type_id=standard.loan_type_id, material_type_id=book.material_type_id),
        dvd=copy("C-DVD", at=in_annex, loan_type_id=short.loan_type_id, material_type_id=dvd.material_type_id),
        for_now=copy("C-NOW", loan_type_id=standard.loan_type_id, temporary_loan_type_id=short.loan_type_id,
                     material_type_id=book.material_type_id),
        moved=copy("C-MOVED", loan_type_id=standard.loan_type_id, temporary_location_id=annex.location_id),
        library_use=copy("C-NFL", not_for_loan=True, loan_type_id=standard.loan_type_id),
        restricted=copy("C-RES", restricted=True, loan_type_id=standard.loan_type_id),
        withdrawn=copy("C-WD", withdrawn=True, loan_type_id=standard.loan_type_id),
    )
    ada = LibraryPatron(organization_id=oid, family_name="Okafor", card_number="P-STAFF", category_id=staff.patron_category_id)
    ben = LibraryPatron(organization_id=oid, family_name="Lund", card_number="P-VISIT", category_id=visitor.patron_category_id)
    db_session.add_all([ada, ben])
    db_session.commit()
    base = f"/api/organizations/{oid}/library"
    return NS(
        client=client, org=org, oid=oid, base=base, policies=f"{base}/loan-policies", rules=f"{base}/circulation-rules",
        main=main, stacks=stacks, range3=range3, annex=annex, staff=staff, visitor=visitor, standard=standard,
        short=short, book=book, dvd=dvd, copies=copies, ada=ada, ben=ben,
    )


def _policy(lib, name, **body):
    defaults = {"loanable": True, "loan_period": 3, "loan_period_unit": "weeks"}
    return _ok(_send(lib.client, "post", lib.policies, {"name": name, **defaults, **body}), 201)


def _rule(lib, policy, status=201, **matchers):
    body = {"loan_policy_id": policy["loan_policy_id"],
            **{k: (str(getattr(v, k)) if v is not None else None) for k, v in matchers.items()}}
    r = _send(lib.client, "post", lib.rules, body)
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _match(lib, copy, patron=None, status=200):
    query = f"barcode={copy.barcode}" + (f"&card_number={patron.card_number}" if patron is not None else "")
    r = lib.client.get(f"{lib.rules}/match?{query}")
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _policy_name(match) -> str | None:
    return match["loan_policy"]["name"] if match["loan_policy"] else None


class TestPolicies:
    def test_a_loanable_policy_says_how_long(self, lib):
        made = _policy(lib, " Standard loan ", max_renewals=2, max_loans=10, description="Most books")
        assert {k: made[k] for k in ("name", "loanable", "loan_period", "loan_period_unit", "max_renewals", "max_loans")} == {
            "name": "Standard loan", "loanable": True, "loan_period": 3, "loan_period_unit": "weeks",
            "max_renewals": 2, "max_loans": 10,
        }
        r = _send(lib.client, "post", lib.policies, {"name": "No length", "loanable": True})
        assert r.status_code == 422 and "how long a loan lasts" in _detail(r)
        for body, words in (
            ({"name": "x", "loan_period": 0, "loan_period_unit": "days"}, "loan_period"),
            ({"name": "x", "loan_period": 2, "loan_period_unit": "years"}, "loan_period_unit"),
            ({"name": "x", "loan_period": 2, "loan_period_unit": "days", "max_renewals": 101}, "max_renewals"),
            ({"name": " ", "loan_period": 2, "loan_period_unit": "days"}, "Give the policy a name"),
            ({"name": "x", "loan_period": 2, "loan_period_unit": "days", "fines": True}, "fines"),
        ):
            r = _send(lib.client, "post", lib.policies, body)
            assert r.status_code == 422 and words in _detail(r), body

    def test_one_that_does_not_lend_says_nothing_of_loans(self, lib):
        made = _policy(lib, "Reading room only", loanable=False, max_renewals=3)
        assert (made["loanable"], made["loan_period"], made["loan_period_unit"], made["max_renewals"]) == (False, None, None, 0)
        url = f"{lib.policies}/{made['loan_policy_id']}"
        r = _send(lib.client, "patch", url, {"loanable": True})
        assert r.status_code == 422
        changed = _ok(_send(lib.client, "patch", url, {"loanable": True, "loan_period": 4, "loan_period_unit": "hours"}))
        assert (changed["loanable"], changed["loan_period"], changed["loan_period_unit"]) == (True, 4, "hours")

    def test_names_are_unique_whatever_their_case(self, lib):
        first = _policy(lib, "Standard")
        assert _send(lib.client, "post", lib.policies, {"name": "STANDARD", "loan_period": 1, "loan_period_unit": "days"}).status_code == 409
        other = _policy(lib, "Short")
        assert _send(lib.client, "patch", f"{lib.policies}/{other['loan_policy_id']}", {"name": "standard"}).status_code == 409
        assert _send(lib.client, "patch", f"{lib.policies}/{first['loan_policy_id']}", {"name": "Standard"}).status_code == 200

    def test_a_policy_a_rule_chooses_is_not_deleted(self, lib):
        used = _policy(lib, "Standard")
        rule = _rule(lib, used)
        listed = _ok(lib.client.get(lib.policies))["items"]
        assert [(p["name"], p["rule_count"]) for p in listed] == [("Standard", 1)]
        r = _send(lib.client, "delete", f"{lib.policies}/{used['loan_policy_id']}")
        assert r.status_code == 409 and "1 circulation rule chooses it" in _detail(r)
        _ok(_send(lib.client, "delete", f"{lib.rules}/{rule['rule_id']}"))
        assert _ok(_send(lib.client, "delete", f"{lib.policies}/{used['loan_policy_id']}"))["message"] == "Loan policy deleted"


class TestRules:
    def test_each_combination_once_and_only_this_librarys_things(self, lib, db_session):
        from app.models import LibraryLoanType, Organization

        policy = _policy(lib, "Standard")
        rule = _rule(lib, policy, location_id=lib.main, patron_category_id=lib.staff)
        assert (rule["location"]["name"], rule["patron_category"]["name"], rule["loan_type"]) == ("Main", "Staff", None)
        assert rule["loan_policy"]["name"] == "Standard"
        r = _send(lib.client, "post", lib.rules, {"loan_policy_id": policy["loan_policy_id"],
                                                  "location_id": str(lib.main.location_id),
                                                  "patron_category_id": str(lib.staff.patron_category_id)})
        assert r.status_code == 409 and "exists already" in _detail(r)
        # Changing another rule into the same combination is refused too.
        other = _rule(lib, policy, location_id=lib.main)
        r = _send(lib.client, "patch", f"{lib.rules}/{other['rule_id']}", {"patron_category_id": str(lib.staff.patron_category_id)})
        assert r.status_code == 409
        # "Any" is a combination too: one rule for everything.
        _rule(lib, policy)
        _rule(lib, policy, status=409)

        elsewhere = Organization(name="Elsewhere", slug="elsewhere-circ", status="active", is_demo=False)
        db_session.add(elsewhere)
        db_session.flush()
        theirs = LibraryLoanType(organization_id=elsewhere.organization_id, name="Theirs")
        db_session.add(theirs)
        db_session.commit()
        r = _send(lib.client, "post", lib.rules, {"loan_policy_id": policy["loan_policy_id"], "loan_type_id": str(theirs.loan_type_id)})
        assert r.status_code == 400 and "Loan type not found" in _detail(r)
        assert _send(lib.client, "post", lib.rules, {"loan_type_id": str(lib.short.loan_type_id)}).status_code == 422

    def test_change_and_delete(self, lib):
        standard, short = _policy(lib, "Standard"), _policy(lib, "Short", loan_period=4, loan_period_unit="hours")
        rule = _rule(lib, standard, loan_type_id=lib.short)
        url = f"{lib.rules}/{rule['rule_id']}"
        changed = _ok(_send(lib.client, "patch", url, {"loan_policy_id": short["loan_policy_id"], "notes": " Desk only "}))
        assert (changed["loan_policy"]["name"], changed["notes"], changed["loan_type"]["name"]) == ("Short", "Desk only", "Short loan")
        assert _ok(_send(lib.client, "patch", url, {"loan_type_id": None}))["loan_type"] is None
        assert _send(lib.client, "patch", url, {"loan_policy_id": None}).status_code == 422
        assert _ok(_send(lib.client, "delete", url))["message"] == "Circulation rule deleted"
        assert _send(lib.client, "delete", url).status_code == 404

    def test_listed_strongest_first(self, lib):
        p = _policy(lib, "Standard")
        _rule(lib, p)
        _rule(lib, p, location_id=lib.main)
        _rule(lib, p, location_id=lib.range3)
        _rule(lib, p, patron_category_id=lib.staff)
        _rule(lib, p, loan_type_id=lib.short)
        _rule(lib, p, location_id=lib.main, patron_category_id=lib.staff)
        listed = _ok(lib.client.get(lib.rules))["items"]
        described = [
            "+".join(k for k in ("location", "patron_category", "loan_type", "material_type") if r[k]) + (
                f"@{r['location']['name']}" if r["location"] else "")
            for r in listed
        ]
        assert described == [
            "location+patron_category@Main", "loan_type", "location@Main, Stacks, Range 3", "location@Main",
            "patron_category", "",
        ]

    def test_what_a_rule_names_is_not_deleted_under_it(self, lib, db_session):
        from app.models import LibraryLoanType, LibraryMaterialType, LibraryPatronCategory, ShelvingLocation

        # Things nothing but the rule uses.
        oid = lib.oid
        place = ShelvingLocation(organization_id=oid, name="Store")
        kind = LibraryPatronCategory(organization_id=oid, name="Member")
        lending = LibraryLoanType(organization_id=oid, name="Overnight")
        material = LibraryMaterialType(organization_id=oid, name="Map")
        db_session.add_all([place, kind, lending, material])
        db_session.commit()
        p = _policy(lib, "Standard")
        _rule(lib, p, location_id=place, patron_category_id=kind, loan_type_id=lending, material_type_id=material)
        for url in (
            f"{lib.base}/loan-types/{lending.loan_type_id}",
            f"{lib.base}/material-types/{material.material_type_id}",
            f"{lib.base}/patron-categories/{kind.patron_category_id}",
            f"{lib.base}/locations/{place.location_id}",
        ):
            r = _send(lib.client, "delete", url)
            assert r.status_code == 409 and "1 circulation rule names it" in _detail(r), (url, r.get_json())


class TestWhichRuleApplies:
    def test_with_no_rule_nothing_is_lent(self, lib):
        got = _match(lib, lib.copies.book, lib.ada)
        assert (got["loanable"], got["rule"], got["loan_policy"], got["due_at"]) == (False, None, None, None)
        assert "No circulation rule covers this copy" in got["reason"]
        assert (got["location"]["name"], got["loan_type"]["name"], got["material_type"]["name"], got["patron_category"]["name"]) == (
            "Main, Stacks, Range 3", "Standard", "Book", "Staff",
        )

    def test_the_most_specific_rule_wins(self, lib):
        names = {}
        for name in ("Everything", "Main", "Range 3", "Staff", "Short", "Main staff", "Annex DVD"):
            names[name] = _policy(lib, name)
        _rule(lib, names["Everything"])
        assert _policy_name(_match(lib, lib.copies.book, lib.ada)) == "Everything"
        # A location covers copies anywhere below it.
        _rule(lib, names["Main"], location_id=lib.main)
        assert _policy_name(_match(lib, lib.copies.book, lib.ada)) == "Main"
        assert _policy_name(_match(lib, lib.copies.dvd, lib.ada)) == "Everything"
        # A closer location is stronger.
        _rule(lib, names["Range 3"], location_id=lib.range3)
        assert _policy_name(_match(lib, lib.copies.book, lib.ada)) == "Range 3"
        # Naming as much, a location beats a patron category...
        _rule(lib, names["Staff"], patron_category_id=lib.staff)
        assert _policy_name(_match(lib, lib.copies.book, lib.ada)) == "Range 3"
        assert _policy_name(_match(lib, lib.copies.dvd, lib.ada)) == "Staff"
        # ...and a loan type beats both.
        _rule(lib, names["Short"], loan_type_id=lib.short)
        assert _policy_name(_match(lib, lib.copies.dvd, lib.ada)) == "Short"
        # Naming more wins.
        _rule(lib, names["Main staff"], location_id=lib.main, patron_category_id=lib.staff)
        got = _match(lib, lib.copies.book, lib.ada)
        assert _policy_name(got) == "Main staff"
        assert [r["loan_policy"]["name"] for r in got["also_matched"]] == ["Main staff", "Range 3", "Main", "Staff", "Everything"]
        # A rule for a category does not match someone in another, or no patron.
        assert _policy_name(_match(lib, lib.copies.book, lib.ben)) == "Range 3"
        assert _policy_name(_match(lib, lib.copies.book)) == "Range 3"
        _rule(lib, names["Annex DVD"], location_id=lib.annex, material_type_id=lib.dvd)
        assert _policy_name(_match(lib, lib.copies.dvd, lib.ben)) == "Annex DVD"

    def test_a_copys_type_and_place_for_now_count(self, lib):
        short, annex = _policy(lib, "Short"), _policy(lib, "Annex")
        _rule(lib, short, loan_type_id=lib.short)
        _rule(lib, annex, location_id=lib.annex)
        got = _match(lib, lib.copies.for_now, lib.ada)
        assert (got["loan_type"]["name"], _policy_name(got)) == ("Short loan", "Short")
        got = _match(lib, lib.copies.moved, lib.ada)
        assert (got["location"]["name"], _policy_name(got)) == ("Annex", "Annex")

    def test_the_copy_can_keep_itself_in_the_library(self, lib):
        _rule(lib, _policy(lib, "Everything"))
        for copy, words in (
            (lib.copies.library_use, "for use in the library only"),
            (lib.copies.restricted, "restricted"),
            (lib.copies.withdrawn, "withdrawn"),
        ):
            got = _match(lib, copy, lib.ada)
            assert (got["loanable"], _policy_name(got), got["due_at"]) == (False, "Everything", None)
            assert words in got["reason"], copy.barcode

    def test_a_policy_that_does_not_lend(self, lib):
        _rule(lib, _policy(lib, "Reading room only", loanable=False))
        got = _match(lib, lib.copies.book, lib.ada)
        assert got["loanable"] is False and "Under “Reading room only”" in got["reason"]

    def test_a_loan_made_now_and_when_it_is_due(self, lib, db_session):
        from app.models import Organization

        db_session.query(Organization).filter(Organization.organization_id == lib.oid).update({"timezone": "America/New_York"})
        db_session.commit()
        _rule(lib, _policy(lib, "Two days", loan_period=2, loan_period_unit="days"))
        got = _match(lib, lib.copies.book, lib.ada)
        due = datetime.fromisoformat(got["due_at"])
        assert got["loanable"] is True and got["reason"] is None
        assert (due.hour, due.minute, due.utcoffset().total_seconds() in (-5 * 3600, -4 * 3600)) == (23, 59, True)

    def test_naming_the_copy_and_the_patron(self, lib):
        for query, status in (
            ("", 422), ("barcode=NOPE", 404), (f"item_id={lib.copies.book.item_id}&barcode=C-BOOK", 422),
            ("barcode=C-BOOK&card_number=NOPE", 404),
            (f"barcode=C-BOOK&card_number=P-STAFF&patron_id={lib.ada.patron_id}", 422),
        ):
            assert lib.client.get(f"{lib.rules}/match?{query}").status_code == status, query
        got = _ok(lib.client.get(f"{lib.rules}/match?item_id={lib.copies.book.item_id}&patron_id={lib.ada.patron_id}"))
        assert (got["title"], got["barcode"], got["patron_name"]) == ("Field guide", "C-BOOK", "Okafor")


class TestDueDates:
    @staticmethod
    def _policy(period, unit):
        from app.models import LibraryLoanPolicy

        return LibraryLoanPolicy(name="x", loanable=True, loan_period=period, loan_period_unit=unit)

    def test_hours_from_the_moment_and_days_to_the_close_of_the_last(self):
        from app.services.library_circulation_rules import due_at

        ny = ZoneInfo("America/New_York")
        # 23:30 in New York on 30 November is 04:30 UTC on 1 December.
        start = datetime(2026, 12, 1, 4, 30, tzinfo=timezone.utc)
        assert due_at(self._policy(4, "hours"), start, ny) == datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc)
        assert due_at(self._policy(1, "days"), start, ny) == datetime(2026, 12, 1, 23, 59, tzinfo=ny)
        assert due_at(self._policy(3, "weeks"), start, ny) == datetime(2026, 12, 21, 23, 59, tzinfo=ny)
        assert due_at(self._policy(1, "months"), start, ny) == datetime(2026, 12, 30, 23, 59, tzinfo=ny)

    def test_months_end_on_a_shorter_months_last_day(self):
        from app.services.library_circulation_rules import due_at

        utc = ZoneInfo("UTC")
        start = datetime(2027, 1, 31, 12, 0, tzinfo=timezone.utc)
        assert due_at(self._policy(1, "months"), start, utc) == datetime(2027, 2, 28, 23, 59, tzinfo=utc)
        assert due_at(self._policy(13, "months"), start, utc) == datetime(2028, 2, 29, 23, 59, tzinfo=utc)

    def test_a_policy_that_does_not_lend_has_no_due_date(self):
        from app.models import LibraryLoanPolicy
        from app.services.library_circulation_rules import due_at

        with pytest.raises(ValueError):
            due_at(LibraryLoanPolicy(name="x", loanable=False), datetime.now(timezone.utc), ZoneInfo("UTC"))


class TestHistoryAndPermissions:
    def test_changes_to_policies_and_rules_are_in_their_history(self, lib, db_session):
        from tests.test_entity_audit_child_rows import _diffs, _events

        p = _policy(lib, "Standard")
        _ok(_send(lib.client, "patch", f"{lib.policies}/{p['loan_policy_id']}", {"loan_period": 4}))
        (updated,) = _events(db_session, lib.oid, "library_loan_policy", p["loan_policy_id"], "updated")
        assert _diffs(updated) == {"loan_period": (3, 4)}
        rule = _rule(lib, p, loan_type_id=lib.short)
        (created,) = _events(db_session, lib.oid, "library_circulation_rule", rule["rule_id"], "created")
        assert _diffs(created)["loan_type_id"] == (None, "Short loan")
        assert _diffs(created)["loan_policy_id"] == (None, "Standard")

    def test_seeing_and_setting_take_their_permissions(self, lib, client, db_session):
        p = _policy(lib, "Standard")
        looker = AuthenticatedClient(client, _member(db_session, lib.org, ["library.view", "library.circulation.view"]))
        assert looker.get(lib.policies).status_code == 200
        assert looker.get(lib.rules).status_code == 200
        assert looker.get(f"{lib.rules}/match?barcode=C-BOOK").status_code == 200
        for method, url, body in (
            ("post", lib.policies, {"name": "x", "loan_period": 1, "loan_period_unit": "days"}),
            ("patch", f"{lib.policies}/{p['loan_policy_id']}", {"name": "y"}),
            ("delete", f"{lib.policies}/{p['loan_policy_id']}", None),
            ("post", lib.rules, {"loan_policy_id": p["loan_policy_id"]}),
        ):
            assert _send(looker, method, url, body).status_code == 403, (method, url)
        cataloguer = AuthenticatedClient(client, _member(db_session, lib.org, ["library.view", "library.edit", "library.delete"]))
        assert cataloguer.get(lib.rules).status_code == 403
        manager = AuthenticatedClient(client, _member(db_session, lib.org, [
            "library.view", "library.circulation.view", "library.circulation.manage",
        ]))
        assert _send(manager, "post", lib.rules, {"loan_policy_id": p["loan_policy_id"]}).status_code == 201

    def test_the_system_roles_that_set_them(self):
        from seeds.seed_roles_and_permissions import ROLE_PERMISSIONS

        for role in ("admin", "registrar"):
            assert "library.circulation.manage" in ROLE_PERMISSIONS[role], role
        for role in ("viewer", "publisher", "curator"):
            assert "library.circulation.manage" not in ROLE_PERMISSIONS[role], role

    def test_the_app_must_be_on(self, lib, db_session):
        enable_app(db_session, lib.oid, "library", enabled=False)
        db_session.commit()
        for url in (lib.policies, lib.rules):
            r = lib.client.get(url)
            assert r.status_code == 403 and "app_not_enabled" in _detail(r)
