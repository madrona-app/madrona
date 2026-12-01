"""A library copy's status and flags: what staff may change, and what the
public sees.

The status says where a copy is and what is happening to it. Staff set four
by hand (``BIB_ITEM_STAFF_STATUSES``); circulation sets the rest, so a copy
that is "checked out" or "paged" stands for a loan or a request. While an open
reading-room request holds a copy, its status is the request's and no one sets
it by hand (routers/library.py, services/library_requests.py). With nothing
holding it, staff may still move a copy out of a circulation status (say, one
migrated as on loan that came back).

Flags hold whatever the status, each with a date and a reason
(models.library.BibItem says what each means). Setting a flag dates it today
unless a date is given; a date may be left unknown, as for copies migrated
without one. Clearing a flag clears its date and reason.

A copy's loan type may be set for now (a copy on a reserve shelf lends for
two hours); how it lends now is that one, else its own.
"""

from __future__ import annotations

from datetime import date, timedelta

from app.models import BIB_ITEM_CIRCULATION_STATUSES, BIB_ITEM_FLAGS, BIB_ITEM_STAFF_STATUSES, BibItem

STATUS_LABELS = {
    "available": "Available",
    "in_processing": "In processing",
    "missing": "Missing",
    "lost": "Lost",
    "checked_out": "Checked out",
    "in_use": "In use",
    "paged": "Paged",
    "awaiting_pickup": "Awaiting pickup",
    "in_transit": "In transit",
}
# What a reader is told: library words, not workflow ones.
PUBLIC_STATUS_LABELS = {
    **STATUS_LABELS,
    "in_processing": "Being processed",
    "paged": "Being fetched",
    "awaiting_pickup": "On hold",
}
FLAG_LABELS = {
    "withdrawn": "Withdrawn",
    "damaged": "Damaged",
    "not_for_loan": "Not for loan",
    "restricted": "Restricted",
}
# Flags a reader needs to know of to use a copy. Withdrawn copies are not
# shown at all, and damage is for staff.
PUBLIC_FLAG_LABELS = {
    "not_for_loan": "Library use only",
    "restricted": "Restricted access",
}


class ItemChangeRefused(ValueError):
    """A change to a copy that the rules above do not allow."""


def status_problem(status: str) -> str | None:
    """Why staff may not set ``status`` by hand, or None if they may."""
    if status in BIB_ITEM_STAFF_STATUSES:
        return None
    if status in BIB_ITEM_CIRCULATION_STATUSES:
        return (
            f"“{STATUS_LABELS[status]}” is set by circulation, when a copy is lent, requested or moved; "
            "it can't be set by hand."
        )
    return "Status is one of: " + ", ".join(BIB_ITEM_STAFF_STATUSES) + "."


def apply_changes(item: BibItem, changes: dict, *, today: date) -> None:
    """Apply a staff change to a copy's status, flags and other fields.

    ``changes`` holds only the fields sent (a partial update). Raises
    ``ItemChangeRefused`` with a message for the person making the change,
    leaving the copy unchanged.
    """
    changes = dict(changes)
    if "status" in changes:
        status = changes["status"]
        if status is None:
            raise ItemChangeRefused("Status is required.")
        # Sending a copy's status back unchanged is no change, so a form can
        # save a checked-out copy's barcode.
        problem = status_problem(status) if status != item.status else None
        if problem:
            raise ItemChangeRefused(problem)

    for flag in BIB_ITEM_FLAGS:
        on_key, reason_key = f"{flag}_on", f"{flag}_reason"
        was_set = bool(getattr(item, flag))
        if flag in changes and changes[flag] is None:
            raise ItemChangeRefused(f"“{FLAG_LABELS[flag]}” is true or false.")
        is_set = changes.get(flag, was_set)
        label = FLAG_LABELS[flag].lower()
        if not is_set:
            if changes.get(on_key) is not None or changes.get(reason_key) is not None:
                raise ItemChangeRefused(f"A date or reason for “{label}” needs the copy marked {label}.")
            changes.update({flag: False, on_key: None, reason_key: None})
            continue
        if changes.get(on_key) is not None and changes[on_key] > today + timedelta(days=1):
            # A day's grace: the person's today may be ahead of the server's.
            raise ItemChangeRefused(f"The date the copy was marked {label} can't be in the future.")
        changes[flag] = True
        if not was_set and on_key not in changes:
            changes[on_key] = today

    for key, value in changes.items():
        setattr(item, key, value)


def effective_loan_type(item: BibItem):
    """How the copy lends now: its loan type for now, else its own."""
    return item.temporary_loan_type or item.loan_type


def public_status(item: BibItem) -> dict:
    """A copy's status as the public catalog shows it."""
    return {
        "status": item.status,
        "status_label": PUBLIC_STATUS_LABELS.get(item.status, item.status.replace("_", " ").capitalize()),
        "restrictions": [label for flag, label in PUBLIC_FLAG_LABELS.items() if getattr(item, flag)],
    }
