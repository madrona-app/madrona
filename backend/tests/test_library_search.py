"""Library search: the documents, the staff and public queries, the index
following every commit, the staff list through the index and its database
fallback, hiding from the public catalog, and the reindex route.

OpenSearch itself is stood in for: ``push`` and ``search`` are captured or
faked. tests/test_library_search_opensearch.py runs the same queries against a
real OpenSearch when one is configured.
"""
from __future__ import annotations

from uuid import UUID

import pytest

from app.search.library import query_builder as qb
from app.search.library import service as library_search
from tests.conftest import enable_app


@pytest.fixture(autouse=True)
def _library_enabled(auth_setup, db_session):
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()


@pytest.fixture
def index(monkeypatch):
    """Pretend OpenSearch is up and capture what would be sent to it."""
    sent: list[tuple[list[dict], list[tuple[str, str]]]] = []
    monkeypatch.setattr(library_search, "is_available", lambda: True)
    monkeypatch.setattr(library_search, "push", lambda docs, deleted: sent.append((docs, deleted)))
    return sent


def _base(org):
    return f"/api/organizations/{org.organization_id}/library"


def _record(client, org, **body):
    r = client.post(f"{_base(org)}/records", json={"title": "A made-up book", **body})
    assert r.status_code == 201, r.text[:300]
    return r.get_json()


def _seed(client, org, db_session):
    """A record with a name, a subject, a public holding with two copies under a
    room in a building, and a hidden holding with one copy."""
    from app.models import ShelvingLocation

    building = ShelvingLocation(organization_id=org.organization_id, name="Main", code="MAIN")
    db_session.add(building)
    db_session.flush()
    room = ShelvingLocation(organization_id=org.organization_id, name="Reading Room", code="RR", parent_id=building.location_id)
    store = ShelvingLocation(organization_id=org.organization_id, name="Store", code="ST")
    db_session.add_all([room, store])
    db_session.commit()
    rec = _record(client, org, isbn="0262033844", call_number="QA1 .W7", language="English",
                  date_earliest=2001, notes="Includes index.", record_type="book")
    rid = rec["bib_record_id"]
    names = client.post(f"{_base(org)}/names", json={"heading": "Writer, Ann", "name_type": "personal"}).get_json()
    subjects = client.post(f"{_base(org)}/subjects", json={"heading": "Examples", "subject_type": "topical",
                                                          "vocabulary": "lcsh"}).get_json()
    assert client.post(f"{_base(org)}/records/{rid}/names", json={"name_id": names["name_id"], "role": "author"}).status_code == 201
    assert client.post(f"{_base(org)}/records/{rid}/subjects", json={"subject_id": subjects["subject_id"]}).status_code == 201
    shown = client.post(f"{_base(org)}/records/{rid}/holdings", json={
        "location_id": str(room.location_id), "call_number": "QA1 .W7 c.1", "staff_note": "Check binding"}).get_json()
    hidden = client.post(f"{_base(org)}/records/{rid}/holdings", json={
        "location_id": str(store.location_id), "call_number": "STORE 99", "suppressed": True}).get_json()
    for holding, barcode, status in ((shown, "B-1", "available"), (shown, "B-2", "on_loan"), (hidden, "B-3", "available")):
        r = client.post(f"{_base(org)}/records/{rid}/holdings/{holding['holding_id']}/items",
                        json={"barcode": barcode, "status": status})
        assert r.status_code == 201, r.text[:300]
    return rid, names["name_id"], building.location_id


class TestDocument:
    def test_fields_and_the_public_counterparts(self, auth_setup, db_session):
        from app.search.library.transformer import build_documents

        client, org, _ = auth_setup
        rid, _, _ = _seed(client, org, db_session)
        (doc,) = build_documents(db_session, [UUID(rid)])
        assert doc["identifiers"] == ["0262033844", "9780262033848"]  # both ISBN forms
        assert doc["names"] == ["Writer, Ann"] and doc["subjects"] == ["Examples"]
        assert doc["locations"] == ["Main", "Main, Reading Room", "Store"]  # a room also counts under its building
        assert doc["public_locations"] == ["Main", "Main, Reading Room"]  # the hidden holding's store is left out
        assert doc["call_numbers"] == ["QA1 .W7", "QA1 .W7 c.1", "STORE 99"]
        assert doc["public_call_numbers"] == ["QA1 .W7", "QA1 .W7 c.1"]
        assert doc["barcodes"] == ["B-1", "B-2", "B-3"] and doc["staff_text"] == "Check binding"
        assert (doc["item_count"], doc["available_count"], doc["public_available_count"]) == (3, 2, 1)
        assert (doc["date_earliest"], doc["date_latest"]) == (2001, 2001)  # one year counts at both ends
        assert doc["suppressed"] is False and doc["has_cover"] is False


