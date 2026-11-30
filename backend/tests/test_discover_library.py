"""The Library public catalog: its three switches, what a record shows and
never shows, hidden records and holdings, media, search through the index and
through the database, the portal info flag, the settings switch, the
server-rendered pages, and the same under the production database roles.
"""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest

from app.search.library import service as library_search
from tests.conftest import enable_app
from tests.test_anonymous_routes_app_role import INDEX_HTML, _as_owner, ssr_html  # noqa: F401 - fixture


def _seed(db, *, slug=None, catalog_on=True):
    """A portal with the Library catalog on: one public record with a shown
    and a hidden holding, one hidden record, and a cover."""
    from app.models import (
        BibHolding, BibItem, BibRecord, BibRecordMedia, BibRecordName, BibRecordSubject, DiscoverConfig,
        LibraryName, LibrarySubject, Media, Organization, ShelvingLocation,
    )

    org = Organization(name="Catalog Museum", slug=slug or f"cat-{uuid.uuid4().hex[:8]}", status="active", is_demo=False)
    db.add(org)
    db.flush()
    oid = org.organization_id
    enable_app(db, oid, "discover")
    enable_app(db, oid, "library")
    db.add(DiscoverConfig(organization_id=oid, library_catalog_enabled=catalog_on))
    room = ShelvingLocation(organization_id=oid, name="Reading Room", code="RR")
    store = ShelvingLocation(organization_id=oid, name="Closed Store", code="CS")
    db.add_all([room, store])
    db.flush()
    rec = BibRecord(organization_id=oid, title="A public book", statement_of_responsibility="Ann Writer",
                    publisher="Example Press", date_display="2001", date_earliest=2001, call_number="QA1",
                    notes="Includes index.", marc_json={"leader": "x", "fields": [{"999": "secret"}]})
    hidden = BibRecord(organization_id=oid, title="A hidden book", suppressed=True)
    db.add_all([rec, hidden])
    db.flush()
    name = LibraryName(organization_id=oid, heading="Writer, Ann")
    subject = LibrarySubject(organization_id=oid, heading="Examples")
    db.add_all([name, subject])
    db.flush()
    db.add(BibRecordName(organization_id=oid, bib_record_id=rec.bib_record_id, name_id=name.name_id, role="author"))
    db.add(BibRecordSubject(organization_id=oid, bib_record_id=rec.bib_record_id, subject_id=subject.subject_id))
    shown = BibHolding(organization_id=oid, bib_record_id=rec.bib_record_id, location_id=room.location_id,
                       holdings_statement="v.1-2", public_note="Ask at the desk", staff_note="STAFF-ONLY-NOTE",
                       shelving_notes="SHELVING-NOTE")
    secret = BibHolding(organization_id=oid, bib_record_id=rec.bib_record_id, location_id=store.location_id,
                        call_number="SECRET-CALL", suppressed=True)
    db.add_all([shown, secret])
    db.flush()
    db.add_all([
        BibItem(organization_id=oid, holding_id=shown.holding_id, barcode="BARCODE-1", enumeration="v.1",
                status="available", condition_note="CONDITION-NOTE",
                damaged=True, damaged_reason="DAMAGE-REASON", not_for_loan=True, not_for_loan_reason="NFL-REASON"),
        BibItem(organization_id=oid, holding_id=shown.holding_id, barcode="BARCODE-2", enumeration="v.2",
                status="checked_out", restricted=True, restricted_reason="RESTRICTED-REASON"),
        # Withdrawn while on the shelf: still "available", but no longer the library's to offer.
        BibItem(organization_id=oid, holding_id=shown.holding_id, barcode="BARCODE-3", enumeration="v.3",
                status="available", withdrawn=True, withdrawn_reason="WITHDRAWN-REASON"),
        BibItem(organization_id=oid, holding_id=secret.holding_id, barcode="BARCODE-4", status="available"),
    ])
    cover = Media(organization_id=oid, s3_key=f"orgs/{oid}/media/images/{uuid.uuid4().hex}.jpg",
                  thumbnail_s3_key=f"orgs/{oid}/media/images/{uuid.uuid4().hex}-thumb.jpg", filename="cover.jpg",
                  file_size=10, mime_type="image/jpeg", media_type="image", processing_status="completed",
                  is_published=True, alt_text="The cover")
    draft = Media(organization_id=oid, s3_key=f"orgs/{oid}/media/images/{uuid.uuid4().hex}.jpg",
                  thumbnail_s3_key=f"orgs/{oid}/media/images/{uuid.uuid4().hex}-thumb.jpg", filename="draft.jpg",
                  file_size=10, mime_type="image/jpeg", media_type="image", processing_status="completed",
                  is_published=False)
    db.add_all([cover, draft])
    db.flush()
    db.add(BibRecordMedia(bib_record_id=rec.bib_record_id, media_id=cover.media_id, is_primary=True, usage_type="cover"))
    db.add(BibRecordMedia(bib_record_id=rec.bib_record_id, media_id=draft.media_id, sort_order=1, usage_type="page"))
    db.commit()
    return SimpleNamespace(org=org, slug=org.slug, rec=rec, hidden=hidden, room=room, store=store, cover=cover)


