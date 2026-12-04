"""Covers for records, found by ISBN.

A record with an ISBN and no cover gets one from the Open Library Covers
API (``LIBRARY_COVERS_SOURCE=openlibrary``, the default; empty turns it
off). The image is fetched once by the server and kept as the record's
cover in Media, published, as a cover uploaded by hand would be, so the
staff and public catalogs show it from the library's own storage: no
reader's browser asks Open Library for anything, and nothing about readers
is sent. Only the ISBN is.

``add_cover`` finds one record's cover. ``fetch_missing`` works through
the records still without one, at most ``PER_RUN`` a run and one ISBN
lookup every ``DELAY_SECONDS`` (Open Library allows 100 lookups by ISBN in
five minutes from one address). A record with no cover to be found is
marked checked (``library.cover_checks``, apart from the record, so
checking moves neither its history nor its harvesting datestamp) and asked
about again only after ``RECHECK_DAYS``.
"""

from __future__ import annotations

import io
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import requests
from sqlalchemy import exists, func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import BibRecord, BibRecordMedia, LibraryCoverCheck, Media
from app.services.uploads import StorageLimitExceeded

logger = logging.getLogger(__name__)

COVERS_URL = "https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg"
SOURCE_NAME = "Open Library"
MAX_BYTES = 5 * 1024 * 1024
# Smaller than this is a placeholder, not a cover.
MIN_BYTES = 1000
DELAY_SECONDS = 3.1
RECHECK_DAYS = 90
PER_RUN = 300
TIMEOUT_SECONDS = 15


class CoverSourceUnavailable(Exception):
    """Open Library could not be asked: it is off, or didn't answer."""


def enabled() -> bool:
    return get_settings().library_covers_source.strip().lower() == "openlibrary"


def isbns_of(record: BibRecord) -> list[str]:
    """The record's ISBN in both its forms, 13 first."""
    from app.services.copy_catalog import CopyCatalogError, isbn_forms, normalize_isbn

    if not record.isbn:
        return []
    try:
        forms = isbn_forms(normalize_isbn(record.isbn))
    except CopyCatalogError:
        return []
    return sorted(forms, key=lambda f: (-len(f), f))


def fetch(isbn: str) -> bytes | None:
    """The cover Open Library has for ``isbn``, or None."""
    from app.services.deployment_identity import outbound_user_agent

    try:
        response = requests.get(
            COVERS_URL.format(isbn=isbn), params={"default": "false"}, timeout=TIMEOUT_SECONDS,
            headers={"User-Agent": outbound_user_agent()}, stream=True,
        )
    except requests.RequestException as exc:
        raise CoverSourceUnavailable(f"{SOURCE_NAME} could not be reached: {exc}") from None
    with response:
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise CoverSourceUnavailable(f"{SOURCE_NAME} answered HTTP {response.status_code}.")
        data = response.raw.read(MAX_BYTES + 1, decode_content=True)
    if len(data) > MAX_BYTES or len(data) < MIN_BYTES or not data.startswith(b"\xff\xd8\xff"):
        return None
    return data


def has_cover(db: Session, record_id: UUID) -> bool:
    return db.query(exists().where(
        BibRecordMedia.bib_record_id == record_id, BibRecordMedia.usage_type == "cover",
    )).scalar()


@dataclass
class Found:
    # added, has_cover, no_isbn, not_found
    result: str
    media_id: UUID | None = None


def add_cover(
    db: Session, org_id: UUID, record: BibRecord, *, user_id: UUID | None,
    fetcher: Callable[[str], bytes | None] | None = None,
) -> Found:
    """Find ``record``'s cover and keep it. Doesn't commit; the caller
    commits and then queues the image's processing (``process``)."""
    from app.services.uploads import upload_org_media

    fetcher = fetcher or fetch

    if not enabled():
        raise CoverSourceUnavailable("Covers by ISBN are turned off (LIBRARY_COVERS_SOURCE).")
    if has_cover(db, record.bib_record_id):
        return Found("has_cover")
    isbns = isbns_of(record)
    if not isbns:
        return Found("no_isbn")
    data, used = None, None
    for isbn in isbns:
        data = fetcher(isbn)
        if data:
            used = isbn
            break
    _checked(db, org_id, record.bib_record_id)
    if not data:
        return Found("not_found")
    s3_key, size = upload_org_media(
        str(org_id), io.BytesIO(data), "image/jpeg", filename=f"cover-{used}.jpg", db_session=db,
    )
    media = Media(
        organization_id=org_id, s3_key=s3_key, filename=f"cover-{used}.jpg", file_size=size,
        mime_type="image/jpeg", media_type="image", processing_status="pending", is_published=True,
        title=f"Cover of {record.title}"[:500], alt_text=f"Cover of {record.title}"[:500],
        source=SOURCE_NAME, credit=f"Cover from {SOURCE_NAME}",
    )
    db.add(media)
    db.flush()
    primary_taken = db.query(exists().where(
        BibRecordMedia.bib_record_id == record.bib_record_id, BibRecordMedia.is_primary.is_(True),
    )).scalar()
    db.add(BibRecordMedia(
        bib_record_id=record.bib_record_id, media_id=media.media_id, is_primary=not primary_taken,
        usage_type="cover", created_by=user_id,
    ))
    return Found("added", media.media_id)


