"""Library catalog: bibliographic records, holdings, items, and their name and
subject links to the library's own authorities. API round trip, validation,
permissions, the Library app gate and field-level restrictions."""
import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from tests.conftest import AuthenticatedClient, _create_permission, _create_role_permission, enable_app


def _base(org):
    return f"/api/organizations/{org.organization_id}/library/records"


@pytest.fixture(autouse=True)
def _library_enabled(auth_setup, db_session):
    """Every test here runs in an organization with the Library app on."""
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _patch(client, url, body):
    return client.patch(url, data=json.dumps(body), content_type="application/json")


def _record(client, org, **fields):
    body = {"title": "Working Alone and Weaving Together", **fields}
    resp = _post(client, _base(org), body)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def _location(db_session, org, name="Range 4", parent=None):
    from app.models import ShelvingLocation

    loc = ShelvingLocation(organization_id=org.organization_id, name=name, code=f"L{uuid4().hex[:6]}",
                           parent_id=parent.location_id if parent else None)
    db_session.add(loc)
    db_session.flush()
    return loc


def _name(db_session, org, heading, **kw):
    from app.models import LibraryName

    name = LibraryName(organization_id=org.organization_id, heading=heading, **kw)
    db_session.add(name)
    db_session.flush()
    return name


def _subject(db_session, org, heading, **kw):
    from app.models import LibrarySubject

    subject = LibrarySubject(organization_id=org.organization_id, heading=heading, **kw)
    db_session.add(subject)
    db_session.flush()
    return subject


