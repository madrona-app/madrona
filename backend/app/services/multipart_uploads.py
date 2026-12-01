"""Large media uploads, sent in parts straight to object storage.

A file too large for one request goes up as an S3 multipart upload:

  1. ``start``: the API checks the file's name, type, size and the
     organization's storage quota, opens a multipart upload, and returns a
     signed ticket naming it.
  2. ``part_urls``: the API signs a URL for each part. The browser PUTs the
     parts straight to object storage, several at a time; a part that fails
     is sent again on its own, so a dropped connection costs one part, not the
     file.
  3. ``complete``: the API joins the parts, then reads what was stored: its
     real size, checked against the quota again, and its first bytes, checked
     against the claimed type, as the regular upload does. Then it records the
     media, as the regular upload does.

The same path works on AWS S3 and on the bundled SeaweedFS (through the
frontend's same-origin proxy), because both speak S3.

The ticket is a JWT signed with a key derived from SECRET_KEY for this use
only, so it can never pass as a session token or the other way round. It
binds the upload to one organization, one user and one object key; a request
for another organization, by another user, is refused. Nothing is kept in the
database until the upload completes.

An upload abandoned part way leaves parts in storage. ``abort_stale`` aborts
every multipart upload under orgs/ older than a day; it runs nightly.

Types whose check needs the whole file stay on the regular upload: SVG (which
is sanitized, i.e. rewritten), HTML and BRF. They are small text formats; a
file of those types large enough to need parts is refused with that reason.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from botocore.exceptions import ClientError

from app.config import get_settings
from app.services import uploads

logger = logging.getLogger(__name__)

MiB = 1024 * 1024
MIN_PART_SIZE = 16 * MiB
MAX_PARTS = 10_000
# With at most 10,000 parts, 1 TiB keeps every part under ~105 MiB, inside the
# frontend nginx's 128 MB limit on the object-store proxy.
MAX_UPLOAD_BYTES = 1024 * 1024 * MiB
TICKET_TTL = timedelta(hours=24)
PART_URL_TTL_SECONDS = 3600
MAX_URLS_PER_REQUEST = 100
HEAD_BYTES = 8192
WHOLE_FILE_TYPES = frozenset({"image/svg+xml", "text/html", "application/x-brf"})
STALE_AFTER = timedelta(days=1)

_TICKET_TYPE = "media-multipart-upload"


class UploadError(ValueError):
    """The upload cannot go ahead; ``status`` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 400, code: str = "bad_request"):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Ticket:
    organization_id: str
    user_id: str
    key: str
    upload_id: str
    filename: str
    content_type: str
    media_type: str
    size: int
    part_size: int

    @property
    def part_count(self) -> int:
        return max(1, math.ceil(self.size / self.part_size))


def part_size_for(size: int) -> int:
    """The smallest whole-MiB part size, at least 16 MiB, that fits in 10,000 parts."""
    needed = math.ceil(size / MAX_PARTS)
    return max(MIN_PART_SIZE, math.ceil(needed / MiB) * MiB)


def _signing_key() -> str:
    secret = get_settings().secret_key.encode()
    return hmac.new(secret, b"madrona media multipart upload ticket", hashlib.sha256).hexdigest()


