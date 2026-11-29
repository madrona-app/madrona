"""Copy cataloging through the API: the sources, a search per source, adding
the chosen record (names and subjects matched to the library's own),
duplicates, failures, permissions and the app gate, and the same under RLS.

The sources are replaced with stand-ins; no test reaches the network.
"""
from __future__ import annotations

from uuid import UUID

import pytest

from app.config import get_settings
from app.services import copy_catalog as cc
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions
from tests.test_copy_catalog import OPEN_LIBRARY_ENTRY, FakeResponse, made_up_record, sru_response


@pytest.fixture(autouse=True)
def _library_enabled(auth_setup, db_session):
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()


@pytest.fixture
def sources(monkeypatch):
    """Both sources answer from a dict of canned responses keyed by source."""
    answers: dict[str, object] = {}

    def fake_get(url, params=None, timeout=None, headers=None):
        answer = answers["loc" if url == cc.LOC_SRU_URL else "openlibrary"]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(cc.requests, "get", fake_get)
    monkeypatch.setattr(get_settings(), "library_copy_catalog_sources", "loc,openlibrary")
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)
    return answers


def _cc(org_id):
    return f"/api/organizations/{org_id}/library/copy-catalog"


def _search(client, org_id, source, **query):
    qs = "&".join(f"{k}={v}" for k, v in query.items())
    return client.get(f"{_cc(org_id)}/search?source={source}&{qs}")


class TestSearch:
    def test_sources(self, auth_setup, sources, monkeypatch):
        client, org, _ = auth_setup
        r = client.get(f"{_cc(org.organization_id)}/sources")
        assert r.status_code == 200
        assert [(s["key"], s["label"]) for s in r.get_json()["sources"]] == [
            ("loc", "Library of Congress"), ("openlibrary", "Open Library"),
        ]
        monkeypatch.setattr(get_settings(), "library_copy_catalog_sources", "")
        assert client.get(f"{_cc(org.organization_id)}/sources").get_json() == {"sources": []}

    def test_each_source_on_its_own(self, auth_setup, sources):
        client, org, _ = auth_setup
        sources["loc"] = FakeResponse(content=sru_response(made_up_record()))
        sources["openlibrary"] = FakeResponse(json_data={"ISBN:9780000000002": OPEN_LIBRARY_ENTRY})
        loc = _search(client, org.organization_id, "loc", isbn="978-0-00-000000-2")
        assert loc.status_code == 200, loc.text[:300]
        (c,) = loc.get_json()["candidates"]
        assert (c["source"], c["title"], c["existing"]) == ("loc", "A made-up book", [])
        ol = _search(client, org.organization_id, "openlibrary", isbn="9780000000002").get_json()
        assert ol["candidates"][0]["source"] == "openlibrary"

    def test_records_the_library_already_has_are_flagged(self, auth_setup, sources):
        client, org, _ = auth_setup
        lib = f"/api/organizations/{org.organization_id}/library/records"
        mine = client.post(lib, json={"title": "Mine already", "isbn": "0000000000"}).get_json()
        sources["loc"] = FakeResponse(content=sru_response(made_up_record(isbn="9780000000002")))
        (c,) = _search(client, org.organization_id, "loc", isbn="9780000000002").get_json()["candidates"]
        # Held under the 10-digit form of the same ISBN.
        assert c["existing"] == [{"bib_record_id": mine["bib_record_id"], "title": "Mine already", "matched_on": "ISBN"}]

    def test_bad_query_and_failed_source(self, auth_setup, sources):
        client, org, _ = auth_setup
        r = _search(client, org.organization_id, "loc", isbn="12345")
        assert r.status_code == 422 and r.get_json()["error"]["code"] == "copy_catalog_error"
        assert _search(client, org.organization_id, "worldcat", isbn="9780000000002").status_code == 422
        sources["loc"] = FakeResponse(status=503)
        r = _search(client, org.organization_id, "loc", isbn="9780000000002")
        assert r.status_code == 502
        assert r.get_json()["error"] == {
            "code": "source_unavailable",
            "message": "The Library of Congress answered with an error (HTTP 503).",
        }


