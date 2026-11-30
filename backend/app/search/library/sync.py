"""Keep the Library index in step with the database, whatever wrote to it.

Library rows are written by the record routes, holdings and items, names and
subjects, copy notes, media links, MARC import and copy cataloging, and will
be by more.
Rather than ask each of them to remember the index, every commit that touched
Library rows re-indexes the records involved:

  * after a flush, the ids of what changed are noted on the session;
  * before the commit, they are resolved to record ids and the documents are
    built, while the transaction, and its row-level security scope, is open;
  * after the commit, the documents are sent. A rollback drops them, so the
    index never shows what the database did not keep.

A renamed name, subject or shelving location re-indexes every record that
uses it. Nothing happens when OpenSearch is off.
"""

from __future__ import annotations

import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_PENDING = "library_search_pending"
_READY = "library_search_ready"
_registered = False


def _pending(session: Session) -> dict:
    return session.info.setdefault(_PENDING, {
        "records": set(), "deleted": {}, "holdings": set(), "items": set(), "names": set(),
        "subjects": set(), "locations": set(),
    })


def _collect(session: Session, _flush_context) -> None:
    from app.models import (
        BibCopyNote,
        BibHolding,
        BibItem,
        BibItemMedia,
        BibRecord,
        BibRecordMedia,
        BibRecordName,
        BibRecordSubject,
        LibraryName,
        LibrarySubject,
        ShelvingLocation,
    )

    p = None
    for state, objects in (("live", session.new), ("live", session.dirty), ("deleted", session.deleted)):
        for obj in objects:
            if isinstance(obj, BibRecord):
                p = p or _pending(session)
                if state == "deleted":
                    p["deleted"][obj.bib_record_id] = obj.organization_id
                else:
                    p["records"].add(obj.bib_record_id)
            elif isinstance(obj, (BibHolding, BibRecordName, BibRecordSubject, BibRecordMedia, BibCopyNote)):
                p = p or _pending(session)
                p["records"].add(obj.bib_record_id)
            elif isinstance(obj, BibItem):
                p = p or _pending(session)
                p["holdings"].add(obj.holding_id)
            elif isinstance(obj, BibItemMedia):
                p = p or _pending(session)
                p["items"].add(obj.item_id)
            elif isinstance(obj, LibraryName) and state == "live" and obj not in session.new:
                p = p or _pending(session)
                p["names"].add(obj.name_id)
            elif isinstance(obj, LibrarySubject) and state == "live" and obj not in session.new:
                p = p or _pending(session)
                p["subjects"].add(obj.subject_id)
            elif isinstance(obj, ShelvingLocation) and state == "live" and obj not in session.new:
                p = p or _pending(session)
                p["locations"].add((obj.organization_id, obj.location_id))


def _resolve(session: Session, p: dict) -> set:
    from app.models import BibHolding, BibItem, BibRecordName, BibRecordSubject, ShelvingLocation

    ids = set(p["records"])
    holding_ids = set(p["holdings"])
    if p["items"]:
        holding_ids |= {h for (h,) in session.query(BibItem.holding_id).filter(BibItem.item_id.in_(p["items"]))}
    if holding_ids:
        ids |= {r for (r,) in session.query(BibHolding.bib_record_id).filter(BibHolding.holding_id.in_(holding_ids))}
    if p["names"]:
        ids |= {r for (r,) in session.query(BibRecordName.bib_record_id).filter(BibRecordName.name_id.in_(p["names"]))}
    if p["subjects"]:
        ids |= {r for (r,) in session.query(BibRecordSubject.bib_record_id)
                .filter(BibRecordSubject.subject_id.in_(p["subjects"]))}
    for org_id in {org for org, _ in p["locations"]}:
        # A renamed or moved location changes the path of everything under it.
        children: dict = {}
        for loc, parent in session.query(ShelvingLocation.location_id, ShelvingLocation.parent_id).filter(
            ShelvingLocation.organization_id == org_id,
        ):
            children.setdefault(parent, []).append(loc)
        affected, stack = set(), [loc for org, loc in p["locations"] if org == org_id]
        while stack:
            loc = stack.pop()
            if loc not in affected:
                affected.add(loc)
                stack.extend(children.get(loc, []))
        ids |= {r for (r,) in session.query(BibHolding.bib_record_id).filter(BibHolding.location_id.in_(affected))}
    return ids - set(p["deleted"])


def _prepare(session: Session) -> None:
    # before_commit runs ahead of the commit's own flush, so changes added and
    # committed in one go have not been collected yet. Flush now, as the
    # commit is about to; a flush error propagates exactly as it would there.
    if session.new or session.dirty or session.deleted:
        session.flush()
    p = session.info.get(_PENDING)
    if not p:
        return
    from . import service

    if not service.is_available():
        session.info.pop(_PENDING, None)
        return
    try:
        p = session.info.pop(_PENDING, p)
        from .transformer import build_documents

        docs = build_documents(session, list(_resolve(session, p)))
        deleted = [(str(r), str(o)) for r, o in p["deleted"].items()]
        session.info[_READY] = (docs, deleted)
    except Exception as exc:  # noqa: BLE001 - indexing must never fail a commit
        logger.warning("Could not prepare Library search documents: %s", exc)
        session.info.pop(_PENDING, None)


def _push(session: Session) -> None:
    ready = session.info.pop(_READY, None)
    if ready:
        from . import service

        service.push(*ready)


def _discard(session: Session, previous_transaction) -> None:
    # Only when the whole transaction is rolled back. Rolling back to a
    # savepoint keeps what the outer transaction still holds; documents are
    # built from the database at commit, so a row the savepoint undid is
    # simply not there to index.
    if previous_transaction.parent is None:
        session.info.pop(_PENDING, None)
        session.info.pop(_READY, None)


def register_library_search_listeners() -> None:
    global _registered
    if _registered:
        return
    event.listen(Session, "after_flush", _collect)
    event.listen(Session, "before_commit", _prepare)
    event.listen(Session, "after_commit", _push)
    event.listen(Session, "after_soft_rollback", _discard)
    _registered = True