def encode_ticket(t: Ticket, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    payload = {
        "type": _TICKET_TYPE,
        "org": t.organization_id, "sub": t.user_id, "key": t.key, "uid": t.upload_id,
        "fn": t.filename, "ct": t.content_type, "mt": t.media_type, "size": t.size, "ps": t.part_size,
        "iat": int(now.timestamp()), "exp": int((now + TICKET_TTL).timestamp()),
    }
    return jwt.encode(payload, _signing_key(), algorithm="HS256")


def decode_ticket(token: str, organization_id: UUID | str, user_id: UUID | str) -> Ticket:
    """The ticket, if it is valid and was issued to this user for this organization."""
    try:
        p = jwt.decode(token or "", _signing_key(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise UploadError("This upload has expired. Upload the file again.", 410, "upload_expired") from None
    except jwt.PyJWTError:
        raise UploadError("That is not an upload this server started.", 400, "invalid_upload") from None
    if p.get("type") != _TICKET_TYPE:
        raise UploadError("That is not an upload this server started.", 400, "invalid_upload")
    if p.get("org") != str(organization_id) or p.get("sub") != str(user_id):
        # Another organization's or another person's upload: say nothing about it.
        raise UploadError("That is not an upload this server started.", 400, "invalid_upload")
    return Ticket(
        organization_id=p["org"], user_id=p["sub"], key=p["key"], upload_id=p["uid"], filename=p["fn"],
        content_type=p["ct"], media_type=p["mt"], size=int(p["size"]), part_size=int(p["ps"]),
    )


def _client(db_session, organization_id: str):
    """The internal client, for real S3 calls (not for signing URLs)."""
    region = uploads.get_org_storage_region(organization_id, db_session)
    return uploads.get_s3_client(region), uploads.get_media_bucket(region)


def start(db_session, organization_id: str, user_id: str, *, filename: str, content_type: str | None,
          size: int) -> tuple[Ticket, str]:
    """Check the file and open a multipart upload. Returns the ticket and its token."""
    filename = (filename or "").strip()
    if not filename:
        raise UploadError("The file has no name.")
    if size <= 0:
        raise UploadError("The file is empty.")
    if size > MAX_UPLOAD_BYTES:
        raise UploadError("Files larger than 1 TB cannot be uploaded.", 413, "file_too_large")

    content_type = uploads.normalize_upload_content_type(content_type or "", filename)
    media_type = uploads.detect_media_type(content_type)
    if media_type is None:
        raise UploadError(f"Unsupported file type: {content_type}")
    allowed = uploads.ALLOWED_TYPES.get(media_type, {})
    if content_type not in allowed:
        raise UploadError(f"File type '{content_type}' is not allowed for {media_type.value}.")
    if content_type in WHOLE_FILE_TYPES:
        raise UploadError(
            f"A {content_type} file this large cannot be uploaded: files of this type are checked "
            "whole, and must be smaller."
        )
    if media_type == uploads.MediaType.VIDEO:
        from app.services.video_transcoding import is_video_transcoding_available

        if not is_video_transcoding_available():
            raise UploadError("Video uploads are not available", 503, "service_unavailable")

    try:
        uploads.check_storage_limit(organization_id, size, db_session)
    except uploads.StorageLimitExceeded as exc:
        raise UploadError(str(exc), 413, "STORAGE_LIMIT_EXCEEDED") from None

    key = uploads.generate_s3_key(organization_id, media_type.value, f"x.{allowed[content_type]}")
    client, bucket = _client(db_session, organization_id)
    params = dict(
        Bucket=bucket, Key=key, ContentType=content_type,
        CacheControl="max-age=86400", Tagging="FileType=original",
    )
    disposition = uploads.content_disposition_for(content_type, filename)
    if disposition:
        params["ContentDisposition"] = disposition
    try:
        upload_id = client.create_multipart_upload(**params)["UploadId"]
    except ClientError as exc:
        logger.error("Could not start a multipart upload for org %s: %s", organization_id, exc)
        raise UploadError("Storage did not accept the upload. Try again.", 502, "storage_error") from None

    ticket = Ticket(
        organization_id=organization_id, user_id=user_id, key=key, upload_id=upload_id,
        filename=filename[:255], content_type=content_type, media_type=media_type.value,
        size=size, part_size=part_size_for(size),
    )
    return ticket, encode_ticket(ticket)


def part_urls(db_session, ticket: Ticket, part_numbers: list[int]) -> dict[int, str]:
    """A signed PUT URL for each part number asked for."""
    if not part_numbers:
        raise UploadError("Ask for at least one part.")
    if len(part_numbers) > MAX_URLS_PER_REQUEST:
        raise UploadError(f"Ask for at most {MAX_URLS_PER_REQUEST} parts at a time.")
    bad = [n for n in part_numbers if not 1 <= n <= ticket.part_count]
    if bad:
        raise UploadError(f"This upload has parts 1 to {ticket.part_count}.")
    # Signed for the public endpoint: the browser, outside the container
    # network, sends the parts (see uploads.get_s3_client).
    region = uploads.get_org_storage_region(ticket.organization_id, db_session)
    client = uploads.get_s3_client(region, for_presigning=True)
    bucket = uploads.get_media_bucket(region)
    return {
        n: client.generate_presigned_url(
            "upload_part",
            Params={"Bucket": bucket, "Key": ticket.key, "UploadId": ticket.upload_id, "PartNumber": n},
            ExpiresIn=PART_URL_TTL_SECONDS,
        )
        for n in sorted(set(part_numbers))
    }


def _exists(client, bucket: str, key: str) -> bool:
    try:
        client.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError:
        return False


def _discard(client, bucket: str, key: str) -> None:
    try:
        client.delete_object(Bucket=bucket, Key=key)
    except ClientError as exc:  # pragma: no cover - logged for the operator
        logger.error("Could not delete refused upload %s: %s", key, exc)


def complete(db_session, ticket: Ticket, parts: list[tuple[int, str]]) -> int:
    """Join the parts and check what was stored. Returns the stored size.

    On a refusal the stored object is deleted, so a refused file takes no
    space.
    """
    numbers = sorted(n for n, _ in parts)
    if numbers != list(range(1, ticket.part_count + 1)):
        raise UploadError(f"The upload needs all of its {ticket.part_count} parts, each once.")
    client, bucket = _client(db_session, ticket.organization_id)
    try:
        client.complete_multipart_upload(
            Bucket=bucket, Key=ticket.key, UploadId=ticket.upload_id,
            MultipartUpload={"Parts": [{"PartNumber": n, "ETag": e} for n, e in sorted(parts)]},
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        # A retry after a completion whose answer was lost: the upload is gone
        # because it became the object. Carry on and check the object.
        if code != "NoSuchUpload" or not _exists(client, bucket, ticket.key):
            logger.warning("Could not complete multipart upload %s: %s", ticket.key, exc)
            if code in ("NoSuchUpload", "InvalidPart", "InvalidPartOrder", "EntityTooSmall"):
                raise UploadError(
                    "Some parts did not arrive whole. Upload the file again.", 409, "upload_incomplete",
                ) from None
            raise UploadError("Storage did not finish the upload. Try again.", 502, "storage_error") from None

    stored = int(client.head_object(Bucket=bucket, Key=ticket.key).get("ContentLength") or 0)
    if stored != ticket.size:
        # The quota was checked against the declared size; check what arrived.
        try:
            uploads.check_storage_limit(ticket.organization_id, stored, db_session)
        except uploads.StorageLimitExceeded as exc:
            _discard(client, bucket, ticket.key)
            raise UploadError(str(exc), 413, "STORAGE_LIMIT_EXCEEDED") from None
    head = client.get_object(Bucket=bucket, Key=ticket.key, Range=f"bytes=0-{HEAD_BYTES - 1}")["Body"].read()
    try:
        uploads.validate_file_magic_bytes(head, ticket.content_type)
    except ValueError as exc:
        _discard(client, bucket, ticket.key)
        raise UploadError(str(exc)) from None
    return stored


def abort(db_session, ticket: Ticket) -> None:
    client, bucket = _client(db_session, ticket.organization_id)
    try:
        client.abort_multipart_upload(Bucket=bucket, Key=ticket.key, UploadId=ticket.upload_id)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "NoSuchUpload":
            raise UploadError("Storage did not cancel the upload.", 502, "storage_error") from None


def abort_stale(client, bucket: str, now: datetime | None = None) -> int:
    """Abort multipart uploads under orgs/ started more than a day ago."""
    cutoff = (now or datetime.now(timezone.utc)) - STALE_AFTER
    aborted = 0
    params = {"Bucket": bucket, "Prefix": "orgs/"}
    while True:
        page = client.list_multipart_uploads(**params)
        for u in page.get("Uploads", []) or []:
            initiated = u.get("Initiated")
            if initiated is not None and initiated.tzinfo is None:
                initiated = initiated.replace(tzinfo=timezone.utc)
            if initiated is None or initiated < cutoff:
                try:
                    client.abort_multipart_upload(Bucket=bucket, Key=u["Key"], UploadId=u["UploadId"])
                    aborted += 1
                except ClientError as exc:
                    logger.warning("Could not abort stale upload %s: %s", u.get("Key"), exc)
        if not page.get("IsTruncated"):
            return aborted
        params["KeyMarker"] = page.get("NextKeyMarker")
        params["UploadIdMarker"] = page.get("NextUploadIdMarker")