@pytest.fixture
def catalog(db_session):
    return _seed(db_session)


def _api(slug):
    return f"/api/discover/{slug}/library"


class TestSwitches:
    def test_on(self, client, catalog):
        assert client.get(f"{_api(catalog.slug)}/records/{catalog.rec.bib_record_id}").status_code == 200

    @pytest.mark.parametrize("what", ["switch", "library", "discover", "unknown"])
    def test_any_switch_off_is_an_unknown_catalog(self, client, catalog, db_session, what):
        from app.models import DiscoverConfig

        slug = catalog.slug
        if what == "switch":
            db_session.query(DiscoverConfig).filter(DiscoverConfig.organization_id == catalog.org.organization_id) \
                .update({"library_catalog_enabled": False})
        elif what in ("library", "discover"):
            enable_app(db_session, catalog.org.organization_id, what, enabled=False)
        else:
            slug = "no-such-portal"
        db_session.commit()
        for path in (f"/records/{catalog.rec.bib_record_id}", "/search"):
            r = client.get(f"{_api(slug)}{path}")
            assert r.status_code == 404, (what, path)

    def test_portal_info_says_whether_the_catalog_is_on(self, client, catalog, db_session):
        from app.models import DiscoverConfig
        from app.services.public_cache import invalidate_org_cache

        assert client.get(f"/api/discover/{catalog.slug}/info").get_json()["library_catalog"] is True
        db_session.query(DiscoverConfig).filter(DiscoverConfig.organization_id == catalog.org.organization_id) \
            .update({"library_catalog_enabled": False})
        db_session.commit()
        invalidate_org_cache(catalog.slug)
        assert client.get(f"/api/discover/{catalog.slug}/info").get_json()["library_catalog"] is False

    def test_the_setting_round_trips(self, auth_setup):
        staff, org, _ = auth_setup
        url = f"/api/organizations/{org.organization_id}/collections/discover-config"
        assert staff.get(url).get_json()["library_catalog_enabled"] is False
        r = staff.put(url, json={"library_catalog_enabled": True})
        assert r.status_code == 200 and r.get_json()["library_catalog_enabled"] is True
        assert staff.get(url).get_json()["library_catalog_enabled"] is True


class TestRecord:
    def test_public_fields_only(self, client, catalog):
        r = client.get(f"{_api(catalog.slug)}/records/{catalog.rec.bib_record_id}")
        assert r.headers["Cache-Control"] == "public, max-age=60"
        body = r.get_json()
        assert (body["title"], body["statement_of_responsibility"], body["notes"]) == (
            "A public book", "Ann Writer", "Includes index.",
        )
        assert body["names"] == [{"heading": "Writer, Ann", "role": "author"}] and body["subjects"] == ["Examples"]
        (holding,) = body["holdings"]  # the hidden holding is left out
        assert holding == {
            "location": "Reading Room", "call_number": "QA1", "holdings_statement": "v.1-2",
            "public_note": "Ask at the desk",
            "items": [
                {"copy_number": None, "enumeration": "v.1", "chronology": None,
                 "location": "Reading Room", "temporary_location": None, "call_number": "QA1",
                 "material_type": None, "status": "available", "status_label": "Available", "restrictions": ["Library use only"],
                 "images": []},
                {"copy_number": None, "enumeration": "v.2", "chronology": None,
                 "location": "Reading Room", "temporary_location": None, "call_number": "QA1",
                 "material_type": None, "status": "checked_out", "status_label": "Checked out", "restrictions": ["Restricted access"],
                 "images": []},
            ],  # the withdrawn copy is left out; damage is for staff
        }
        text = json.dumps(body)
        for secret in ("BARCODE", "STAFF-ONLY-NOTE", "SHELVING-NOTE", "CONDITION-NOTE", "SECRET-CALL",
                       "Closed Store", "secret", "marc_json", "created_by", "REASON", "amage", "ithdrawn"):
            assert secret not in text, secret

    def test_only_published_media(self, client, catalog):
        body = client.get(f"{_api(catalog.slug)}/records/{catalog.rec.bib_record_id}").get_json()
        assert len(body["images"]) == 1
        (image,) = body["images"]
        assert image["alt_text"] == "The cover" and image["usage_type"] == "cover"
        assert str(catalog.cover.organization_id) in image["url"]

    def test_hidden_and_other_organizations_records_are_not_found(self, client, catalog, db_session):
        assert client.get(f"{_api(catalog.slug)}/records/{catalog.hidden.bib_record_id}").status_code == 404
        other = _seed(db_session)
        r = client.get(f"{_api(catalog.slug)}/records/{other.rec.bib_record_id}")
        assert r.status_code == 404