class TestRoundTrip:
    def test_record_holdings_items_subjects_names(self, auth_setup, db_session):
        client, org, _ = auth_setup
        from app.models import LibraryName, LibrarySubject

        stacks = _location(db_session, org, name="Stacks")
        loc = _location(db_session, org, name="Range 4", parent=stacks)
        author = _name(db_session, org, "Whitfield, Eleanor R.", lcnaf_id="n50000001")
        narrator = _name(db_session, org, "Reader, Ray")
        subject = _subject(db_session, org, "Blind -- Civil rights", authority_id="sh85014899")
        db_session.commit()

        rec = _record(
            client, org,
            record_type="braille",
            subtitle=" A history of the National Association of Handweavers ",
            statement_of_responsibility="Eleanor Whitfield",
            place="Baltimore", publisher="National Association of Handweavers",
            date_display="1990", date_earliest=1990, date_latest=1990,
            extent="12 volumes of braille", language="English",
            isbn="9780000000001", call_number="TT848 .W55 1990",
            notes="",
        )
        rid = rec["bib_record_id"]
        assert rec["record_type"] == "braille"
        assert rec["subtitle"] == "A history of the National Association of Handweavers"
        assert rec["notes"] is None
        assert rec["holdings"] == [] and rec["subjects"] == [] and rec["names"] == []

        # Holding at a location, with two items.
        r = _post(client, f"{_base(org)}/{rid}/holdings", {
            "location_id": str(loc.location_id),
            "call_number": "Whitfield TT848 .W55",
            "holdings_statement": "v.1-12",
        })
        assert r.status_code == 201, r.get_json()
        holding = r.get_json()
        hid = holding["holding_id"]
        assert holding["location_name"] == "Stacks, Range 4"
        assert holding["location_code"] == loc.code

        items_url = f"{_base(org)}/{rid}/holdings/{hid}/items"
        r = _post(client, items_url, {"barcode": "T0001", "enumeration": "v.1", "copy_number": "1"})
        assert r.status_code == 201, r.get_json()
        item1 = r.get_json()
        assert item1["status"] == "available"
        r = _post(client, items_url, {"barcode": "T0002", "enumeration": "v.2", "status": "in_processing"})
        assert r.status_code == 201, r.get_json()
        assert r.get_json()["media_count"] == 0
        # An item without a barcode is allowed, and two of them do not collide.
        assert _post(client, items_url, {"enumeration": "v.3"}).status_code == 201
        assert _post(client, items_url, {"enumeration": "v.4", "barcode": ""}).status_code == 201

        # Edit an item.
        r = _patch(client, f"{items_url}/{item1['item_id']}", {"status": "missing", "condition_note": "Dots worn"})
        assert r.status_code == 200
        assert r.get_json()["status"] == "missing"

        # Subjects and names.
        r = _post(client, f"{_base(org)}/{rid}/subjects", {"subject_id": str(subject.subject_id)})
        assert r.status_code == 201, r.get_json()
        assert r.get_json()["heading"] == "Blind -- Civil rights"
        assert r.get_json()["vocabulary"] == "lcsh"
        assert _post(client, f"{_base(org)}/{rid}/subjects", {"subject_id": str(subject.subject_id)}).status_code == 409
        r = _post(client, f"{_base(org)}/{rid}/names", {"name_id": str(author.name_id), "role": "author"})
        assert r.status_code == 201
        assert r.get_json()["heading"] == "Whitfield, Eleanor R."
        r = _post(client, f"{_base(org)}/{rid}/names", {"name_id": str(narrator.name_id), "role": "narrator"})
        assert r.status_code == 201
        narrator_link = r.get_json()["link_id"]
        assert _post(client, f"{_base(org)}/{rid}/names", {"name_id": str(author.name_id), "role": "author"}).status_code == 409
        # Same person in another role is fine.
        assert _post(client, f"{_base(org)}/{rid}/names", {"name_id": str(author.name_id), "role": "editor"}).status_code == 201

        got = client.get(f"{_base(org)}/{rid}").get_json()
        assert got["holding_count"] == 1
        assert got["item_count"] == 4
        assert [i["enumeration"] for i in got["holdings"][0]["items"]] == ["v.1", "v.2", "v.3", "v.4"]
        assert [n["role"] for n in got["names"]] == ["author", "narrator", "editor"]
        assert got["subjects"][0]["authority_id"] == "sh85014899"

        # Remove a name.
        assert client.delete(f"{_base(org)}/{rid}/names/{narrator_link}").status_code == 200
        assert client.delete(f"{_base(org)}/{rid}/names/{narrator_link}").status_code == 404

        # Partial update leaves other fields alone.
        r = _patch(client, f"{_base(org)}/{rid}", {"edition": "Braille edition"})
        assert r.status_code == 200
        assert r.get_json()["edition"] == "Braille edition"
        assert r.get_json()["publisher"] == "National Association of Handweavers"

        # Update and remove the holding (its items go with it).
        r = _patch(client, f"{_base(org)}/{rid}/holdings/{hid}", {"public_note": "Ask at the desk"})
        assert r.status_code == 200 and r.get_json()["public_note"] == "Ask at the desk"
        assert len(r.get_json()["items"]) == 4
        assert client.delete(f"{items_url}/{item1['item_id']}").status_code == 200
        assert client.delete(f"{_base(org)}/{rid}/holdings/{hid}").status_code == 200
        assert client.get(f"{_base(org)}/{rid}").get_json()["item_count"] == 0

        # Delete the record; the names and subjects it used survive.
        assert client.delete(f"{_base(org)}/{rid}").status_code == 200
        assert client.get(f"{_base(org)}/{rid}").status_code == 404
        db_session.expire_all()
        assert db_session.get(LibrarySubject, subject.subject_id) is not None
        assert db_session.get(LibraryName, author.name_id) is not None


