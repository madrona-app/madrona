"""A picture added straight onto a record is queued once it is saved.

Queued sooner, the worker can look for it before it is there, find nothing and
give up, and the picture never gets a thumbnail.
"""

import io
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import event

from app.models import CollectionObject, Media, ObjectEntry, ObjectEntryItem


@pytest.fixture(params=["object", "entry"])
def upload(request, auth_setup, db_session, monkeypatch):
    """Add a picture to an object, or to an item of an entry."""
    client, org, _ = auth_setup
    base = f"/api/organizations/{org.organization_id}/collections"
    if request.param == "object":
        record = CollectionObject(organization_id=org.organization_id, object_number="2026.1")
        db_session.add(record)
        db_session.commit()
        url, router = f"{base}/objects/{record.object_id}/media", "collections_media"
    else:
        entry = ObjectEntry(
            organization_id=org.organization_id, entry_number="E.2026.1", entry_date=date(2026, 1, 5),
            entry_reason="loan_consideration", status="pending")
        db_session.add(entry)
        db_session.flush()
        item = ObjectEntryItem(
            organization_id=org.organization_id, entry_id=entry.entry_id, item_number=1)
        db_session.add(item)
        db_session.commit()
        url = f"{base}/entries/{entry.entry_id}/items/{item.entry_item_id}/media"
        router = "collections_procedures"
    monkeypatch.setattr(
        f"app.fastapi_app.routers.{router}.upload_org_media",
        lambda **_: (f"orgs/{org.organization_id}/media/images/photo.jpg", 7))
    task = MagicMock()
    monkeypatch.setattr("app.tasks.media.process_upload_task", task)

    def send():
        data = {"file": (io.BytesIO(b"picture"), "photo.jpg", "image/jpeg")}
        return client.post(url, data=data, content_type="multipart/form-data")

    return SimpleNamespace(send=send, task=task, org=org)


def test_it_is_queued_after_the_commit(upload, db_session):
    happened = []
    upload.task.delay.side_effect = lambda *a, **k: happened.append("queued")
    event.listen(db_session, "after_flush", lambda *a: happened.append("written"))
    event.listen(db_session, "after_commit", lambda *a: happened.append("saved"))

    response = upload.send()
    assert response.status_code == 201, response.get_json()
    assert happened.count("queued") == 1
    before = happened[:happened.index("queued")]
    assert before[-1] == "saved" and "written" in before


def test_without_a_queue_the_original_is_shown(upload, db_session):
    upload.task.delay.side_effect = ConnectionError("no broker")
    assert upload.send().status_code == 201
    db_session.expire_all()
    media = db_session.query(Media).filter_by(organization_id=upload.org.organization_id).one()
    assert media.processing_status == "completed"
