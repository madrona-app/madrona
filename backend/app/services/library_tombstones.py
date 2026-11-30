"""Note every Library record that leaves the public catalog, for OAI-PMH.

A harvester asking "what changed since Tuesday?" must hear about records that
were deleted or hidden, or a union catalog keeps showing them. Before every
flush, this records a tombstone (models.library.BibRecordTombstone) for:

  * a public record being deleted;
  * a public record being hidden from the public catalog;

and removes it when a hidden record is made public again. A record that was
never public (created hidden) gets none: no harvester has seen it.

Session events, like the search index's, so no write path can forget it.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

_registered = False


def _before_flush(session: Session, _flush_context, _instances) -> None:
    from app.models import BibRecord, BibRecordTombstone

    now = datetime.now(timezone.utc)
    with session.no_autoflush:
        for obj in list(session.deleted):
            if isinstance(obj, BibRecord) and not obj.suppressed:
                session.merge(BibRecordTombstone(
                    bib_record_id=obj.bib_record_id, organization_id=obj.organization_id,
                    record_type=obj.record_type, removed_at=now,
                ))
        for obj in list(session.dirty):
            if not isinstance(obj, BibRecord):
                continue
            history = inspect(obj).attrs.suppressed.history
            if not history.has_changes():
                continue
            if obj.suppressed:
                session.merge(BibRecordTombstone(
                    bib_record_id=obj.bib_record_id, organization_id=obj.organization_id,
                    record_type=obj.record_type, removed_at=now,
                ))
            else:
                stone = session.get(BibRecordTombstone, obj.bib_record_id)
                if stone is not None:
                    session.delete(stone)


def register_library_tombstone_listeners() -> None:
    global _registered
    if _registered:
        return
    event.listen(Session, "before_flush", _before_flush)
    _registered = True