class TestSearch:
    def test_through_the_index_with_the_public_audience(self, client, catalog, db_session, monkeypatch):
        other = _seed(db_session)
        seen = {}

        def fake_search(params, org_id, audience):
            seen.update(params=params, org=org_id, audience=audience)
            # The index might still hold a record hidden a moment ago, or be
            # handed an id from elsewhere; neither is shown.
            ids = [str(catalog.rec.bib_record_id), str(catalog.hidden.bib_record_id), str(other.rec.bib_record_id)]
            return {"ids": ids, "total": 1, "facets": {"language": [{"value": "English", "count": 1}]}}

        monkeypatch.setattr(library_search, "search", fake_search)
        r = client.get(f"{_api(catalog.slug)}/search?q=book&subject=Examples&available=true")
        body = r.get_json()
        assert seen["audience"] == "public" and seen["org"] == catalog.org.organization_id
        assert seen["params"].subject == ["Examples"] and seen["params"].available is True
        assert [i["title"] for i in body["items"]] == ["A public book"]
        (item,) = body["items"]
        assert (item["copies"], item["available"]) == (2, 1)  # the hidden holding's copy is not counted
        assert item["cover_url"] and body["facets"]["language"] == [{"value": "English", "count": 1}]
        assert r.headers["Cache-Control"] == "public, max-age=60"

    def test_through_the_database(self, client, catalog):
        def titles(query):
            body = client.get(f"{_api(catalog.slug)}/search?{query}").get_json()
            assert body["facets"] is None
            return [i["title"] for i in body["items"]]

        assert titles("q=book") == ["A public book"]  # never the hidden one
        assert titles("q=hidden") == []
        assert titles("q=Writer") == ["A public book"]
        assert titles("subject=Examples") == ["A public book"]
        assert titles("location=Reading%20Room") == ["A public book"]
        assert titles("location=Closed%20Store") == []  # only a hidden holding is there
        assert titles("available=true") == ["A public book"]
        assert titles("year_from=2002") == []

    def test_limits(self, client, catalog):
        assert client.get(f"{_api(catalog.slug)}/search?limit=51").status_code == 422
        assert client.get(f"{_api(catalog.slug)}/search?sort=random").status_code == 422


class TestPages:
    def test_catalog_and_record_pages(self, client, catalog, ssr_html):  # noqa: F811 - fixture
        page = client.get(f"/c/{catalog.slug}/library")
        assert page.status_code == 200
        assert "<title>Library catalog | Catalog Museum</title>" in page.text
        record = client.get(f"/c/{catalog.slug}/library/{catalog.rec.bib_record_id}")
        assert record.status_code == 200
        assert "<title>A public book | Catalog Museum</title>" in record.text
        assert 'property="og:description" content="Ann Writer · Example Press, 2001"' in record.text
        assert 'property="og:image"' in record.text

    def test_hidden_record_and_catalog_off_are_404(self, client, catalog, db_session, ssr_html):  # noqa: F811
        from app.models import DiscoverConfig

        r = client.get(f"/c/{catalog.slug}/library/{catalog.hidden.bib_record_id}")
        assert r.status_code == 404 and 'name="robots" content="noindex"' in r.text
        assert client.get(f"/c/{catalog.slug}/library/not-a-uuid").status_code == 404
        db_session.query(DiscoverConfig).filter(DiscoverConfig.organization_id == catalog.org.organization_id) \
            .update({"library_catalog_enabled": False})
        db_session.commit()
        assert client.get(f"/c/{catalog.slug}/library").status_code == 404
        assert client.get(f"/c/{catalog.slug}/library/{catalog.rec.bib_record_id}").status_code == 404


class TestUnderTheProductionRoles:
    def test_routes_work_as_the_app_role(self, rls_client, rls_db_session, ssr_html):  # noqa: F811
        """These routes read on the owner session, like the rest of the portal;
        under the app role with no organization context they would see nothing."""
        with _as_owner(rls_db_session) as db:
            seeded = _seed(db)
        api = _api(seeded.slug)
        r = rls_client.get(f"{api}/records/{seeded.rec.bib_record_id}")
        assert r.status_code == 200, r.text[:300]
        assert [i["title"] for i in rls_client.get(f"{api}/search?q=book").get_json()["items"]] == ["A public book"]
        assert rls_client.get(f"/c/{seeded.slug}/library/{seeded.rec.bib_record_id}").status_code == 200
        assert INDEX_HTML.split("<title>")[0] in rls_client.get(f"/c/{seeded.slug}/library").text
