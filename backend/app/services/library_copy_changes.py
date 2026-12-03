"""What stops staff changing a copy by hand: a reading-room request, a loan
or a hold that holds it, or a loan it was declared lost on.

While an open request, loan or hold holds a copy, its status is theirs,
and the copy stays in the collection: no status by hand, no withdrawing. A
copy declared lost stays lost until it is checked in, where its charges are
settled (services/library_lost.py). Used by a copy's own edit
(routers/library.py) and by batch edits (services/library_batch.py).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.models import BibItem

HELD = (
    "This copy is requested in the reading room, so its status follows the request; "
    "finish or cancel the request first"
)
LENT = "This copy is on loan, so its status is checked out; check it in first"
WANTED = (
    "A hold is on this copy, or it is put aside for one, so its status follows the hold; "
    "cancel the hold first"
)
LOST = (
    "This copy was declared lost on a loan, so it stays lost until it turns up: "
    "check it in at the loan desk then, and the patron's charges are settled as the fine policy says"
)


def held_problem(db: Session, org_id: UUID, item: BibItem, changes: dict) -> str | None:
    """Why ``changes`` can't be made to ``item`` while something holds it,
    or None. Locks the copy first when they would move or withdraw it, so a
    request placed on it at the same moment waits."""
    from app.services import library_holds, library_loans, library_lost, library_requests

    moves = "status" in changes and changes["status"] != item.status
    withdraws = changes.get("withdrawn") is True and not item.withdrawn
    if not (moves or withdraws):
        return None
    db.query(BibItem.item_id).filter(BibItem.item_id == item.item_id).with_for_update().one()
    db.refresh(item)
    if library_requests.item_is_held(db, org_id, item.item_id):
        return HELD
    if library_loans.item_on_loan(db, org_id, item.item_id):
        return LENT
    if moves and library_lost.lost_loan_of(db, org_id, item.item_id) is not None:
        return LOST
    # A copy put aside for a hold is the hold's. One a hold waits for may
    # still be found missing, but not withdrawn under it.
    if library_holds.ready_hold_on(db, org_id, item.item_id) is not None or (
        withdraws and library_holds.item_is_wanted(db, org_id, item.item_id)
    ):
        return WANTED
    return None