class TestQueries:
    def test_public_never_reaches_hidden_or_staff_only_fields(self):
        params = qb.LibrarySearchParams(q="ann", location=["Main"], available=True)
        public = qb.build(params, "org-1", "public")
        filters = public["query"]["bool"]["filter"]
        assert {"term": {"suppressed": False}} in filters
        assert {"terms": {"public_locations": ["Main"]}} in filters
        assert {"range": {"public_available_count": {"gt": 0}}} in filters
        text = repr(public)
        assert "barcodes" not in text and "staff_text" not in text and "'call_numbers" not in text
        assert public["aggs"]["location"] == {"terms": {"field": "public_locations", "size": 30}}

        staff = qb.build(params, "org-1", "staff")
        assert {"term": {"suppressed": False}} not in staff["query"]["bool"]["filter"]
        assert "barcodes" in repr(staff) and "staff_text" in repr(staff)

    def test_identifiers_match_both_isbn_forms(self):
        should = qb.build(qb.LibrarySearchParams(q="978-0-262-03384-8"), "o", "public")["query"]["bool"]["must"][0]["bool"]["should"]
        (terms,) = [s for s in should if "terms" in s]
        assert {"9780262033848", "0262033844"} <= set(terms["terms"]["identifiers"])

    def test_every_query_is_one_organizations(self):
        for audience in ("staff", "public"):
            assert {"term": {"organization_id": "org-9"}} in qb.build(qb.LibrarySearchParams(), "org-9", audience)["query"]["bool"]["filter"]

    def test_sorts_and_years(self):
        body = qb.build(qb.LibrarySearchParams(sort="year_desc", year_from=1900, year_to=1950), "o", "staff")
        assert body["sort"][0] == {"date_earliest": {"order": "desc", "missing": "_last"}}
        assert {"range": {"date_latest": {"gte": 1900}}} in body["query"]["bool"]["filter"]
        assert {"range": {"date_earliest": {"lte": 1950}}} in body["query"]["bool"]["filter"]
        assert qb.build(qb.LibrarySearchParams(sort="nonsense"), "o", "staff")["sort"][0] == {"title.sort": {"order": "asc"}}


