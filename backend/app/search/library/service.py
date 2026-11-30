"""Library search: index, search and reindex.

Indexing never fails a request: OpenSearch being down or misconfigured is
logged, and the database stays the source of truth (a reindex catches the
index up). Searching raises ``LibrarySearchUnavailable`` instead, so the
caller can fall back to the database.
"""

from __future__ import annotations

import logging
from uuid import UUID

from app.config import get_settings
from app.search.client import get_opensearch_client, is_opensearch_available

from .index_manager import LibraryIndexManager
from .query_builder import Audience, LibrarySearchParams, build, parse

logger = logging.getLogger(__name__)

REINDEX_BATCH = 500
_ready = False


class LibrarySearchUnavailable(RuntimeError):
    pass


def is_available() -> bool:
    return bool(get_settings().opensearch_enabled) and is_opensearch_available()


def _manager() -> LibraryIndexManager:
    global _ready
    client = get_opensearch_client()
    if client is None:
        raise LibrarySearchUnavailable("OpenSearch is not configured")
    manager = LibraryIndexManager(client)
    if not _ready:
        created = manager.setup()
        _ready = True
        if created:
            # A new, empty index: existing records need to go in.
            _schedule_full_reindex()
    return manager


def _schedule_full_reindex() -> None:
    try:
        from app.tasks.search import reindex_library_catalogs

        reindex_library_catalogs.delay()
    except Exception as exc:  # noqa: BLE001 - a missing worker must not fail the request
        logger.warning("Could not schedule the Library reindex: %s", exc)


def push(docs: list[dict], deleted: list[tuple[str, str]]) -> None:
    """Send documents and deletions to the index; log, never raise."""
    if not docs and not deleted:
        return
    try:
        manager = _manager()
        errors = manager.bulk([], deleted)["errors"] if deleted else []
        for start in range(0, len(docs), REINDEX_BATCH):  # an import can touch thousands
            errors += manager.bulk(docs[start:start + REINDEX_BATCH], [])["errors"]
        if errors:
            logger.warning("Library index rejected %d document(s): %s", len(errors), errors[:3])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Library indexing failed: %s", exc)


def search(params: LibrarySearchParams, organization_id: UUID | str, audience: Audience) -> dict:
    """``{"ids", "total", "facets"}`` for one organization's catalog."""
    if not is_available():
        raise LibrarySearchUnavailable("OpenSearch is not available")
    org = str(organization_id)
    try:
        return parse(_manager().search(build(params, org, audience), org))
    except LibrarySearchUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Library search failed: %s", exc)
        raise LibrarySearchUnavailable(str(exc)) from None


def matching_ids(params: LibrarySearchParams, organization_id: UUID | str, audience: Audience,
                 max_ids: int = 10_000) -> list[str]:
    """Every record id a search matches (up to ``max_ids``), in its order: what
    an export of "the current search" has to contain."""
    if not is_available():
        raise LibrarySearchUnavailable("OpenSearch is not available")
    org = str(organization_id)
    body = build(params, org, audience)
    body.update({"from": 0, "size": max_ids})
    body.pop("aggs", None)
    try:
        return parse(_manager().search(body, org))["ids"]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Library search failed: %s", exc)
        raise LibrarySearchUnavailable(str(exc)) from None


def reindex_organization(db, organization_id: UUID | str) -> dict:
    """Rebuild one organization's documents from the database."""
    from app.models import BibRecord

    from .transformer import build_documents

    manager = _manager()
    org = str(organization_id)
    manager.delete_organization(org)
    ids = [rid for (rid,) in db.query(BibRecord.bib_record_id).filter(BibRecord.organization_id == organization_id)]
    indexed, errors = 0, []
    for start in range(0, len(ids), REINDEX_BATCH):
        docs = build_documents(db, ids[start:start + REINDEX_BATCH])
        result = manager.bulk(docs, [], refresh=start + REINDEX_BATCH >= len(ids))
        indexed += result["indexed"]
        errors += result["errors"]
    return {"indexed": indexed, "errors": len(errors)}