class TestSearch:
    def test_filters_text_query_and_pagination(self, auth_setup):
        client, org, _ = auth_setup
        braille = _record(client, org, title="Braille Review 1957", record_type="serial", issn="1234-5679")
        _record(client, org, title="Kitchen Book: Stories", record_type="large_print", statement_of_responsibility="Mark Mason", call_number="PS3563 .A9")
        _record(client, org, title="Audio history", record_type="audio", isbn="9781234567897")
        hid = _post(client, f"{_base(org)}/{braille['bib_record_id']}/holdings", {"call_number": "LOCAL-BR-57"}).get_json()["holding_id"]
        _post(client, f"{_base(org)}/{braille['bib_record_id']}/holdings/{hid}/items", {"barcode": "BC-7788"})

        def titles(qs):
            resp = client.get(f"{_base(org)}{qs}")
            assert resp.status_code == 200, resp.get_json()
            return [r["title"] for r in resp.get_json()["items"]]

        assert titles("") == ["Audio history", "Braille Review 1957", "Kitchen Book: Stories"]
        assert titles("?record_type=large_print") == ["Kitchen Book: Stories"]
        assert titles("?q=mason") == ["Kitchen Book: Stories"]          # responsibility
        assert titles("?q=9781234567897") == ["Audio history"]          # ISBN
        assert titles("?q=1234-5679") == ["Braille Review 1957"]       # ISSN
        assert titles("?q=PS3563") == ["Kitchen Book: Stories"]          # record call number
        assert titles("?q=LOCAL-BR") == ["Braille Review 1957"]        # holding call number
        assert titles("?q=BC-7788") == ["Braille Review 1957"]         # item barcode
        assert titles("?q=review&record_type=audio") == []
        assert titles("?q=100%25") == []                                # % is literal

        page = client.get(f"{_base(org)}?limit=2&offset=2").get_json()
        assert page["total"] == 3 and page["limit"] == 2 and page["offset"] == 2
        assert [r["title"] for r in page["items"]] == ["Kitchen Book: Stories"]
        listed = client.get(f"{_base(org)}?q=review").get_json()["items"][0]
        assert listed["holding_count"] == 1 and listed["item_count"] == 1
        assert client.get(f"{_base(org)}?record_type=nonsense").status_code == 422


