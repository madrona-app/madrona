"""Library search against a real OpenSearch: the template, the documents the
commits send, and the staff and public queries.

Skipped unless LIBRARY_SEARCH_TEST_OPENSEARCH names a disposable OpenSearch
("localhost:19200"): it creates and deletes the Library index there.

    docker run -d --rm -p 127.0.0.1:19200:9200 -e discovery.type=single-node \\
      -e DISABLE_SECURITY_PLUGIN=true opensearchproject/opensearch:2.19.0
"""
from __future__ import annotations

import os

import pytest

from app.search.library import query_builder as qb
from tests.conftest import enable_app

HOSTS = os.environ.get("LIBRARY_SEARCH_TEST_OPENSEARCH")
pytestmark = pytest.mark.skipif(not HOSTS, reason="set LIBRARY_SEARCH_TEST_OPENSEARCH to a disposable OpenSearch")


@pytest.fixture
def opensearch(monkeypatch, auth_setup, db_session):
    from app.config import get_settings
    from app.search import client as search_client
    from app.search.library import service

    settings = get_settings()
    monkeypatch.setattr(settings, "opensearch_enabled", True)
    monkeypatch.setattr(settings, "opensearch_hosts", HOSTS)
    search_client.get_opensearch_client.cache_clear()
    search_client.clear_health_cache()
    monkeypatch.setattr(service, "_ready", False)
    monkeypatch.setattr(service, "_schedule_full_reindex", lambda: None)
    client = search_client.get_opensearch_client()
    for name in client.indices.get(index="madrona-library-*", ignore_unavailable=True):
        client.indices.delete(index=name)
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    yield client
    for name in client.indices.get(index="madrona-library-*", ignore_unavailable=True):
        client.indices.delete(index=name)
    search_client.get_opensearch_client.cache_clear()
    search_client.clear_health_cache()


def _refresh(client):
    client.indices.refresh(index="madrona-library-read")


def test_staff_and_public_search(opensearch, auth_setup, db_session):
    from app.search.library import service

    client, org, _ = auth_setup
    lib = f"/api/organizations/{org.organization_id}/library"

    def record(**body):
        r = client.post(f"{lib}/records", json=body)
        assert r.status_code == 201, r.text[:300]
        return r.get_json()["bib_record_id"]

    algorithms = record(title="Introduction to algorithms", isbn="0262033844", language="English",
                        date_earliest=2009, statement_of_responsibility="Thomas H. Cormen")
    crime = record(title="Crime and punishment", language="English", date_earliest=2003)
    hidden = record(title="Algorithms in the archive", language="French", suppressed=True)
    names = client.post(f"{lib}/names", json={"heading": "Dostoyevsky, Fyodor", "name_type": "personal"}).get_json()
    client.post(f"{lib}/records/{crime}/names", json={"name_id": names["name_id"], "role": "author"})
    h = client.post(f"{lib}/records/{algorithms}/holdings", json={"call_number": "QA76.6 .C662"}).get_json()
    client.post(f"{lib}/records/{algorithms}/holdings/{h['holding_id']}/items", json={"barcode": "39000012345678"})
    _refresh(opensearch)

    def staff(query):
        r = client.get(f"{lib}/records?{query}")
        assert r.status_code == 200, r.text[:300]
        return r.get_json()

    # Words, on any searched field; staff see the hidden record too.
    assert {i["bib_record_id"] for i in staff("q=algorithms")["items"]} == {algorithms, hidden}
    assert [i["bib_record_id"] for i in staff("q=cormen%20algorithms")["items"]] == [algorithms]
    assert [i["bib_record_id"] for i in staff("q=dostoyevsky")["items"]] == [crime]
    # Identifiers: the other ISBN form, a call number, a barcode (staff only).
    assert [i["bib_record_id"] for i in staff("q=978-0-262-03384-8")["items"]] == [algorithms]
    assert [i["bib_record_id"] for i in staff("q=QA76.6")["items"]] == [algorithms]
    assert [i["bib_record_id"] for i in staff("q=39000012345678")["items"]] == [algorithms]
    # Facets and filters.
    body = staff("")
    assert body["total"] == 3
    assert {b["value"]: b["count"] for b in body["facets"]["language"]} == {"English": 2, "French": 1}
    assert [i["bib_record_id"] for i in staff("language=French")["items"]] == [hidden]
    assert [i["bib_record_id"] for i in staff("sort=year_desc&language=English")["items"]] == [algorithms, crime]

    # The public catalog never shows the hidden record, and cannot search barcodes.
    public = service.search(qb.LibrarySearchParams(q="algorithms"), org.organization_id, "public")
    assert public["ids"] == [algorithms]
    assert service.search(qb.LibrarySearchParams(q="39000012345678"), org.organization_id, "public")["ids"] == []
    assert {b["value"] for b in service.search(qb.LibrarySearchParams(), org.organization_id, "public")
            ["facets"]["language"]} == {"English"}

    # Deleting a record takes it out of the index.
    assert client.delete(f"{lib}/records/{crime}").status_code == 200
    _refresh(opensearch)
    assert staff("q=dostoyevsky")["total"] == 0

    # A rebuild from the database gives the same catalog.
    assert client.post(f"{lib}/search-index").get_json() == {"indexed": 2, "errors": 0}
    _refresh(opensearch)
    assert staff("")["total"] == 2


def test_copy_notes_and_an_index_made_before_them(opensearch, auth_setup, db_session):
    """Public copy notes are searched by everyone, private ones by staff only;
    an index made from the template before copy notes existed takes the new
    field in place, without a rebuild."""
    import json

    from app.search.library import service
    from app.search.library.index_manager import LibraryIndexManager

    # The index as an earlier release made it: no copy_notes field.
    manager = LibraryIndexManager(opensearch)
    with open(manager.template_path) as f:
        older = json.load(f)
    del older["template"]["mappings"]["properties"]["copy_notes"]
    opensearch.indices.put_index_template(name=manager.TEMPLATE_NAME, body=older)
    opensearch.indices.create(index="madrona-library-20260101000000")
    opensearch.indices.update_aliases(body={"actions": [
        {"add": {"index": "madrona-library-20260101000000", "alias": manager.READ_ALIAS}},
        {"add": {"index": "madrona-library-20260101000000", "alias": manager.WRITE_ALIAS}},
    ]})

    client, org, _ = auth_setup
    lib = f"/api/organizations/{org.organization_id}/library"
    rid = client.post(f"{lib}/records", json={"title": "Strawberry Hill"}).get_json()["bib_record_id"]
    client.post(f"{lib}/records/{rid}/copy-notes", json={"note_type": "provenance", "text": "Bookplate of Horace Walpole."})
    client.post(f"{lib}/records/{rid}/copy-notes", json={"note_type": "acquisition", "text": "Bought for forty guineas."})
    _refresh(opensearch)

    mapping = opensearch.indices.get_mapping(index=manager.READ_ALIAS)
    (props,) = [m["mappings"]["properties"] for m in mapping.values()]
    assert props["copy_notes"]["type"] == "text"

    def staff(q):
        return [i["bib_record_id"] for i in client.get(f"{lib}/records?q={q}").get_json()["items"]]

    def public(q):
        return service.search(qb.LibrarySearchParams(q=q), org.organization_id, "public")["ids"]

    assert staff("walpole") == [rid] and public("walpole") == [rid]
    assert staff("guineas") == [rid] and public("guineas") == []
