"""Large media uploads in parts: start, sign parts, complete, abort, and the
nightly clean-up, against an in-memory S3 that does multipart the way S3 does
(ETags per part, joined on completion, ranges, listing).

The browser's PUT of a part is simulated by writing the part to the fake.
"""
from __future__ import annotations

import hashlib
import io
import struct
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from app.services import multipart_uploads as mu
from tests.conftest import AuthenticatedClient
# Aliased: a Test* name here would make pytest collect that class's tests again.
from tests.test_api_library import TestPermissions as _LibraryPermissions

MiB = 1024 * 1024
TIFF = b"II\x2a\x00"


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, "op")


class FakeS3:
    """Enough of S3 multipart to run the upload end to end."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.uploads: dict[str, dict] = {}
        self.deleted: list[str] = []

    # what the API calls
    def create_multipart_upload(self, *, Bucket, Key, ContentType, **kw):
        uid = uuid4().hex
        self.uploads[uid] = {"key": Key, "parts": {}, "type": ContentType, "initiated": datetime.now(timezone.utc)}
        return {"UploadId": uid}

    def generate_presigned_url(self, method, Params, ExpiresIn):
        assert method == "upload_part" and ExpiresIn == mu.PART_URL_TTL_SECONDS
        return f"https://storage.example/{Params['Key']}?uploadId={Params['UploadId']}&partNumber={Params['PartNumber']}"

    def complete_multipart_upload(self, *, Bucket, Key, UploadId, MultipartUpload):
        up = self.uploads.get(UploadId)
        if up is None:
            raise _client_error("NoSuchUpload")
        body = b""
        for part in MultipartUpload["Parts"]:
            stored = up["parts"].get(part["PartNumber"])
            if stored is None or stored[0] != part["ETag"]:
                raise _client_error("InvalidPart")
            body += stored[1]
        self.objects[Key] = body
        del self.uploads[UploadId]
        return {}

    def head_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise _client_error("404")
        return {"ContentLength": len(self.objects[Key])}

    def get_object(self, *, Bucket, Key, Range):
        start, end = (int(x) for x in Range.removeprefix("bytes=").split("-"))
        return {"Body": io.BytesIO(self.objects[Key][start:end + 1])}

    def delete_object(self, *, Bucket, Key):
        self.objects.pop(Key, None)
        self.deleted.append(Key)

    def abort_multipart_upload(self, *, Bucket, Key, UploadId):
        if self.uploads.pop(UploadId, None) is None:
            raise _client_error("NoSuchUpload")

    def list_multipart_uploads(self, *, Bucket, Prefix, KeyMarker=None, UploadIdMarker=None):
        items = sorted(self.uploads.items())
        start = 0
        if UploadIdMarker:  # like S3: resume after the marker, which may have been aborted since
            start = next((i for i, (uid, _) in enumerate(items) if uid > UploadIdMarker), len(items))
        page = items[start:start + 2]
        more = start + 2 < len(items)
        return {
            "Uploads": [{"Key": u["key"], "UploadId": uid, "Initiated": u["initiated"]} for uid, u in page],
            "IsTruncated": more,
            "NextKeyMarker": page[-1][1]["key"] if more else None,
            "NextUploadIdMarker": page[-1][0] if more else None,
        }

    # what the browser does
    def put_part(self, url: str, data: bytes) -> str:
        query = dict(p.split("=") for p in url.split("?", 1)[1].split("&"))
        etag = '"' + hashlib.md5(data).hexdigest() + '"'
        self.uploads[query["uploadId"]]["parts"][int(query["partNumber"])] = (etag, data)
        return etag


@pytest.fixture
def s3(monkeypatch):
    fake = FakeS3()
    monkeypatch.setattr("app.services.uploads.get_s3_client", lambda *a, **k: fake)
    # Parts of 1 MiB keep the test files small.
    monkeypatch.setattr(mu, "MIN_PART_SIZE", MiB)
    return fake


@pytest.fixture
def no_processing():
    task = MagicMock()
    with patch("app.tasks.media.process_upload_task", task, create=True):
        yield task


def _base(org):
    return f"/api/organizations/{org.organization_id}/media/uploads"


def _set_quota(db_session, org, limit_gb: int, used_bytes: int = 0) -> None:
    from app.models import Organization

    row = db_session.query(Organization).filter(Organization.organization_id == org.organization_id).one()
    row.storage_limit_gb = limit_gb
    row.storage_used_bytes = used_bytes
    db_session.commit()


def _tiff(size: int) -> bytes:
    return TIFF + struct.pack("<I", 8) + b"\x00" * (size - 8)


def _upload(client, s3, org, data: bytes, *, filename="scan.tif", content_type="image/tiff", **extra):
    started = client.post(_base(org), json={"filename": filename, "content_type": content_type, "size": len(data)})
    assert started.status_code == 201, started.text[:300]
    s = started.get_json()
    numbers = list(range(1, s["part_count"] + 1))
    urls = client.post(f"{_base(org)}/parts", json={"upload": s["upload"], "part_numbers": numbers}).get_json()["urls"]
    parts = []
    for n in numbers:
        chunk = data[(n - 1) * s["part_size"]:n * s["part_size"]]
        parts.append({"part_number": n, "etag": s3.put_part(urls[str(n)], chunk)})
    return s, parts, client.post(f"{_base(org)}/complete", json={"upload": s["upload"], "parts": parts, **extra})


class TestStart:
    def test_ticket_and_parts(self, auth_setup, s3):
        client, org, _ = auth_setup
        r = client.post(_base(org), json={"filename": "scan.tif", "content_type": "image/tiff", "size": 5 * MiB + 1})
        assert r.status_code == 201
        body = r.get_json()
        assert (body["part_size"], body["part_count"]) == (MiB, 6)
        (up,) = s3.uploads.values()
        assert up["type"] == "image/tiff"
        assert up["key"].startswith(f"orgs/{org.organization_id}/media/images/") and up["key"].endswith(".tiff")

    def test_part_size_stays_inside_ten_thousand_parts(self):
        assert mu.part_size_for(10 * MiB) == 16 * MiB
        assert mu.part_size_for(1024 * 1024 * MiB) == 105 * MiB  # 1 TiB
        assert mu.part_size_for(1024 * 1024 * MiB) * mu.MAX_PARTS >= 1024 * 1024 * MiB

    @pytest.mark.parametrize("body, status, words", [
        ({"filename": "x.exe", "content_type": "application/x-msdownload", "size": 100}, 400, "Unsupported"),
        ({"filename": "big.svg", "content_type": "image/svg+xml", "size": 40 * MiB}, 400, "checked whole"),
        ({"filename": "huge.tif", "content_type": "image/tiff", "size": 2 * 1024 * 1024 * MiB}, 413, "1 TB"),
    ])
    def test_refused(self, auth_setup, s3, body, status, words):
        client, org, _ = auth_setup
        r = client.post(_base(org), json=body)
        assert r.status_code == status and words in r.get_json()["error"]["message"]
        assert s3.uploads == {}

    def test_quota(self, auth_setup, s3, db_session):
        client, org, _ = auth_setup
        _set_quota(db_session, org, 1)
        r = client.post(_base(org), json={"filename": "big.tif", "content_type": "image/tiff", "size": 2 * 1024 * MiB})
        assert r.status_code == 413 and r.get_json()["error"]["code"] == "STORAGE_LIMIT_EXCEEDED"
        assert s3.uploads == {}

    def test_video_needs_transcoding(self, auth_setup, s3):
        client, org, _ = auth_setup
        with patch("app.services.video_transcoding.is_video_transcoding_available", return_value=False):
            r = client.post(_base(org), json={"filename": "film.mp4", "content_type": "video/mp4", "size": 50 * MiB})
        assert r.status_code == 503


class TestTicket:
    def _started(self, client, org):
        return client.post(_base(org), json={"filename": "a.tif", "content_type": "image/tiff", "size": 3 * MiB}).get_json()

    def test_parts_out_of_range(self, auth_setup, s3):
        client, org, _ = auth_setup
        s = self._started(client, org)
        r = client.post(f"{_base(org)}/parts", json={"upload": s["upload"], "part_numbers": [4]})
        assert r.status_code == 400 and "parts 1 to 3" in r.get_json()["error"]["message"]

    def test_bound_to_the_organization_and_the_person(self, auth_setup, s3, client, db_session):
        from app.models import Organization

        owner, org, _ = auth_setup
        s = self._started(owner, org)
        other = Organization(name="Other", slug=f"other-{uuid4().hex[:6]}", status="active")
        db_session.add(other)
        db_session.commit()
        # Same person, another organization's URL.
        r = owner.post(f"/api/organizations/{other.organization_id}/media/uploads/parts",
                       json={"upload": s["upload"], "part_numbers": [1]})
        assert r.status_code in (400, 403)
        # Another person in the same organization.
        token, _ = _LibraryPermissions()._member(db_session, org, ["media.edit", "media.view"])
        colleague = AuthenticatedClient(client, token)
        r = colleague.post(f"{_base(org)}/parts", json={"upload": s["upload"], "part_numbers": [1]})
        assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_upload"

    def test_forged_and_expired(self, auth_setup, s3):
        client, org, user = auth_setup
        s = self._started(client, org)
        r = client.post(f"{_base(org)}/parts", json={"upload": s["upload"][:-3] + "abc", "part_numbers": [1]})
        assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_upload"
        ticket = mu.decode_ticket(s["upload"], org.organization_id, user.user_id)
        old = mu.encode_ticket(ticket, now=datetime.now(timezone.utc) - timedelta(days=2))
        r = client.post(f"{_base(org)}/parts", json={"upload": old, "part_numbers": [1]})
        assert r.status_code == 410

    def test_not_a_session_token(self, auth_setup, s3):
        """A session token is not an upload ticket, and a ticket is not a session token."""
        from app.services.auth_utils import decode_access_token

        client, org, user = auth_setup
        s = self._started(client, org)
        assert decode_access_token(s["upload"]) is None
        r = client.post(f"{_base(org)}/parts", json={"upload": client._token, "part_numbers": [1]})
        assert r.status_code == 400


class TestComplete:
    def test_records_the_media(self, auth_setup, s3, no_processing, db_session):
        from app.models import Media

        client, org, user = auth_setup
        data = _tiff(int(2.5 * MiB))
        s, _, r = _upload(client, s3, org, data, title="A large scan")
        assert r.status_code == 201, r.text[:300]
        body = r.get_json()
        assert (body["filename"], body["mime_type"], body["file_size"], body["title"]) == (
            "scan.tif", "image/tiff", len(data), "A large scan",
        )
        media = db_session.query(Media).filter(Media.media_id == body["media_id"]).one()
        assert media.created_by == user.user_id and s3.objects[media.s3_key] == data
        no_processing.delay.assert_called_once()

    def test_retry_after_a_lost_answer_gets_the_same_media(self, auth_setup, s3, no_processing):
        client, org, _ = auth_setup
        s, parts, first = _upload(client, s3, org, _tiff(2 * MiB))
        again = client.post(f"{_base(org)}/complete", json={"upload": s["upload"], "parts": parts})
        assert again.status_code in (200, 201)
        assert again.get_json()["media_id"] == first.get_json()["media_id"]

    def test_storage_completed_but_media_not_recorded(self, auth_setup, s3, no_processing):
        """Storage joined the parts, then the request died: a retry records it."""
        client, org, _ = auth_setup
        data = _tiff(2 * MiB)
        s = client.post(_base(org), json={"filename": "a.tif", "content_type": "image/tiff", "size": len(data)}).get_json()
        urls = client.post(f"{_base(org)}/parts", json={"upload": s["upload"], "part_numbers": [1, 2]}).get_json()["urls"]
        parts = [{"part_number": n, "etag": s3.put_part(urls[str(n)], data[(n - 1) * MiB:n * MiB])} for n in (1, 2)]
        (uid,) = s3.uploads
        s3.complete_multipart_upload(Bucket="b", Key=s3.uploads[uid]["key"], UploadId=uid, MultipartUpload={
            "Parts": [{"PartNumber": p["part_number"], "ETag": p["etag"]} for p in parts]})
        r = client.post(f"{_base(org)}/complete", json={"upload": s["upload"], "parts": parts})
        assert r.status_code == 201, r.text[:300]

    def test_every_part_once(self, auth_setup, s3):
        client, org, _ = auth_setup
        s = client.post(_base(org), json={"filename": "a.tif", "content_type": "image/tiff", "size": 3 * MiB}).get_json()
        r = client.post(f"{_base(org)}/complete", json={"upload": s["upload"], "parts": [
            {"part_number": 1, "etag": "x"}, {"part_number": 3, "etag": "y"}]})
        assert r.status_code == 400 and "all of its 3 parts" in r.get_json()["error"]["message"]

    def test_a_part_that_did_not_arrive_whole(self, auth_setup, s3):
        client, org, _ = auth_setup
        s = client.post(_base(org), json={"filename": "a.tif", "content_type": "image/tiff", "size": 2 * MiB}).get_json()
        urls = client.post(f"{_base(org)}/parts", json={"upload": s["upload"], "part_numbers": [1, 2]}).get_json()["urls"]
        s3.put_part(urls["1"], b"x" * MiB)
        s3.put_part(urls["2"], b"y" * MiB)
        r = client.post(f"{_base(org)}/complete", json={"upload": s["upload"], "parts": [
            {"part_number": 1, "etag": '"wrong"'}, {"part_number": 2, "etag": '"wrong"'}]})
        assert r.status_code == 409 and r.get_json()["error"]["code"] == "upload_incomplete"

    def test_content_that_is_not_the_claimed_type_is_refused_and_deleted(self, auth_setup, s3, no_processing):
        client, org, _ = auth_setup
        s, _, r = _upload(client, s3, org, b"MZ" + b"\x00" * (2 * MiB))  # not a TIFF
        assert r.status_code == 400 and "does not match" in r.get_json()["error"]["message"]
        assert s3.objects == {} and len(s3.deleted) == 1

    def test_more_than_declared_is_checked_against_the_quota(self, auth_setup, s3, db_session):
        client, org, _ = auth_setup
        _set_quota(db_session, org, 1, 1024 * MiB - 3 * MiB)
        s = client.post(_base(org), json={"filename": "a.tif", "content_type": "image/tiff", "size": 2 * MiB}).get_json()
        urls = client.post(f"{_base(org)}/parts", json={"upload": s["upload"], "part_numbers": [1, 2]}).get_json()["urls"]
        # The browser sends far more than it declared.
        parts = [{"part_number": 1, "etag": s3.put_part(urls["1"], _tiff(MiB))},
                 {"part_number": 2, "etag": s3.put_part(urls["2"], b"\x00" * (8 * MiB))}]
        r = client.post(f"{_base(org)}/complete", json={"upload": s["upload"], "parts": parts})
        assert r.status_code == 413 and s3.objects == {}


class TestAbort:
    def test_abort(self, auth_setup, s3):
        client, org, _ = auth_setup
        s = client.post(_base(org), json={"filename": "a.tif", "content_type": "image/tiff", "size": 2 * MiB}).get_json()
        assert client.post(f"{_base(org)}/abort", json={"upload": s["upload"]}).status_code == 204
        assert s3.uploads == {}
        # Already gone: still fine.
        assert client.post(f"{_base(org)}/abort", json={"upload": s["upload"]}).status_code == 204

    def test_stale_uploads_are_aborted(self):
        fake = FakeS3()
        now = datetime.now(timezone.utc)
        for age_hours in (1, 30, 50, 2, 48):
            uid = fake.create_multipart_upload(Bucket="b", Key=f"orgs/x/{age_hours}", ContentType="t")["UploadId"]
            fake.uploads[uid]["initiated"] = now - timedelta(hours=age_hours)
        assert mu.abort_stale(fake, "b", now=now) == 3
        assert sorted(u["key"] for u in fake.uploads.values()) == ["orgs/x/1", "orgs/x/2"]

    def test_nightly_task(self, monkeypatch):
        from app.tasks.media import abort_stale_multipart_uploads_task

        fake = FakeS3()
        uid = fake.create_multipart_upload(Bucket="b", Key="orgs/x/old", ContentType="t")["UploadId"]
        fake.uploads[uid]["initiated"] = datetime.now(timezone.utc) - timedelta(days=3)
        monkeypatch.setattr("app.services.uploads.get_s3_client", lambda *a, **k: fake)
        monkeypatch.setenv("S3_MEDIA_BUCKET", "one-bucket")
        assert abort_stale_multipart_uploads_task.run() == {"aborted": 1}


class TestAccess:
    def test_needs_media_edit(self, auth_setup, client, db_session, s3):
        _, org, _ = auth_setup
        token, _ = _LibraryPermissions()._member(db_session, org, ["media.view"])
        viewer = AuthenticatedClient(client, token)
        r = viewer.post(_base(org), json={"filename": "a.tif", "content_type": "image/tiff", "size": MiB})
        assert r.status_code == 403
        assert s3.uploads == {}