class TestValidation:
    def test_title_required_and_type_checked(self, auth_setup):
        client, org, _ = auth_setup
        assert _post(client, _base(org), {}).status_code == 422
        assert _post(client, _base(org), {"title": "   "}).status_code == 422
        assert _post(client, _base(org), {"title": "A", "record_type": "scroll"}).status_code == 422
        rid = _record(client, org)["bib_record_id"]
        assert _patch(client, f"{_base(org)}/{rid}", {"title": ""}).status_code == 422
        assert _patch(client, f"{_base(org)}/{rid}", {"record_type": None}).status_code == 422

    def test_years_in_order(self, auth_setup):
        client, org, _ = auth_setup
        assert _post(client, _base(org), {"title": "A", "date_earliest": 1990, "date_latest": 1980}).status_code == 422
        rid = _record(client, org, date_earliest=1990)["bib_record_id"]
        assert _patch(client, f"{_base(org)}/{rid}", {"date_latest": 1980}).status_code == 422

    def test_unknown_fields_rejected(self, auth_setup):
        client, org, _ = auth_setup
        assert _post(client, _base(org), {"title": "A", "organization_id": str(uuid4())}).status_code == 422
        assert _post(client, _base(org), {"title": "A", "marc_json": {}}).status_code == 422

    def test_barcode_unique_per_org(self, auth_setup):
        client, org, _ = auth_setup
        rid = _record(client, org)["bib_record_id"]
        hid = _post(client, f"{_base(org)}/{rid}/holdings", {}).get_json()["holding_id"]
        url = f"{_base(org)}/{rid}/holdings/{hid}/items"
        assert _post(client, url, {"barcode": "X1"}).status_code == 201
        assert _post(client, url, {"barcode": "X1"}).status_code == 409
        # Also across records in the same org.
        rid2 = _record(client, org, title="Other")["bib_record_id"]
        hid2 = _post(client, f"{_base(org)}/{rid2}/holdings", {}).get_json()["holding_id"]
        url2 = f"{_base(org)}/{rid2}/holdings/{hid2}/items"
        assert _post(client, url2, {"barcode": "X1"}).status_code == 409
        other = _post(client, url2, {"barcode": "X2"}).get_json()
        assert _patch(client, f"{url2}/{other['item_id']}", {"barcode": "X1"}).status_code == 409

    def test_item_status_and_role_checked(self, auth_setup, db_session):
        client, org, _ = auth_setup

        rid = _record(client, org)["bib_record_id"]
        hid = _post(client, f"{_base(org)}/{rid}/holdings", {}).get_json()["holding_id"]
        assert _post(client, f"{_base(org)}/{rid}/holdings/{hid}/items", {"status": "on_loan"}).status_code == 422
        person = _name(db_session, org, "P")
        db_session.commit()
        assert _post(client, f"{_base(org)}/{rid}/names", {"name_id": str(person.name_id), "role": "ghost"}).status_code == 422

    def test_references_must_belong_to_the_org(self, auth_setup):
        client, org, _ = auth_setup
        rid = _record(client, org)["bib_record_id"]
        assert _post(client, f"{_base(org)}/{rid}/holdings", {"location_id": str(uuid4())}).status_code == 400
        assert _post(client, f"{_base(org)}/{rid}/subjects", {"subject_id": str(uuid4())}).status_code == 404
        assert _post(client, f"{_base(org)}/{rid}/names", {"name_id": str(uuid4())}).status_code == 404

    def test_collections_records_are_not_library_references(self, auth_setup, db_session):
        """Library is its own model: a Collections location, person or subject
        is not something a library record can point at."""
        from app.models import Constituent, Location, SubjectAuthority

        client, org, _ = auth_setup
        loc = Location(organization_id=org.organization_id, name="Vault", code="V1", path="Vault", location_type="room")
        person = Constituent(organization_id=org.organization_id, constituent_type="person", name="Donor")
        subject = SubjectAuthority(organization_id=org.organization_id, preferred_term="Paintings")
        db_session.add_all([loc, person, subject])
        db_session.commit()
        rid = _record(client, org)["bib_record_id"]
        assert _post(client, f"{_base(org)}/{rid}/holdings", {"location_id": str(loc.location_id)}).status_code == 400
        assert _post(client, f"{_base(org)}/{rid}/names", {"name_id": str(person.constituent_id)}).status_code == 404
        assert _post(client, f"{_base(org)}/{rid}/subjects", {"subject_id": str(subject.authority_id)}).status_code == 404
        hid = _post(client, f"{_base(org)}/{rid}/holdings", {}).get_json()["holding_id"]
        # The old item field is gone, and rejected rather than ignored.
        assert _post(client, f"{_base(org)}/{rid}/holdings/{hid}/items",
                     {"collection_object_id": str(uuid4())}).status_code == 422

    def test_nested_ids_must_match_their_parent(self, auth_setup):
        client, org, _ = auth_setup
        rid1 = _record(client, org)["bib_record_id"]
        rid2 = _record(client, org, title="Second")["bib_record_id"]
        hid1 = _post(client, f"{_base(org)}/{rid1}/holdings", {}).get_json()["holding_id"]
        hid2 = _post(client, f"{_base(org)}/{rid2}/holdings", {}).get_json()["holding_id"]
        item = _post(client, f"{_base(org)}/{rid1}/holdings/{hid1}/items", {}).get_json()
        # Holding 1 addressed through record 2: not found.
        assert _patch(client, f"{_base(org)}/{rid2}/holdings/{hid1}", {"public_note": "x"}).status_code == 404
        # Item of holding 1 addressed through holding 2: not found.
        assert client.delete(f"{_base(org)}/{rid2}/holdings/{hid2}/items/{item['item_id']}").status_code == 404