class TestFollowsEveryCommit:
    def test_create_edit_and_delete(self, auth_setup, index):
        client, org, _ = auth_setup
        rec = _record(client, org)
        assert [d["bib_record_id"] for docs, _ in index for d in docs] == [rec["bib_record_id"]]
        index.clear()
        client.patch(f"{_base(org)}/records/{rec['bib_record_id']}", json={"title": "Renamed"})
        assert index[-1][0][0]["title"] == "Renamed"
        index.clear()
        assert client.delete(f"{_base(org)}/records/{rec['bib_record_id']}").status_code == 200
        assert index == [([], [(rec["bib_record_id"], str(org.organization_id))])]

    def test_holdings_items_and_links_reindex_their_record(self, auth_setup, index, db_session):
        client, org, _ = auth_setup
        rid, _, _ = _seed(client, org, db_session)
        pushed = {d["bib_record_id"] for docs, _ in index for d in docs}
        assert pushed == {rid}
        assert index[-1][0][0]["item_count"] == 3  # the last commit added the third copy

    def test_renaming_a_name_or_a_parent_location_reindexes_what_uses_it(self, auth_setup, index, db_session):
        client, org, _ = auth_setup
        rid, name_id, building_id = _seed(client, org, db_session)
        index.clear()
        client.patch(f"{_base(org)}/names/{name_id}", json={"heading": "Writer, Anne"})
        assert index[-1][0][0]["names"] == ["Writer, Anne"]
        index.clear()
        r = client.patch(f"{_base(org)}/locations/{building_id}", json={"name": "Central"})
        assert r.status_code == 200, r.text[:300]
        assert "Central, Reading Room" in index[-1][0][0]["locations"]

    def test_a_rolled_back_change_is_not_sent(self, auth_setup, index, db_session):
        from app.models import BibRecord

        _, org, _ = auth_setup
        db_session.add(BibRecord(organization_id=org.organization_id, title="Never kept"))
        db_session.flush()
        db_session.rollback()
        assert index == []

    def test_a_savepoint_rollback_keeps_the_rest_of_the_transaction(self, auth_setup, index, db_session):
        from app.models import BibRecord

        _, org, _ = auth_setup
        kept = BibRecord(organization_id=org.organization_id, title="Kept")
        db_session.add(kept)
        db_session.flush()
        savepoint = db_session.begin_nested()
        db_session.add(BibRecord(organization_id=org.organization_id, title="Undone"))
        db_session.flush()
        savepoint.rollback()
        db_session.commit()
        assert [d["title"] for docs, _ in index for d in docs] == ["Kept"]

    def test_marc_import_indexes_what_it_created(self, auth_setup, index):
        import io

        from pymarc import Field, Leader, Record, Subfield

        client, org, _ = auth_setup
        records = []
        for title in ("First", "Second"):
            r = Record()
            r.leader = Leader("00000cam a2200000 i 4500")
            r.add_field(Field(tag="245", indicators=["1", "0"], subfields=[Subfield("a", title)]))
            records.append(r)
        data = b"".join(r.as_marc() for r in records)
        resp = client.post(f"{_base(org)}/import", data={"file": (io.BytesIO(data), "r.mrc"), "dry_run": "false"},
                           content_type="multipart/form-data")
        assert resp.status_code == 200, resp.text[:300]
        assert sorted(d["title"] for docs, _ in index for d in docs) == ["First", "Second"]

    def test_nothing_happens_when_search_is_off(self, auth_setup, monkeypatch):
        sent = []
        monkeypatch.setattr(library_search, "is_available", lambda: False)
        monkeypatch.setattr(library_search, "push", lambda *a: sent.append(a))
        client, org, _ = auth_setup
        _record(client, org)
        assert sent == []


class TestStaffList:
    def test_through_the_index(self, auth_setup, monkeypatch):
        client, org, _ = auth_setup
        a = _record(client, org, title="Alpha")
        b = _record(client, org, title="Beta")
        seen = {}

        def fake_search(params, org_id, audience):
            seen.update(params=params, audience=audience)
            return {"ids": [b["bib_record_id"], "00000000-0000-0000-0000-000000000000", a["bib_record_id"]],
                    "total": 3, "facets": {"language": [{"value": "English", "count": 2}]}}

        monkeypatch.setattr(library_search, "search", fake_search)
        r = client.get(f"{_base(org)}/records?q=alpha&language=English&subject=Examples&sort=year_desc")
        assert r.status_code == 200, r.text[:300]
        body = r.get_json()
        # In the index's order; an id the database no longer has is skipped.
        assert [i["title"] for i in body["items"]] == ["Beta", "Alpha"]
        assert body["facets"] == {"language": [{"value": "English", "count": 2}]}
        assert seen["audience"] == "staff" and seen["params"].language == ["English"] and seen["params"].sort == "year_desc"

    def test_database_fallback_filters(self, auth_setup, db_session):
        client, org, _ = auth_setup
        rid, _, _ = _seed(client, org, db_session)
        _record(client, org, title="Other", language="French", date_earliest=1850)

        def titles(query):
            r = client.get(f"{_base(org)}/records?{query}")
            assert r.status_code == 200, r.text[:300]
            assert r.get_json()["facets"] is None
            return [i["title"] for i in r.get_json()["items"]]

        assert titles("language=English") == ["A made-up book"]
        assert titles("subject=Examples") == ["A made-up book"]
        assert titles("name=Writer%2C%20Ann") == ["A made-up book"]
        assert titles("location=Main") == ["A made-up book"]  # shelved in the room under it
        assert titles("year_from=1800&year_to=1900") == ["Other"]
        assert titles("available=true") == ["A made-up book"]
        assert titles("sort=year_asc") == ["Other", "A made-up book"]


class TestHiddenFromThePublicCatalog:
    def test_record_and_holding_flags(self, auth_setup):
        client, org, _ = auth_setup
        rec = _record(client, org, suppressed=True)
        assert rec["suppressed"] is True
        r = client.patch(f"{_base(org)}/records/{rec['bib_record_id']}", json={"suppressed": False})
        assert r.get_json()["suppressed"] is False
        h = client.post(f"{_base(org)}/records/{rec['bib_record_id']}/holdings", json={"call_number": "X"}).get_json()
        assert h["suppressed"] is False
        h = client.patch(f"{_base(org)}/records/{rec['bib_record_id']}/holdings/{h['holding_id']}", json={"suppressed": True})
        assert h.get_json()["suppressed"] is True
        assert client.patch(f"{_base(org)}/records/{rec['bib_record_id']}", json={"suppressed": None}).status_code == 422