class TestAdd:
    def test_adds_the_record_with_its_names_and_subjects(self, auth_setup, sources, db_session):
        from app.models import BibRecord, LibraryName

        client, org, _ = auth_setup
        db_session.add(LibraryName(organization_id=org.organization_id, heading="Writer, Ann", lcnaf_id="n00000001"))
        db_session.commit()
        sources["loc"] = FakeResponse(content=sru_response(made_up_record()))
        (c,) = _search(client, org.organization_id, "loc", isbn="9780000000002").get_json()["candidates"]

        r = client.post(f"{_cc(org.organization_id)}/records", json={"marc": c["marc"]})
        assert r.status_code == 201, r.text[:300]
        body = r.get_json()
        assert (body["title"], body["names_matched"], body["names_added"], body["subjects_added"]) == (
            "A made-up book", 1, 0, 1,
        )
        got = client.get(f"/api/organizations/{org.organization_id}/library/records/{body['bib_record_id']}").get_json()
        assert (got["isbn"], got["lccn"], got["publisher"]) == ("9780000000002", "2001000002", "Example Press")
        assert [n["heading"] for n in got["names"]] == ["Writer, Ann"]
        assert [s["heading"] for s in got["subjects"]] == ["Examples"]
        assert got["holdings"] == []  # the source's 852 is never copied
        stored = db_session.get(BibRecord, UUID(body["bib_record_id"]))
        assert not any(next(iter(f)).startswith(("852", "9")) for f in stored.marc_json["fields"])

    def test_the_client_cannot_slip_holdings_back_in(self, auth_setup):
        client, org, _ = auth_setup
        r = client.post(f"{_cc(org.organization_id)}/records", json={"marc": made_up_record().as_dict()})
        assert r.status_code == 201
        got = client.get(f"/api/organizations/{org.organization_id}/library/records/{r.get_json()['bib_record_id']}")
        assert got.get_json()["holdings"] == []

    def test_duplicates_need_confirming(self, auth_setup):
        client, org, _ = auth_setup
        lib = f"/api/organizations/{org.organization_id}/library/records"
        mine = client.post(lib, json={"title": "Mine already", "lccn": "2001000002"}).get_json()
        marc = made_up_record(isbn=None).as_dict()
        r = client.post(f"{_cc(org.organization_id)}/records", json={"marc": marc})
        assert r.status_code == 409
        err = r.get_json()["error"]
        assert err["code"] == "duplicate"
        assert err["message"] == "The library already has “Mine already” with the same LCCN."
        assert err["details"]["existing"][0]["bib_record_id"] == mine["bib_record_id"]
        r = client.post(f"{_cc(org.organization_id)}/records", json={"marc": marc, "allow_duplicate": True})
        assert r.status_code == 201

    def test_not_a_record(self, auth_setup):
        client, org, _ = auth_setup
        r = client.post(f"{_cc(org.organization_id)}/records", json={"marc": {"leader": "x", "fields": 3}})
        assert r.status_code == 422 and r.get_json()["error"]["message"] == "That is not a MARC record."

    def test_write_restricted_title(self, auth_setup, monkeypatch):
        client, org, _ = auth_setup
        monkeypatch.setattr(
            "app.services.field_access_service.get_write_restricted_fields", lambda *a, **k: {"title"},
        )
        r = client.post(f"{_cc(org.organization_id)}/records", json={"marc": made_up_record().as_dict()})
        assert r.status_code == 422 and "title" in r.get_json()["error"]["message"]


class TestAccess:
    def test_needs_library_create(self, auth_setup, client, db_session, sources):
        _, org, _ = auth_setup
        token, _ = TestPermissions()._member(db_session, org, ["library.view"])
        viewer = AuthenticatedClient(client, token)
        assert viewer.get(f"{_cc(org.organization_id)}/sources").status_code == 403
        assert _search(viewer, org.organization_id, "loc", isbn="9780000000002").status_code == 403
        r = viewer.post(f"{_cc(org.organization_id)}/records", json={"marc": made_up_record().as_dict()})
        assert r.status_code == 403

    def test_app_gate(self, auth_setup, db_session, sources):
        client, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        assert client.get(f"{_cc(org.organization_id)}/sources").status_code == 403
        r = client.post(f"{_cc(org.organization_id)}/records", json={"marc": made_up_record().as_dict()})
        assert r.status_code == 403