class TestPermissions:
    def _member(self, db_session, org, keys):
        from app.models import OrganizationMembership, Role, User
        from app.services.auth_utils import generate_access_token

        slug = uuid4().hex[:8]
        role = Role(role_key=f"limited-{slug}", display_name="Limited", description="", is_system=False)
        db_session.add(role)
        db_session.flush()
        for key in keys:
            _create_role_permission(db_session, role, _create_permission(db_session, key))
        user = User(
            email=f"limited-{slug}@example.com", password_hash="x", status="active",
            email_verified_at=datetime.now(timezone.utc),
        )
        db_session.add(user)
        db_session.flush()
        db_session.add(OrganizationMembership(
            organization_id=org.organization_id, user_id=user.user_id,
            role="member", role_id=role.role_id, status="active",
        ))
        db_session.commit()
        token = generate_access_token(
            user_id=str(user.user_id), email=user.email,
            active_organization_id=str(org.organization_id), expires_minutes=60,
        )
        return token, role

    def test_view_only_can_read_but_not_write(self, auth_setup, client, db_session):
        admin, org, _ = auth_setup
        rid = _record(admin, org)["bib_record_id"]
        hid = _post(admin, f"{_base(org)}/{rid}/holdings", {}).get_json()["holding_id"]

        token, _ = self._member(db_session, org, ["library.view"])
        viewer = AuthenticatedClient(client, token)
        assert viewer.get(_base(org)).status_code == 200
        assert viewer.get(f"{_base(org)}/{rid}").status_code == 200
        assert _post(viewer, _base(org), {"title": "B"}).status_code == 403
        assert _patch(viewer, f"{_base(org)}/{rid}", {"edition": "x"}).status_code == 403
        assert _post(viewer, f"{_base(org)}/{rid}/holdings", {}).status_code == 403
        assert _post(viewer, f"{_base(org)}/{rid}/holdings/{hid}/items", {}).status_code == 403
        assert viewer.delete(f"{_base(org)}/{rid}").status_code == 403

    def test_edit_without_delete_cannot_delete_record(self, auth_setup, client, db_session):
        admin, org, _ = auth_setup
        rid = _record(admin, org)["bib_record_id"]
        token, _ = self._member(db_session, org, ["library.view", "library.edit"])
        editor = AuthenticatedClient(client, token)
        assert _patch(editor, f"{_base(org)}/{rid}", {"edition": "2nd"}).status_code == 200
        assert _post(editor, _base(org), {"title": "B"}).status_code == 403
        assert editor.delete(f"{_base(org)}/{rid}").status_code == 403

    def test_without_library_view_nothing_is_readable(self, auth_setup, client, db_session):
        _, org, _ = auth_setup
        token, _ = self._member(db_session, org, ["use_requests.view"])
        outsider = AuthenticatedClient(client, token)
        assert outsider.get(_base(org)).status_code == 403

    def test_collections_permissions_alone_do_not_open_the_library(self, auth_setup, client, db_session):
        _, org, _ = auth_setup
        token, _ = self._member(db_session, org, ["collections.view", "collections.edit"])
        curator = AuthenticatedClient(client, token)
        assert curator.get(_base(org)).status_code == 403


class TestAppGate:
    """The Library app being off closes its API, not just its navigation."""

    def test_app_disabled_refuses_every_route(self, auth_setup, db_session):
        admin, org, _ = auth_setup
        rid = _record(admin, org)["bib_record_id"]
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()

        for resp in (
            admin.get(_base(org)),
            admin.get(f"{_base(org)}/{rid}"),
            _post(admin, _base(org), {"title": "B"}),
            _patch(admin, f"{_base(org)}/{rid}", {"edition": "2nd"}),
            admin.delete(f"{_base(org)}/{rid}"),
        ):
            assert resp.status_code == 403, resp.get_json()
            assert resp.get_json()["error"]["code"] == "app_not_enabled"

    def test_org_without_the_app_row_is_refused(self, auth_setup, db_session):
        from app.models import Application, OrganizationApplication

        admin, org, _ = auth_setup
        lib = db_session.query(Application).filter_by(key="library").one()
        db_session.query(OrganizationApplication).filter_by(
            organization_id=org.organization_id, application_id=lib.application_id,
        ).delete()
        db_session.commit()
        resp = admin.get(_base(org))
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "app_not_enabled"

    def test_old_collections_path_is_gone(self, auth_setup):
        admin, org, _ = auth_setup
        old = f"/api/organizations/{org.organization_id}/collections/library/records"
        assert admin.get(old).status_code == 404