class TestReindex:
    def test_unavailable(self, auth_setup):
        client, org, _ = auth_setup
        assert client.post(f"{_base(org)}/search-index").status_code == 503

    def test_rebuilds_from_the_database(self, auth_setup, monkeypatch):
        client, org, _ = auth_setup
        _record(client, org, title="One")
        _record(client, org, title="Two")
        calls = []

        class FakeManager:
            def delete_organization(self, org_id):
                calls.append(("clear", org_id))

            def bulk(self, docs, deleted, refresh=False):
                calls.append(("bulk", sorted(d["title"] for d in docs), refresh))
                return {"indexed": len(docs), "deleted": 0, "errors": []}

        monkeypatch.setattr(library_search, "is_available", lambda: True)
        monkeypatch.setattr(library_search, "_manager", lambda: FakeManager())
        r = client.post(f"{_base(org)}/search-index")
        assert r.status_code == 200 and r.get_json() == {"indexed": 2, "errors": 0}
        assert calls == [("clear", str(org.organization_id)), ("bulk", ["One", "Two"], True)]

    def test_needs_library_edit(self, auth_setup, client, db_session):
        from tests.conftest import AuthenticatedClient
        from tests.test_api_library import TestPermissions as _LibraryPermissions

        _, org, _ = auth_setup
        token, _ = _LibraryPermissions()._member(db_session, org, ["library.view"])
        assert AuthenticatedClient(client, token).post(f"{_base(org)}/search-index").status_code == 403


class TestFullReindexTask:
    def test_every_organization_with_records(self, auth_setup, db_session, monkeypatch):
        from contextlib import contextmanager

        from app.tasks.search import reindex_library_catalogs

        client, org, _ = auth_setup
        _record(client, org, title="One")
        done = []

        @contextmanager
        def same_session():
            yield db_session

        monkeypatch.setattr("app.tasks.rls_helpers.admin_db_session", same_session)
        monkeypatch.setattr(library_search, "is_available", lambda: True)
        monkeypatch.setattr(library_search, "reindex_organization", lambda db, o: done.append(o) or {"indexed": 1})
        result = reindex_library_catalogs.run()
        assert result["status"] == "done" and done == [org.organization_id]

    def test_skipped_without_search(self, monkeypatch):
        from app.tasks.search import reindex_library_catalogs

        monkeypatch.setattr(library_search, "is_available", lambda: False)
        assert reindex_library_catalogs.run()["status"] == "skipped"


class TestExportFollowsTheList:
    def _titles(self, response):
        from app.services.marc_crosswalk import read_records

        assert response.status_code == 200, response.text[:300]
        return sorted(rec["245"]["a"] for _, rec in read_records(response.content)[0])

    def test_through_the_index(self, auth_setup, monkeypatch):
        client, org, _ = auth_setup
        _record(client, org, title="Alpha")
        b = _record(client, org, title="Beta")
        seen = {}

        def fake_ids(params, org_id, audience, max_ids):
            seen.update(params=params, audience=audience, max_ids=max_ids)
            return [b["bib_record_id"]]

        monkeypatch.setattr(library_search, "matching_ids", fake_ids)
        r = client.get(f"{_base(org)}/export?format=marc&q=beta&subject=Examples")
        assert self._titles(r) == ["Beta"]
        assert seen["audience"] == "staff" and seen["params"].subject == ["Examples"] and seen["max_ids"] == 10_001

    def test_through_the_database(self, auth_setup):
        client, org, _ = auth_setup
        _record(client, org, title="English one", language="English")
        _record(client, org, title="French one", language="French")
        assert self._titles(client.get(f"{_base(org)}/export?format=marc&language=French")) == ["French one"]

    def test_too_many_from_the_index(self, auth_setup, monkeypatch):
        client, org, _ = auth_setup
        monkeypatch.setattr(library_search, "matching_ids", lambda *a, **k: ["x"] * 10_001)
        r = client.get(f"{_base(org)}/export?format=marc")
        assert r.status_code == 422 and "more than 10,000" in r.text
