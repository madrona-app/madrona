"""Library's own name and subject authorities and shelving locations.

CRUD, search, authority-identifier uniqueness, refusal to delete what records
or holdings use, the location tree (paths, ordering, no cycles), permissions
and the Library app gate.
"""
import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from tests.conftest import AuthenticatedClient, _create_permission, _create_role_permission, enable_app


@pytest.fixture(autouse=True)
def _library_enabled(auth_setup, db_session):
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()


def _lib(org):
    return f"/api/organizations/{org.organization_id}/library"


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _patch(client, url, body):
    return client.patch(url, data=json.dumps(body), content_type="application/json")


def _record(client, org, title="A record"):
    r = _post(client, f"{_lib(org)}/records", {"title": title})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["bib_record_id"]


class TestNames:
    def test_crud_search_and_identifier_uniqueness(self, auth_setup):
        client, org, _ = auth_setup
        r = _post(client, f"{_lib(org)}/names", {
            "heading": " Keller, Helen, 1880-1968 ", "dates": "1880-1968", "lcnaf_id": "n79005614",
            "variant_forms": ["Keller, Helen Adams", "", "Keller, Helen Adams"],
        })
        assert r.status_code == 201, r.get_json()
        keller = r.get_json()
        assert keller["heading"] == "Keller, Helen, 1880-1968"
        assert keller["name_type"] == "personal"
        assert keller["variant_forms"] == ["Keller, Helen Adams"]
        assert keller["record_count"] == 0
        assert _post(client, f"{_lib(org)}/names", {"heading": "National Association of Handweavers",
                                                    "name_type": "corporate"}).status_code == 201

        # The LC identifier identifies one name in this library.
        r = _post(client, f"{_lib(org)}/names", {"heading": "Keller, H.", "lcnaf_id": "n79005614"})
        assert r.status_code == 409

        # Search by heading, by variant form, by identifier; filter by type.
        def headings(query):
            return [n["heading"] for n in client.get(f"{_lib(org)}/names{query}").get_json()["items"]]
        assert headings("?q=keller") == ["Keller, Helen, 1880-1968"]
        assert headings("?q=Adams") == ["Keller, Helen, 1880-1968"]
        assert headings("?q=n79005614") == ["Keller, Helen, 1880-1968"]
        assert headings("?name_type=corporate") == ["National Association of Handweavers"]
        assert headings("") == ["Keller, Helen, 1880-1968", "National Association of Handweavers"]

        nid = keller["name_id"]
        r = _patch(client, f"{_lib(org)}/names/{nid}", {"viaf_id": "34459744"})
        assert r.status_code == 200 and r.get_json()["viaf_id"] == "34459744"
        assert r.get_json()["lcnaf_id"] == "n79005614"
        assert _patch(client, f"{_lib(org)}/names/{nid}", {"heading": ""}).status_code == 422
        assert _patch(client, f"{_lib(org)}/names/{nid}", {"name_type": "pet"}).status_code == 422
        assert client.get(f"{_lib(org)}/names/{nid}").get_json()["viaf_id"] == "34459744"

    def test_delete_is_refused_while_a_record_uses_it(self, auth_setup):
        client, org, _ = auth_setup
        nid = _post(client, f"{_lib(org)}/names", {"heading": "Whitfield, Eleanor R."}).get_json()["name_id"]
        rid = _record(client, org)
        link = _post(client, f"{_lib(org)}/records/{rid}/names", {"name_id": nid}).get_json()["link_id"]
        assert client.get(f"{_lib(org)}/names/{nid}").get_json()["record_count"] == 1

        r = client.delete(f"{_lib(org)}/names/{nid}")
        assert r.status_code == 409
        assert "1 record" in json.dumps(r.get_json())
        assert client.delete(f"{_lib(org)}/records/{rid}/names/{link}").status_code == 200
        assert client.delete(f"{_lib(org)}/names/{nid}").status_code == 200
        assert client.get(f"{_lib(org)}/names/{nid}").status_code == 404

    def test_validation(self, auth_setup):
        client, org, _ = auth_setup
        assert _post(client, f"{_lib(org)}/names", {"heading": "  "}).status_code == 422
        assert _post(client, f"{_lib(org)}/names", {"heading": "X", "variant_forms": "not a list"}).status_code == 422
        assert _post(client, f"{_lib(org)}/names", {"heading": "X", "constituent_id": str(uuid4())}).status_code == 422


