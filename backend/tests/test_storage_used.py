"""organizations.storage_used_bytes, which the storage limit is checked against:
kept by a trigger on media (seeds/seed_storage_trigger.py)."""

import io
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import delete, text, update

from app.models import Media, Organization
from app.services.uploads import StorageLimitExceeded, check_storage_limit
from seeds import seed_storage_trigger as seed


@pytest.fixture
def org(db_session):
    return _org(db_session)


def _org(db_session, **columns) -> Organization:
    org = Organization(name="Museum", slug=f"museum-{uuid4().hex[:8]}", status="active", **columns)
    db_session.add(org)
    db_session.flush()
    return org


def _media(db_session, org, size: int) -> Media:
    media = Media(
        organization_id=org.organization_id, s3_key=f"orgs/{uuid4()}", filename="a.jpg",
        file_size=size, mime_type="image/jpeg", media_type="image")
    db_session.add(media)
    db_session.flush()
    return media


def _used(db_session, org) -> int:
    """As it is once the transaction commits, which is when the trigger runs."""
    db_session.flush()
    db_session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    db_session.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    db_session.refresh(org)
    return org.storage_used_bytes


def test_it_follows_the_media(db_session, org):
    first, _ = _media(db_session, org, 100), _media(db_session, org, 50)
    assert _used(db_session, org) == 150
    first.file_size = 70
    assert _used(db_session, org) == 120
    first.title = "Renamed"
    assert _used(db_session, org) == 120
    db_session.delete(first)
    assert _used(db_session, org) == 50


def test_it_follows_statements_that_skip_the_models(db_session, org):
    other = _org(db_session)
    for size in (10, 20):
        _media(db_session, org, size)
    db_session.execute(update(Media).where(Media.organization_id == org.organization_id).values(file_size=5))
    assert _used(db_session, org) == 10
    db_session.execute(update(Media).where(Media.organization_id == org.organization_id)
                       .values(organization_id=other.organization_id))
    assert (_used(db_session, org), _used(db_session, other)) == (0, 10)
    db_session.execute(delete(Media).where(Media.organization_id == other.organization_id))
    assert _used(db_session, other) == 0


def test_the_limit_holds(db_session):
    org = _org(db_session, storage_limit_gb=1)
    _media(db_session, org, 1024 ** 3 - 10)
    _used(db_session, org)
    check_storage_limit(str(org.organization_id), 10, db_session)
    with pytest.raises(StorageLimitExceeded):
        check_storage_limit(str(org.organization_id), 11, db_session)


def test_what_was_stored_before_it_is_counted_once(db_session, org):
    """On an installation that has media already, and then on every boot."""
    db_session.execute(text(f"DROP TRIGGER {seed.TRIGGER} ON media.media"))
    _media(db_session, org, 100)
    empty = _org(db_session, storage_used_bytes=7)
    assert "counted" in seed.install(db_session)
    assert (_used(db_session, org), _used(db_session, empty)) == (100, 0)

    assert "already in place" in seed.install(db_session)
    _media(db_session, org, 1)
    assert _used(db_session, org) == 101


def test_an_upload_over_it_says_so(auth_setup, db_session):
    """In words for the person uploading, not as an unexpected error."""
    client, org, _ = auth_setup
    db_session.execute(update(Organization).where(Organization.organization_id == org.organization_id)
                       .values(storage_limit_gb=1, storage_used_bytes=1024 ** 3))
    db_session.commit()
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, "JPEG")
    response = client.post(
        f"/api/organizations/{org.organization_id}/media",
        data={"file": (io.BytesIO(buffer.getvalue()), "photo.jpg", "image/jpeg")},
        content_type="multipart/form-data")
    assert response.status_code == 413, response.get_json()
    error = response.get_json()["error"]
    assert error["code"] == "STORAGE_LIMIT_EXCEEDED"
    assert "used 1.0 GB of its 1 GB" in error["message"]