def _checked(db: Session, org_id: UUID, record_id: UUID) -> None:
    from sqlalchemy.dialects.postgresql import insert

    now = datetime.now(timezone.utc)
    db.execute(insert(LibraryCoverCheck).values(
        bib_record_id=record_id, organization_id=org_id, checked_at=now,
    ).on_conflict_do_update(index_elements=["bib_record_id"], set_={"checked_at": now}))


def process(media_id: UUID, org_id: UUID) -> None:
    """Queue the thumbnails and the rest, as an upload's are."""
    try:
        from app.tasks.media import process_upload_task

        process_upload_task.delay(str(media_id), str(org_id))
    except Exception as exc:  # noqa: BLE001 - the cover stands without its thumbnails
        logger.warning("Covers: processing could not be queued for media %s: %s", media_id, exc)


# ---------------------------------------------------------------------------
# Records still without a cover
# ---------------------------------------------------------------------------

def _wanting(db: Session, org_id: UUID, now: datetime):
    """Records with an ISBN and no cover, not checked lately."""
    return db.query(BibRecord).filter(
        BibRecord.organization_id == org_id,
        func.coalesce(BibRecord.isbn, "") != "",
        ~exists().where(BibRecordMedia.bib_record_id == BibRecord.bib_record_id, BibRecordMedia.usage_type == "cover"),
        ~exists().where(
            LibraryCoverCheck.bib_record_id == BibRecord.bib_record_id,
            LibraryCoverCheck.checked_at >= now - timedelta(days=RECHECK_DAYS),
        ),
    )


def counts(db: Session, org_id: UUID) -> dict:
    now = datetime.now(timezone.utc)
    with_isbn = db.query(func.count()).select_from(BibRecord).filter(
        BibRecord.organization_id == org_id, func.coalesce(BibRecord.isbn, "") != "",
    ).scalar()
    with_cover = db.query(func.count(func.distinct(BibRecordMedia.bib_record_id))).join(
        BibRecord, BibRecord.bib_record_id == BibRecordMedia.bib_record_id,
    ).filter(BibRecord.organization_id == org_id, BibRecordMedia.usage_type == "cover").scalar()
    to_check = _wanting(db, org_id, now).count()
    return {"with_isbn": with_isbn, "with_cover": with_cover, "to_check": to_check}


def fetch_missing(
    db: Session, org_id: UUID, *, user_id: UUID | None, limit: int = PER_RUN,
    fetcher: Callable[[str], bytes | None] | None = None, sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Find covers for records still without one, committing each; the
    counts of what happened. Stops early if Open Library can't be reached."""
    totals = {"added": 0, "not_found": 0, "checked": 0, "stopped": None}
    now = datetime.now(timezone.utc)
    ids = [r[0] for r in _wanting(db, org_id, now).with_entities(BibRecord.bib_record_id)
           .order_by(BibRecord.created_at, BibRecord.bib_record_id).limit(limit)]
    for i, record_id in enumerate(ids):
        if i:
            sleep(DELAY_SECONDS)
        # A run started twice for one library: each takes the records the
        # other isn't on.
        record = db.query(BibRecord).filter(BibRecord.bib_record_id == record_id).with_for_update(
            skip_locked=True,
        ).first()
        if record is None:
            db.rollback()
            continue
        try:
            found = add_cover(db, org_id, record, user_id=user_id, fetcher=fetcher)
        except CoverSourceUnavailable as exc:
            db.rollback()
            totals["stopped"] = str(exc)
            break
        except StorageLimitExceeded:
            db.rollback()
            totals["stopped"] = "The library's media storage is full."
            break
        db.commit()
        totals["checked"] += 1
        if found.result == "added":
            totals["added"] += 1
            process(found.media_id, org_id)
        elif found.result == "not_found":
            totals["not_found"] += 1
    return totals