class TestFieldLevelRestrictions:
    """Field policies with entity_type 'bib_record' apply like object fields:
    hidden fields are left out of responses, read-only fields are ignored on
    write."""

    def test_hidden_and_read_only_fields(self, auth_setup, client, db_session):
        from app.models import Application, FieldAccessPolicy, RoleFieldAccess

        admin, org, _ = auth_setup
        app_row = db_session.query(Application).filter_by(key="library").one()
        hidden = FieldAccessPolicy(
            application_id=app_row.application_id, entity_type="bib_record", field_path="notes",
            policy_type="internal", display_name="Staff notes", default_visible=False,
        )
        read_only = FieldAccessPolicy(
            application_id=app_row.application_id, entity_type="bib_record", field_path="call_number",
            policy_type="restricted", display_name="Call number", default_visible=True,
        )
        db_session.add_all([hidden, read_only])
        db_session.commit()

        rid = _record(admin, org, notes="Donated by the estate", call_number="HV1")["bib_record_id"]

        token, role = TestPermissions()._member(
            db_session, org, ["library.view", "library.create", "library.edit"],
        )
        db_session.add(RoleFieldAccess(
            organization_id=org.organization_id, role_id=role.role_id, policy_id=read_only.policy_id,
            can_view=True, can_edit=False,
        ))
        db_session.commit()
        intern = AuthenticatedClient(client, token)

        got = intern.get(f"{_base(org)}/{rid}").get_json()
        assert "notes" not in got
        assert got["call_number"] == "HV1"
        assert set(got["_restricted_fields"]) == {"notes"}
        listed = intern.get(_base(org)).get_json()["items"][0]
        assert "notes" not in listed

        r = _patch(intern, f"{_base(org)}/{rid}", {"call_number": "CHANGED", "notes": "CHANGED", "edition": "2nd"})
        assert r.status_code == 200
        full = admin.get(f"{_base(org)}/{rid}").get_json()
        assert full["call_number"] == "HV1"
        assert full["notes"] == "Donated by the estate"
        assert full["edition"] == "2nd"

        created = _post(intern, _base(org), {"title": "New", "call_number": "X", "notes": "Y"}).get_json()
        full = admin.get(f"{_base(org)}/{created['bib_record_id']}").get_json()
        assert full["call_number"] is None and full["notes"] is None