class TestSubjects:
    def test_crud_search_and_identifier_uniqueness(self, auth_setup):
        client, org, _ = auth_setup
        r = _post(client, f"{_lib(org)}/subjects", {"heading": "Blind -- Education", "authority_id": "sh85014897"})
        assert r.status_code == 201, r.get_json()
        blind = r.get_json()
        assert (blind["subject_type"], blind["vocabulary"]) == ("topical", "lcsh")
        r = _post(client, f"{_lib(org)}/subjects", {
            "heading": "Braille books", "subject_type": "genre_form", "vocabulary": "lcgft", "authority_id": "gf2014026048",
        })
        assert r.status_code == 201
        # Same identifier in the same vocabulary: refused; in another vocabulary: fine.
        assert _post(client, f"{_lib(org)}/subjects", {"heading": "Dup", "authority_id": "sh85014897"}).status_code == 409
        assert _post(client, f"{_lib(org)}/subjects", {"heading": "Local copy", "vocabulary": "local",
                                                       "authority_id": "sh85014897"}).status_code == 201

        def headings(query):
            return [s["heading"] for s in client.get(f"{_lib(org)}/subjects{query}").get_json()["items"]]
        assert headings("?q=braille") == ["Braille books"]
        assert headings("?q=sh85014897") == ["Blind -- Education", "Local copy"]
        assert headings("?vocabulary=lcgft") == ["Braille books"]
        assert headings("?subject_type=genre_form") == ["Braille books"]

        sid = blind["subject_id"]
        r = _patch(client, f"{_lib(org)}/subjects/{sid}", {"heading": "Blind -- Education -- History"})
        assert r.status_code == 200 and r.get_json()["heading"] == "Blind -- Education -- History"
        assert _patch(client, f"{_lib(org)}/subjects/{sid}", {"vocabulary": None}).status_code == 422
        assert _post(client, f"{_lib(org)}/subjects", {"heading": "X", "vocabulary": "dewey"}).status_code == 422

    def test_delete_is_refused_while_a_record_uses_it(self, auth_setup):
        client, org, _ = auth_setup
        sid = _post(client, f"{_lib(org)}/subjects", {"heading": "Talking books"}).get_json()["subject_id"]
        rid = _record(client, org)
        link = _post(client, f"{_lib(org)}/records/{rid}/subjects", {"subject_id": sid}).get_json()["link_id"]
        assert client.delete(f"{_lib(org)}/subjects/{sid}").status_code == 409
        assert client.delete(f"{_lib(org)}/records/{rid}/subjects/{link}").status_code == 200
        assert client.delete(f"{_lib(org)}/subjects/{sid}").status_code == 200


