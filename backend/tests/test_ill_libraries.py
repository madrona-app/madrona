"""Interlibrary loan's directory of libraries (routers/ill_libraries.py,
services/ill_libraries.py, models/ill.py).

Invariants under test:
  * those who run interlibrary loan (ill.manage) add, change and remove
    libraries; names and codes are unique, whatever their case;
  * a library's managers change its entry, but not who it is to the others or
    how its catalog is reached; its other staff change nothing; nobody changes
    another library's;
  * everyone who may search (ill.view) sees the directory, without notes and
    staff that aren't theirs to see;
  * closures, one library's or every library's: closed until the end of
    closures that run on from each other; hours and weekends;
  * only people in the organization may be put on a library's staff;
  * the role someone has in the Library app decides what they may do here;
  * one organization sees nothing of another's; all of it stops when the
    Library app is off.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

from app.connectors.core import library_system
from app.services import ill_libraries, library_time
from tests.conftest import AuthenticatedClient, _create_permission, _create_role_permission, enable_app
from tests.test_api_library import TestPermissions as _Permissions

TODAY = date(2026, 12, 9)  # A Wednesday.


@pytest.fixture
def ill(auth_setup, client, db_session, monkeypatch):
    """An organization that runs interlibrary loan, and its administrator."""
    from app.models import ConnectorDefinition, ConnectorInstance

    admin, org, user = auth_setup
    enable_app(db_session, org.organization_id, "library")
    monkeypatch.setattr(library_time, "today", lambda db, org_id: TODAY)
    definition = db_session.query(ConnectorDefinition).filter_by(key=library_system.LIBRARY_SYSTEM_KEY).first()
    if definition is None:
        definition = ConnectorDefinition(**library_system.DEFINITION)
        db_session.add(definition)
        db_session.flush()
    connection = ConnectorInstance(
        organization_id=org.organization_id, connector_definition_id=definition.connector_definition_id,
        name="Shared Koha", config={"host": "koha.example.org", "port": 210, "database": "biblios", "system": "koha",
                                    "password": "secret"})
    db_session.add(connection)
    db_session.commit()
    return NS(admin=admin, org=org, db=db_session, client=client, definition=definition, connection=connection,
              base=f"/api/organizations/{org.organization_id}/ill")


def call(who, method, url, body=None, status=200):
    kwargs = {"data": json.dumps(body), "content_type": "application/json"} if body is not None else {}
    r = getattr(who, method)(url, **kwargs)
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def said(body) -> str:
    return json.dumps(body)


def person(ill, keys, *, email=None):
    """Someone in the organization who may do ``keys``: (their client, their id)."""
    from app.models import OrganizationMembership

    token, role = _Permissions()._member(ill.db, ill.org, keys)
    user_id = ill.db.query(OrganizationMembership.user_id).filter_by(role_id=role.role_id).scalar()
    return AuthenticatedClient(ill.client, token), user_id


def add_library(ill, name="Maple Public Library", code="MAPLE", **more):
    return call(ill.admin, "post", f"{ill.base}/libraries", {"name": name, "code": code, **more}, 201)


def staff_of(ill, library, *, manager=False, keys=("ill.view", "ill.request")):
    who, user_id = person(ill, list(keys))
    current = call(ill.admin, "get", f"{ill.base}/libraries/{library['library_id']}")["staff"]
    call(ill.admin, "put", f"{ill.base}/libraries/{library['library_id']}/staff", {"staff": [
        *({"user_id": m["user_id"], "is_manager": m["is_manager"]} for m in current),
        {"user_id": str(user_id), "is_manager": manager}]})
    return who


class TestDirectory:
    def test_added_changed_and_removed(self, ill):
        made = add_library(ill, kind="school", city="Maple", email=" loans@maple.example.org ", hours={"mon": "9-5", "tue": " "},
                           branch_codes=["MPL", "mpl", " ", "MPL2"], formats_not_lent=["dvd"],
                           connector_instance_id=str(ill.connection.connector_instance_id))
        assert (made["email"], made["hours"], made["branch_codes"], made["formats_not_lent"]) == (
            "loans@maple.example.org", {"mon": "9-5"}, ["MPL", "MPL2"], ["dvd"])
        assert (made["searched"], made["connection_name"], made["lends"], made["borrows"], made["is_active"]) == (
            True, "Shared Koha", True, True, True)
        url = f"{ill.base}/libraries/{made['library_id']}"
        changed = call(ill.admin, "patch", url, {"lends": False, "email": "", "loan_days": 21, "hours": None})
        assert (changed["lends"], changed["email"], changed["loan_days"], changed["hours"], changed["city"]) == (
            False, None, 21, {}, "Maple")
        assert [x["name"] for x in call(ill.admin, "get", f"{ill.base}/libraries")["items"]] == ["Maple Public Library"]
        call(ill.admin, "delete", url)
        call(ill.admin, "get", url, status=404)

    @pytest.mark.parametrize("body, what", [
        ({"name": "X"}, "name and its code"), ({"name": " ", "code": "X"}, "name and its code"),
        ({"name": "X", "code": "X", "email": "nope"}, "email address"),
        ({"name": "X", "code": "X", "website": "x.org"}, "whole address"),
        ({"name": "X", "code": "X", "hours": {"monday": "9-5"}}, "by day"),
        ({"name": "X", "code": "X", "formats_not_lent": ["scroll"]}, "format"),
        ({"name": "X", "code": "X", "loan_days": 0}, "loan_days"),
    ])
    def test_refused(self, ill, body, what):
        assert what in said(call(ill.admin, "post", f"{ill.base}/libraries", body, 422))

    def test_names_and_codes_are_one_librarys(self, ill):
        add_library(ill)
        other = add_library(ill, "Oak Library", "OAK")
        for body in ({"name": "maple public library", "code": "X"}, {"name": "X", "code": "maple"}):
            assert "Another library has" in said(call(ill.admin, "post", f"{ill.base}/libraries", body, 409))
        url = f"{ill.base}/libraries/{other['library_id']}"
        call(ill.admin, "patch", url, {"code": "Maple"}, 409)
        call(ill.admin, "patch", url, {"code": "oak"})
        call(ill.admin, "patch", url, {"code": ""}, 422)

    def test_its_catalog_is_a_library_system_of_the_organizations(self, ill):
        from app.models import ConnectorInstance, Organization

        other = Organization(name="Other", slug="other-ill", status="active")
        ill.db.add(other)
        ill.db.flush()
        theirs = ConnectorInstance(organization_id=other.organization_id, name="Theirs", config={},
                                   connector_definition_id=ill.definition.connector_definition_id)
        ill.db.add(theirs)
        ill.db.commit()
        call(ill.admin, "post", f"{ill.base}/libraries",
             {"name": "X", "code": "X", "connector_instance_id": str(theirs.connector_instance_id)}, 404)

    def test_a_connection_gone_leaves_the_library(self, ill):
        made = add_library(ill, connector_instance_id=str(ill.connection.connector_instance_id))
        r = ill.admin.delete(f"/api/connector-instances/{ill.connection.connector_instance_id}")
        assert r.status_code == 204
        ill.db.expire_all()
        found = call(ill.admin, "get", f"{ill.base}/libraries/{made['library_id']}")
        assert (found["connector_instance_id"], found["searched"]) == (None, False)

    def test_connections_listed_without_their_secrets(self, ill):
        add_library(ill, connector_instance_id=str(ill.connection.connector_instance_id))
        found = call(ill.admin, "get", f"{ill.base}/connections")["items"]
        assert found == [{"connector_instance_id": str(ill.connection.connector_instance_id), "name": "Shared Koha",
                          "system": "koha", "system_label": "Koha", "is_active": True,
                          "libraries": ["Maple Public Library"]}]


class TestWhoMayDoWhat:
    def test_staff_managers_and_everyone_else(self, ill):
        maple, oak = add_library(ill, admin_note="Late to answer"), add_library(ill, "Oak Library", "OAK")
        manager, clerk = staff_of(ill, maple, manager=True), staff_of(ill, maple)
        viewer, _ = person(ill, ["ill.view"])
        nobody, _ = person(ill, ["connectors.view"])
        mine, theirs = (f"{ill.base}/libraries/{x['library_id']}" for x in (maple, oak))

        call(manager, "patch", mine, {"phone": "555 0100", "lends": False})
        call(manager, "post", f"{mine}/closures", {"starts_on": "2026-12-24"}, 201)
        for who, url in ((manager, theirs), (clerk, mine), (viewer, mine)):
            call(who, "patch", url, {"phone": "1"}, 403)
            call(who, "post", f"{url}/closures", {"starts_on": "2026-12-24"}, 403)
        for field, value in (("name", "New"), ("code", "N"), ("kind", "school"), ("is_active", False),
                             ("branch_codes", ["X"]), ("admin_note", "x"), ("connector_instance_id", None)):
            assert "run interlibrary loan" in said(call(manager, "patch", mine, {field: value}, 403))
        for who in (manager, clerk, viewer):
            call(who, "post", f"{ill.base}/libraries", {"name": "X", "code": "X"}, 403)
            call(who, "delete", mine, status=403)
            call(who, "put", f"{mine}/staff", {"staff": []}, 403)
            call(who, "post", f"{ill.base}/closures", {"starts_on": "2026-12-25"}, 403)
            call(who, "get", f"{ill.base}/people", status=403)
            call(who, "get", f"{ill.base}/connections", status=403)
            assert len(call(who, "get", f"{ill.base}/libraries")["items"]) == 2
        call(nobody, "get", f"{ill.base}/libraries", status=403)

    def test_what_each_sees_of_an_entry(self, ill):
        maple = add_library(ill, admin_note="Late to answer")
        manager, clerk = staff_of(ill, maple, manager=True), staff_of(ill, maple)
        url = f"{ill.base}/libraries/{maple['library_id']}"

        def seen(who):
            x = call(who, "get", url)
            return x["admin_note"], len(x["staff"]), x["may_edit"], x["may_manage"]

        assert seen(ill.admin) == ("Late to answer", 2, True, True)
        assert seen(manager) == (None, 2, True, False)
        assert seen(clerk) == (None, 0, False, False)

    def test_me(self, ill):
        assert call(ill.admin, "get", f"{ill.base}/me") == {"everything": True, "libraries": [], "in_use": False}
        maple, oak = add_library(ill), add_library(ill, "Oak Library", "OAK")
        manager = staff_of(ill, maple, manager=True)
        me = call(manager, "get", f"{ill.base}/me")
        assert me == {"everything": False, "libraries": [
            {"library_id": maple["library_id"], "name": "Maple Public Library", "code": "MAPLE", "is_manager": True}], "in_use": True}
        assert call(ill.admin, "get", f"{ill.base}/me") == {"everything": True, "libraries": [], "in_use": True}
        call(ill.admin, "patch", f"{ill.base}/libraries/{maple['library_id']}", {"is_active": False})
        assert call(manager, "get", f"{ill.base}/me")["libraries"] == []

    def test_staff_are_set_whole(self, ill):
        maple = add_library(ill)
        _, ann = person(ill, ["ill.view"])
        _, bo = person(ill, ["ill.view"])
        url = f"{ill.base}/libraries/{maple['library_id']}/staff"

        def put(*members):
            got = call(ill.admin, "put", url, {"staff": [{"user_id": str(u), "is_manager": m} for u, m in members]})
            return {(m["user_id"], m["is_manager"]) for m in got["staff"]}

        assert put((ann, True), (bo, False)) == {(str(ann), True), (str(bo), False)}
        assert put((ann, False)) == {(str(ann), False)}
        assert put() == set()

    def test_only_people_in_the_organization(self, ill):
        from app.models import User

        outsider = User(email="outsider@example.com", password_hash="x", status="active")
        ill.db.add(outsider)
        ill.db.commit()
        maple = add_library(ill)
        got = call(ill.admin, "put", f"{ill.base}/libraries/{maple['library_id']}/staff",
                   {"staff": [{"user_id": str(outsider.user_id)}]}, 422)
        assert "isn't in the organization" in said(got)

    def test_people(self, ill):
        _, ann = person(ill, ["ill.view"])
        from app.models import User
        ill.db.query(User).filter_by(user_id=ann).update({"display_name": "Ann 100%_er"})
        ill.db.commit()
        for q in ("ann", "100%", "%_"):
            assert [p["user_id"] for p in call(ill.admin, "get", f"{ill.base}/people?q={q.replace('%', '%25')}")["items"]] == [str(ann)]

    def test_their_role_in_library_decides(self, ill):
        from app.models import AppRoleAssignment, Role

        who, user_id = person(ill, ["ill.view", "ill.manage"])
        call(who, "get", f"{ill.base}/people")
        role = Role(role_key="ill-staff-test", display_name="Staff", description="", is_system=False)
        ill.db.add(role)
        ill.db.flush()
        _create_role_permission(ill.db, role, _create_permission(ill.db, "ill.view"))
        ill.db.add(AppRoleAssignment(user_id=user_id, organization_id=ill.org.organization_id, app_key="library",
                                     role_id=role.role_id))
        ill.db.commit()
        call(who, "get", f"{ill.base}/libraries")
        call(who, "get", f"{ill.base}/people", status=403)
        assert call(who, "get", f"{ill.base}/me")["everything"] is False


class TestClosures:
    def test_a_librarys_and_everyones(self, ill):
        maple, oak = add_library(ill), add_library(ill, "Oak Library", "OAK")
        url = f"{ill.base}/libraries/{maple['library_id']}"
        call(ill.admin, "post", f"{url}/closures", {"starts_on": "2026-12-08", "ends_on": "2026-12-10", "reason": "Snow"}, 201)
        call(ill.admin, "post", f"{ill.base}/closures", {"starts_on": "2026-12-11", "ends_on": "2026-12-12"}, 201)
        holiday = call(ill.admin, "post", f"{ill.base}/closures", {"starts_on": "2026-12-25"}, 201)
        assert (holiday["ends_on"], holiday["library_id"]) == ("2026-12-25", None)
        listed = call(ill.admin, "get", f"{ill.base}/libraries")
        # Snow, and straight on into everyone's.
        assert {x["code"]: x["closed_until"] for x in listed["items"]} == {"MAPLE": "2026-12-12", "OAK": None}
        assert [c["starts_on"] for c in listed["closures"]] == ["2026-12-11", "2026-12-25"]
        assert [c["starts_on"] for c in call(ill.admin, "get", url)["closures"]] == ["2026-12-08", "2026-12-11", "2026-12-25"]
        call(ill.admin, "delete", f"{ill.base}/closures/{holiday['closure_id']}")
        call(ill.admin, "delete", f"{ill.base}/closures/{holiday['closure_id']}", status=404)

    def test_managers_remove_their_own_only(self, ill):
        maple = add_library(ill)
        manager = staff_of(ill, maple, manager=True)
        own = call(manager, "post", f"{ill.base}/libraries/{maple['library_id']}/closures", {"starts_on": "2026-12-24"}, 201)
        everyones = call(ill.admin, "post", f"{ill.base}/closures", {"starts_on": "2026-12-25"}, 201)
        call(manager, "delete", f"{ill.base}/closures/{everyones['closure_id']}", status=403)
        call(manager, "delete", f"{ill.base}/closures/{own['closure_id']}")

    @pytest.mark.parametrize("body, what", [
        ({"starts_on": "2026-12-24", "ends_on": "2026-12-23"}, "on or after"),
        ({"starts_on": "2026-12-24", "ends_on": "2028-12-23"}, "at most a year"),
    ])
    def test_refused(self, ill, body, what):
        assert what in said(call(ill.admin, "post", f"{ill.base}/closures", body, 422))

    def test_open_on(self):
        from app.models import IllClosure, IllLibrary

        unsaid, weekends = IllLibrary(hours={}), IllLibrary(hours={"sat": "9-1", "sun": "9-1", "wed": "Closed"})
        wednesday, saturday = TODAY, TODAY + timedelta(days=3)
        assert ill_libraries.open_on(unsaid, wednesday, []) and not ill_libraries.open_on(unsaid, saturday, [])
        assert ill_libraries.open_on(weekends, saturday, []) and not ill_libraries.open_on(weekends, wednesday, [])
        everyone = IllClosure(library_id=None, starts_on=wednesday, ends_on=wednesday)
        assert not ill_libraries.open_on(unsaid, wednesday, [everyone])
        assert ill_libraries.open_on(unsaid, wednesday + timedelta(days=1), [everyone])


class TestWhose:
    def test_off_with_library(self, ill):
        enable_app(ill.db, ill.org.organization_id, "library", enabled=False)
        ill.db.commit()
        call(ill.admin, "get", f"{ill.base}/libraries", status=403)

    def test_one_organizations_alone(self, ill):
        from app.models import IllLibrary, Organization

        other = Organization(name="Other", slug="other-ill", status="active")
        ill.db.add(other)
        ill.db.flush()
        theirs = IllLibrary(organization_id=other.organization_id, name="Theirs", code="T")
        ill.db.add(theirs)
        ill.db.commit()
        assert call(ill.admin, "get", f"{ill.base}/libraries")["items"] == []
        call(ill.admin, "get", f"{ill.base}/libraries/{theirs.library_id}", status=404)
        call(ill.admin, "delete", f"{ill.base}/libraries/{theirs.library_id}", status=404)