class TestMedia:
    """Record and item media: one join table per entity, like every app."""

    def _media(self, db_session, org_id, filename="cover.jpg"):
        from app.models import Media

        media = Media(
            organization_id=org_id, s3_key=f"orgs/{org_id}/media/{uuid4().hex}.jpg", filename=filename,
            file_size=10, mime_type="image/jpeg", media_type="image", processing_status="completed",
            thumbnail_s3_key=f"orgs/{org_id}/media/thumbs/{uuid4().hex}.jpg",
        )
        db_session.add(media)
        db_session.commit()
        return media

    def test_record_media_link_primary_update_unlink(self, auth_setup, db_session):
        client, org, _ = auth_setup
        rid = _record(client, org)["bib_record_id"]
        url = f"{_base(org)}/{rid}/media"
        cover = self._media(db_session, org.organization_id, "cover.jpg")
        title_page = self._media(db_session, org.organization_id, "title.jpg")

        assert client.get(url).get_json() == {"media": [], "count": 0}
        # The first file linked becomes primary.
        r = _post(client, url, {"media_id": str(cover.media_id), "usage_type": "cover"})
        assert r.status_code == 201, r.get_json()
        assert r.get_json()["data"]["is_primary"] is True
        r = _post(client, url, {"media_id": str(title_page.media_id), "usage_type": "title_page", "sort_order": 1})
        assert r.status_code == 201 and r.get_json()["data"]["is_primary"] is False
        assert _post(client, url, {"media_id": str(cover.media_id)}).status_code == 409

        listed = client.get(url).get_json()
        assert listed["count"] == 2
        assert [(m["filename"], m["is_primary"], m["usage_type"]) for m in listed["media"]] == [
            ("cover.jpg", True, "cover"), ("title.jpg", False, "title_page"),
        ]
        assert listed["media"][0]["thumbnail_url"]

        r = _patch(client, f"{url}/{title_page.media_id}", {"caption_override": "Title page, v.1"})
        assert r.status_code == 200 and r.get_json()["caption_override"] == "Title page, v.1"

        assert client.put(f"{url}/{title_page.media_id}/primary").status_code == 200
        primaries = [m["filename"] for m in client.get(url).get_json()["media"] if m["is_primary"]]
        assert primaries == ["title.jpg"]

        # Unlinking the primary promotes the next one.
        assert client.delete(f"{url}/{title_page.media_id}").status_code == 200
        assert [(m["filename"], m["is_primary"]) for m in client.get(url).get_json()["media"]] == [("cover.jpg", True)]
        assert client.delete(f"{url}/{title_page.media_id}").status_code == 404

        # Deleting the record removes its links, not the media file.
        assert client.delete(f"{_base(org)}/{rid}").status_code == 200
        from app.models import BibRecordMedia, Media

        db_session.expire_all()
        assert db_session.get(Media, cover.media_id) is not None
        assert db_session.query(BibRecordMedia).filter_by(media_id=cover.media_id).count() == 0

    def test_item_media(self, auth_setup, db_session):
        client, org, _ = auth_setup
        rid = _record(client, org)["bib_record_id"]
        hid = _post(client, f"{_base(org)}/{rid}/holdings", {}).get_json()["holding_id"]
        iid = _post(client, f"{_base(org)}/{rid}/holdings/{hid}/items", {"barcode": "M1"}).get_json()["item_id"]
        url = f"{_base(org)}/{rid}/holdings/{hid}/items/{iid}/media"
        plate = self._media(db_session, org.organization_id, "bookplate.jpg")

        r = _post(client, url, {"media_id": str(plate.media_id), "usage_type": "bookplate"})
        assert r.status_code == 201, r.get_json()
        assert [m["filename"] for m in client.get(url).get_json()["media"]] == ["bookplate.jpg"]
        got = client.get(f"{_base(org)}/{rid}").get_json()
        assert got["holdings"][0]["items"][0]["media_count"] == 1
        # Usage types are per entity: "cover" belongs to records, not copies.
        other = self._media(db_session, org.organization_id, "x.jpg")
        assert _post(client, url, {"media_id": str(other.media_id), "usage_type": "cover"}).status_code == 422
        assert _patch(client, f"{url}/{plate.media_id}", {"usage_type": "title_page"}).status_code == 422
        assert client.delete(f"{url}/{plate.media_id}").status_code == 200

    def test_media_must_belong_to_the_org(self, auth_setup, db_session):
        from app.models import Organization

        client, org, _ = auth_setup
        other = Organization(name="Other", slug=f"o-{uuid4().hex[:8]}", status="active")
        db_session.add(other)
        db_session.commit()
        foreign = self._media(db_session, other.organization_id, "foreign.jpg")
        rid = _record(client, org)["bib_record_id"]
        assert _post(client, f"{_base(org)}/{rid}/media", {"media_id": str(foreign.media_id)}).status_code == 404
        assert _post(client, f"{_base(org)}/{rid}/media", {"media_id": str(uuid4())}).status_code == 404
        assert _post(client, f"{_base(org)}/{rid}/media", {"media_id": "not-a-uuid"}).status_code in (400, 422)

    def test_media_routes_need_library_edit(self, auth_setup, client, db_session):
        admin, org, _ = auth_setup
        rid = _record(admin, org)["bib_record_id"]
        media = self._media(db_session, org.organization_id)
        token, _ = TestPermissions()._member(db_session, org, ["library.view"])
        viewer = AuthenticatedClient(client, token)
        assert viewer.get(f"{_base(org)}/{rid}/media").status_code == 200
        assert viewer.post(f"{_base(org)}/{rid}/media", json={"media_id": str(media.media_id)}).status_code == 403