class TestShelvingLocations:
    def test_tree_paths_and_order(self, auth_setup):
        client, org, _ = auth_setup
        url = f"{_lib(org)}/locations"
        main = _post(client, url, {"name": "Main Library", "code": "MAIN"}).get_json()
        assert main["path"] == "Main Library" and main["depth"] == 0
        annex = _post(client, url, {"name": "Annex", "code": "ANX"}).get_json()
        room = _post(client, url, {"name": "Reading Room", "parent_id": main["location_id"]}).get_json()
        assert room["path"] == "Main Library, Reading Room" and room["depth"] == 1
        r2 = _post(client, url, {"name": "Range 2", "parent_id": room["location_id"], "sort_order": 2}).get_json()
        _post(client, url, {"name": "Range 1", "parent_id": room["location_id"], "sort_order": 1})
        assert r2["path"] == "Main Library, Reading Room, Range 2"

        listed = client.get(url).get_json()
        assert [loc["path"] for loc in listed["items"]] == [
            "Annex", "Main Library", "Main Library, Reading Room",
            "Main Library, Reading Room, Range 1", "Main Library, Reading Room, Range 2",
        ]
        by_name = {loc["name"]: loc for loc in listed["items"]}
        assert by_name["Reading Room"]["child_count"] == 2

        # Codes are unique in the library.
        assert _post(client, url, {"name": "Other", "code": "MAIN"}).status_code == 409

        # Moving a branch updates every path under it.
        r = _patch(client, f"{url}/{room['location_id']}", {"parent_id": annex["location_id"]})
        assert r.status_code == 200 and r.get_json()["path"] == "Annex, Reading Room"
        assert client.get(f"{url}/{r2['location_id']}").get_json()["path"] == "Annex, Reading Room, Range 2"

    def test_no_cycles(self, auth_setup):
        client, org, _ = auth_setup
        url = f"{_lib(org)}/locations"
        top = _post(client, url, {"name": "Top"}).get_json()
        mid = _post(client, url, {"name": "Mid", "parent_id": top["location_id"]}).get_json()
        low = _post(client, url, {"name": "Low", "parent_id": mid["location_id"]}).get_json()
        assert _patch(client, f"{url}/{top['location_id']}", {"parent_id": low["location_id"]}).status_code == 422
        assert _patch(client, f"{url}/{top['location_id']}", {"parent_id": top["location_id"]}).status_code == 422
        assert _patch(client, f"{url}/{low['location_id']}", {"parent_id": top["location_id"]}).status_code == 200
        assert _post(client, url, {"name": "Orphan", "parent_id": str(uuid4())}).status_code == 404

    def test_inactive_locations_are_hidden_unless_asked_for(self, auth_setup):
        client, org, _ = auth_setup
        url = f"{_lib(org)}/locations"
        old = _post(client, url, {"name": "Closed stacks"}).get_json()
        _patch(client, f"{url}/{old['location_id']}", {"is_active": False})
        assert client.get(url).get_json()["items"] == []
        assert [loc["name"] for loc in client.get(f"{url}?include_inactive=true").get_json()["items"]] == ["Closed stacks"]

    def test_delete_is_refused_while_in_use(self, auth_setup):
        client, org, _ = auth_setup
        url = f"{_lib(org)}/locations"
        room = _post(client, url, {"name": "Room"}).get_json()
        shelf = _post(client, url, {"name": "Shelf", "parent_id": room["location_id"]}).get_json()
        rid = _record(client, org)
        hid = _post(client, f"{_lib(org)}/records/{rid}/holdings",
                    {"location_id": shelf["location_id"]}).get_json()["holding_id"]
        assert client.get(f"{url}/{shelf['location_id']}").get_json()["holding_count"] == 1

        r = client.delete(f"{url}/{room['location_id']}")
        assert r.status_code == 409 and "sub-location" in json.dumps(r.get_json())
        r = client.delete(f"{url}/{shelf['location_id']}")
        assert r.status_code == 409 and "holding" in json.dumps(r.get_json())
        _patch(client, f"{_lib(org)}/records/{rid}/holdings/{hid}", {"location_id": None})
        assert client.delete(f"{url}/{shelf['location_id']}").status_code == 200
        assert client.delete(f"{url}/{room['location_id']}").status_code == 200


class TestPermissionsAndAppGate:
    def _member(self, db_session, org, keys):
        from app.models import OrganizationMembership, Role, User
        from app.services.auth_utils import generate_access_token

        slug = uuid4().hex[:8]
        role = Role(role_key=f"lib-auth-{slug}", display_name="Limited", description="", is_system=False)
        db_session.add(role)
        db_session.flush()
        for key in keys:
            _create_role_permission(db_session, role, _create_permission(db_session, key))
        user = User(email=f"lib-auth-{slug}@example.com", password_hash="x", status="active",
                    email_verified_at=datetime.now(timezone.utc))
        db_session.add(user)
        db_session.flush()
        db_session.add(OrganizationMembership(organization_id=org.organization_id, user_id=user.user_id,
                                              role="member", role_id=role.role_id, status="active"))
        db_session.commit()
        return generate_access_token(user_id=str(user.user_id), email=user.email,
                                     active_organization_id=str(org.organization_id), expires_minutes=60)

    def test_view_only_can_list_but_not_change(self, auth_setup, client, db_session):
        admin, org, _ = auth_setup
        nid = _post(admin, f"{_lib(org)}/names", {"heading": "Readable"}).get_json()["name_id"]
        viewer = AuthenticatedClient(client, self._member(db_session, org, ["library.view"]))
        assert viewer.get(f"{_lib(org)}/names").status_code == 200
        assert viewer.get(f"{_lib(org)}/subjects").status_code == 200
        assert viewer.get(f"{_lib(org)}/locations").status_code == 200
        assert viewer.post(f"{_lib(org)}/names", json={"heading": "x"}).status_code == 403
        assert viewer.patch(f"{_lib(org)}/names/{nid}", json={"heading": "x"}).status_code == 403
        assert viewer.delete(f"{_lib(org)}/names/{nid}").status_code == 403
        assert viewer.post(f"{_lib(org)}/locations", json={"name": "x"}).status_code == 403

    def test_app_disabled_refuses_every_route(self, auth_setup, db_session):
        client, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        for path in ("names", "subjects", "locations"):
            r = client.get(f"{_lib(org)}/{path}")
            assert r.status_code == 403, path
            assert "app_not_enabled" in json.dumps(r.get_json())
