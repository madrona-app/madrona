"""Covers by ISBN (services/library_covers.py, routers/library_covers.py).

Invariants under test:
  * a record's ISBN is tried in both forms, 13 first; a bad one isn't tried;
  * Open Library's answer: a JPEG cover is kept, a placeholder, something
    else or nothing (404) isn't; an error or no answer stops, saying so;
  * a cover found is uploaded to the library's media storage, published,
    with alt text, source and credit, linked as the record's cover (its
    primary image unless it has one), and its processing queued; a record
    with a cover isn't looked up again;
  * a record with no cover to be found is marked checked, apart from the
    record (its datestamp doesn't move), and isn't asked about again until
    the recheck time;
  * a run works through the records still without one, waiting between
    lookups, and stops when Open Library can't be reached, keeping what it
    found; starting a run queues it, or says there's nothing to look up;
  * turned off, nothing is looked up; library staff only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
import requests

from app.services import library_covers
from app.services.library_covers import CoverSourceUnavailable
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions

JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + b"\x01" * 4000


@pytest.fixture
def uploads(monkeypatch):
    """S3 that keeps what is put, and processing that records what is queued."""
    put, queued = [], []

    class _S3:
        def put_object(self, **kwargs):
            put.append(kwargs)
            return {}

    monkeypatch.setattr("app.services.uploads.get_s3_client", lambda *a, **k: _S3())
    from app.tasks import media as media_tasks

    monkeypatch.setattr(media_tasks.process_upload_task, "delay", lambda *args: queued.append(args))
    return NS(put=put, queued=queued)


@pytest.fixture
def lib(auth_setup, db_session, monkeypatch, uploads):
    """Records: Python (ISBN 0131103628, its 13 form has a cover), Birds
    (ISBN 9780000000002, no cover anywhere), Atlas (no ISBN), Ferns (ISBN
    1111111111, a cover already)."""
    from app.config import get_settings
    from app.models import BibRecord, BibRecordMedia, Media

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    monkeypatch.setattr(get_settings(), "library_covers_source", "openlibrary")
    records = NS(
        python=BibRecord(organization_id=oid, title="The C programming language", isbn="0131103628"),
        birds=BibRecord(organization_id=oid, title="Journal of birds", isbn="9780000000002"),
        atlas=BibRecord(organization_id=oid, title="Atlas"),
        ferns=BibRecord(organization_id=oid, title="Ferns", isbn="1111111111"),
    )
    db_session.add_all(vars(records).values())
    db_session.flush()
    old = Media(organization_id=oid, s3_key=f"orgs/{oid}/media/images/old.jpg", filename="old.jpg", file_size=10,
                mime_type="image/jpeg", media_type="image", processing_status="completed")
    db_session.add(old)
    db_session.flush()
    db_session.add(BibRecordMedia(bib_record_id=records.ferns.bib_record_id, media_id=old.media_id,
                                  is_primary=True, usage_type="cover"))
    db_session.commit()
    asked: list[str] = []

    def fake_fetch(isbn):
        asked.append(isbn)
        return JPEG if isbn == "9780131103627" else None

    monkeypatch.setattr(library_covers, "fetch", fake_fetch)
    return NS(client=staff, org=org, db=db_session, records=records, asked=asked, uploads=uploads,
              base=f"/api/organizations/{oid}/library")


def _cover(lib, key, status=200):
    record = getattr(lib.records, key)
    r = lib.client.post(f"{lib.base}/records/{record.bib_record_id}/cover")
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _said(body) -> str:
    return body.get("detail") or body.get("error", {}).get("message", "")


# ---------------------------------------------------------------------------
# Asking Open Library
# ---------------------------------------------------------------------------

class _Response:
    def __init__(self, status, body=b""):
        self.status_code = status
        self.raw = NS(read=lambda n, decode_content=True: body[:n])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestAsking:
    def test_isbn_forms(self):
        from app.models import BibRecord

        assert library_covers.isbns_of(BibRecord(isbn="0-13-110362-8")) == ["9780131103627", "0131103628"]
        assert library_covers.isbns_of(BibRecord(isbn="9780131103627")) == ["9780131103627", "0131103628"]
        assert library_covers.isbns_of(BibRecord(isbn="not an isbn")) == []
        assert library_covers.isbns_of(BibRecord(isbn=None)) == []

    @pytest.mark.parametrize("response, kept", [
        (_Response(200, JPEG), True),
        (_Response(404), False),
        (_Response(200, b"\xff\xd8\xff" + b"\x00" * 100), False),  # a placeholder
        (_Response(200, b"GIF89a" + b"\x00" * 4000), False),
        (_Response(200, JPEG + b"\x00" * library_covers.MAX_BYTES), False),
    ])
    def test_what_is_kept(self, monkeypatch, response, kept):
        calls = []

        def get(url, **kwargs):
            calls.append((url, kwargs["params"]))
            return response

        monkeypatch.setattr(library_covers.requests, "get", get)
        got = library_covers.fetch("9780131103627")
        assert (got is not None) == kept
        assert calls == [("https://covers.openlibrary.org/b/isbn/9780131103627-L.jpg", {"default": "false"})]

    def test_errors_stop(self, monkeypatch):
        monkeypatch.setattr(library_covers.requests, "get", lambda url, **kw: _Response(503))
        with pytest.raises(CoverSourceUnavailable, match="HTTP 503"):
            library_covers.fetch("9780131103627")

        def unreachable(url, **kw):
            raise requests.ConnectionError("no route")

        monkeypatch.setattr(library_covers.requests, "get", unreachable)
        with pytest.raises(CoverSourceUnavailable, match="could not be reached"):
            library_covers.fetch("9780131103627")


# ---------------------------------------------------------------------------
# One record
# ---------------------------------------------------------------------------

class TestOneRecord:
    def test_a_cover_found_is_kept_as_the_records_cover(self, lib):
        from app.models import BibRecordMedia, Media

        got = _cover(lib, "python")
        assert got["result"] == "added" and lib.asked == ["9780131103627"]
        media = lib.db.get(Media, got["media_id"])
        assert (media.is_published, media.mime_type, media.media_type, media.processing_status) == (
            True, "image/jpeg", "image", "pending")
        assert media.alt_text == "Cover of The C programming language" and media.source == "Open Library"
        assert media.credit == "Cover from Open Library" and media.file_size == len(JPEG)
        link = lib.db.query(BibRecordMedia).filter_by(media_id=media.media_id).one()
        assert (link.bib_record_id, link.usage_type, link.is_primary) == (
            lib.records.python.bib_record_id, "cover", True)
        [put] = lib.uploads.put
        assert put["ContentType"] == "image/jpeg" and put["Body"] == JPEG and put["Key"] == media.s3_key
        assert lib.uploads.queued == [(got["media_id"], str(lib.org.organization_id))]
        # Again: it has one now.
        assert _cover(lib, "python")["result"] == "has_cover" and lib.asked == ["9780131103627"]

    def test_not_primary_when_the_record_has_a_primary_image(self, lib):
        from app.models import BibRecordMedia, Media

        oid = lib.org.organization_id
        page = Media(organization_id=oid, s3_key=f"orgs/{oid}/media/images/page.jpg", filename="page.jpg",
                     file_size=10, mime_type="image/jpeg", media_type="image", processing_status="completed")
        lib.db.add(page)
        lib.db.flush()
        lib.db.add(BibRecordMedia(bib_record_id=lib.records.python.bib_record_id, media_id=page.media_id,
                                  is_primary=True, usage_type="title_page"))
        lib.db.commit()
        got = _cover(lib, "python")
        assert lib.db.query(BibRecordMedia).filter_by(media_id=got["media_id"]).one().is_primary is False

    def test_nothing_to_find(self, lib):
        from app.models import BibRecord, LibraryCoverCheck

        before = lib.db.get(BibRecord, lib.records.birds.bib_record_id).updated_at
        assert _cover(lib, "birds")["result"] == "not_found"
        # Both forms tried.
        assert lib.asked == ["9780000000002", "0000000000"]
        lib.db.expire_all()
        assert lib.db.get(LibraryCoverCheck, lib.records.birds.bib_record_id) is not None
        # The record itself is untouched: its harvesting datestamp stays.
        assert lib.db.get(BibRecord, lib.records.birds.bib_record_id).updated_at == before
        assert _cover(lib, "atlas")["result"] == "no_isbn"
        assert _cover(lib, "ferns")["result"] == "has_cover"
        assert lib.uploads.put == []

    def test_open_library_unreachable_and_not_found(self, lib, monkeypatch):
        def down(isbn):
            raise CoverSourceUnavailable("Open Library could not be reached: no route")

        monkeypatch.setattr(library_covers, "fetch", down)
        r = lib.client.post(f"{lib.base}/records/{lib.records.python.bib_record_id}/cover")
        assert r.status_code == 502 and "could not be reached" in _said(r.get_json())
        r = lib.client.post(f"{lib.base}/records/00000000-0000-0000-0000-000000000000/cover")
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# Runs through the catalog
# ---------------------------------------------------------------------------

class TestRuns:
    def test_a_run_then_the_counts(self, lib):
        status = lib.client.get(f"{lib.base}/covers").get_json()
        assert status == {"enabled": True, "source": "Open Library", "per_run": library_covers.PER_RUN,
                          "with_isbn": 3, "with_cover": 1, "to_check": 2}
        waited = []
        totals = library_covers.fetch_missing(lib.db, lib.org.organization_id, user_id=None, sleep=waited.append)
        assert totals == {"added": 1, "not_found": 1, "checked": 2, "stopped": None}
        assert waited == [library_covers.DELAY_SECONDS]
        assert lib.client.get(f"{lib.base}/covers").get_json()["to_check"] == 0
        assert lib.client.get(f"{lib.base}/covers").get_json()["with_cover"] == 2
        # Asked about again only after the recheck time.
        from app.models import LibraryCoverCheck

        lib.db.query(LibraryCoverCheck).update({
            "checked_at": datetime.now(timezone.utc) - timedelta(days=library_covers.RECHECK_DAYS + 1)})
        lib.db.commit()
        assert lib.client.get(f"{lib.base}/covers").get_json()["to_check"] == 1

    def test_a_run_stops_when_open_library_cant_be_reached(self, lib):
        from app.models import BibRecord

        # Python is looked up first (the oldest record), then Birds.
        lib.db.query(BibRecord).filter_by(bib_record_id=lib.records.python.bib_record_id).update(
            {"created_at": datetime.now(timezone.utc) - timedelta(hours=1)})
        lib.db.commit()

        def flaky(isbn):
            if isbn.startswith("978000"):
                raise CoverSourceUnavailable("Open Library answered HTTP 503.")
            return JPEG

        totals = library_covers.fetch_missing(lib.db, lib.org.organization_id, user_id=None, fetcher=flaky,
                                              sleep=lambda s: None)
        assert totals["stopped"] == "Open Library answered HTTP 503."
        # What it found before stopping is kept.
        assert (totals["added"], totals["checked"]) == (1, 1)
        assert lib.client.get(f"{lib.base}/covers").get_json()["with_cover"] == 2

    def test_starting_a_run(self, lib, monkeypatch):
        from app.tasks import library as library_tasks

        started = []
        monkeypatch.setattr(library_tasks.fetch_library_covers_task, "delay", lambda *args: started.append(args))
        r = lib.client.post(f"{lib.base}/covers/fetch")
        assert r.status_code == 202 and r.get_json() == {"queued": True, "to_check": 2}
        assert started and started[0][0] == str(lib.org.organization_id)
        library_covers.fetch_missing(lib.db, lib.org.organization_id, user_id=None, sleep=lambda s: None)
        r = lib.client.post(f"{lib.base}/covers/fetch")
        assert r.status_code == 202 and r.get_json() == {"queued": False, "to_check": 0}
        assert len(started) == 1


class TestSwitchesAndAccess:
    def test_turned_off(self, lib, monkeypatch):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "library_covers_source", "")
        assert lib.client.get(f"{lib.base}/covers").get_json()["enabled"] is False
        r = lib.client.post(f"{lib.base}/covers/fetch")
        assert r.status_code == 409 and "turned off" in _said(r.get_json())
        r = lib.client.post(f"{lib.base}/records/{lib.records.python.bib_record_id}/cover")
        assert r.status_code == 409
        assert lib.asked == []

    def test_library_staff(self, lib, client, db_session):
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view"])
        viewer = AuthenticatedClient(client, token)
        assert viewer.get(f"{lib.base}/covers").status_code == 200
        assert viewer.post(f"{lib.base}/covers/fetch").status_code == 403
        assert viewer.post(f"{lib.base}/records/{lib.records.python.bib_record_id}/cover").status_code == 403
        enable_app(db_session, lib.org.organization_id, "library", enabled=False)
        db_session.commit()
        assert lib.client.get(f"{lib.base}/covers").status_code == 403
