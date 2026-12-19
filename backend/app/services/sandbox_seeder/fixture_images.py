"""
Ensure demo fixture images exist in the configured object store.

The manifest seeder gives each organization its own copy of the images, from
shared ones under ``sandbox-fixtures/`` in the media bucket. A new
installation's object store starts empty, so this puts the shared ones there.

The fixture images ship in the repository under ``fixtures/images/``
(CC0/public-domain originals from the Met, Rijksmuseum and Smithsonian
open-access programs, ~21 MB). They are checked in rather than fetched
at run time because this software is published unmaintained: source CDN
URLs rot, and a demo that depends on three museum CDNs staying stable has
a built-in expiry date. Checked-in bytes also mean the demo works offline,
which matters for institutional networks.

``ensure_fixture_images`` uploads any missing fixture to the configured
bucket. It is idempotent and cheap on re-run: existing keys are skipped after
a HEAD. ``copy_for_organization`` makes an organization's own.
"""

from __future__ import annotations

import logging
import pathlib
from collections.abc import Iterable
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

FIXTURE_ROOT = pathlib.Path(__file__).parent / "fixtures" / "images"
KEY_PREFIX = "sandbox-fixtures"


def _content_type(path: pathlib.Path) -> str:
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
    }.get(path.suffix.lower(), "application/octet-stream")


def ensure_fixture_images(region: str | None = None) -> dict[str, Any]:
    """
    Upload any fixture images missing from the media bucket.

    Returns a dict with uploaded / skipped / missing counts. Safe to call
    repeatedly; safe to call when the fixtures directory is absent (returns
    missing=True so the caller can warn rather than fail).
    """
    from botocore.exceptions import ClientError

    from app.services.uploads import DEFAULT_REGION, get_media_bucket, get_s3_client

    region = region or DEFAULT_REGION
    bucket = get_media_bucket(region)

    if not FIXTURE_ROOT.exists():
        logger.warning(
            "Fixture images not found at %s — demo objects will have no image "
            "bytes. Expected them to ship with the repository.",
            FIXTURE_ROOT,
        )
        return {"uploaded": 0, "skipped": 0, "missing": True, "bucket": bucket}

    client = get_s3_client(region)
    uploaded = skipped = failed = 0

    for path in sorted(FIXTURE_ROOT.rglob("*")):
        if not path.is_file():
            continue
        key = f"{KEY_PREFIX}/{path.relative_to(FIXTURE_ROOT).as_posix()}"

        try:
            client.head_object(Bucket=bucket, Key=key)
            skipped += 1
            continue
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "403"):
                logger.warning("head_object failed for %s: %s", key, exc)
                failed += 1
                continue

        try:
            client.upload_file(
                str(path), bucket, key,
                ExtraArgs={"ContentType": _content_type(path)},
            )
            uploaded += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to upload fixture %s: %s", key, exc)
            failed += 1

    logger.info(
        "Fixture images in %s: %d uploaded, %d already present, %d failed",
        bucket, uploaded, skipped, failed,
    )
    return {
        "uploaded": uploaded,
        "skipped": skipped,
        "failed": failed,
        "missing": False,
        "bucket": bucket,
    }


def copy_for_organization(org_id: UUID, shared_keys: Iterable[str]) -> dict[str, str]:
    """
    Give an organization its own copy of some of the shared images.

    Its own, because a file belongs to one media record: ``media.s3_key`` is
    unique across organizations, so a second one could not refer to the shared
    file, and deleting the record deletes the file.

    Returns each shared key with the organization's. One that could not be
    copied is left out. The copy happens in the object store, and the same
    image always gets the same key, so doing it again is harmless.
    """
    from app.services.uploads import DEFAULT_REGION, get_media_bucket, get_s3_client

    bucket, client = get_media_bucket(DEFAULT_REGION), get_s3_client(DEFAULT_REGION)
    own = {}
    for shared in shared_keys:
        key = f"orgs/{org_id}/media/images/samples/{shared.removeprefix(f'{KEY_PREFIX}/')}"
        try:
            client.copy_object(Bucket=bucket, Key=key, CopySource={"Bucket": bucket, "Key": shared})
            own[shared] = key
        except Exception as exc:  # noqa: BLE001 - one image is not worth the rest
            logger.warning("Failed to copy fixture %s to %s: %s", shared, key, exc)
    return own
