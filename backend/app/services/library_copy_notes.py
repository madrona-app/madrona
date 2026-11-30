"""Notes about the library's own copy: which the public may see, and how a
note says which copy it is about.

One rule for every public surface (the catalog page, its search, OAI-PMH
harvesting, MARC sent to harvesters): a note is public when it is not
private and what it is about is public. A note narrowed to a holding hidden
from the public catalog, or to an item in one, or to a withdrawn item, is
kept from the public with that holding or item. Staff see every note.
"""

from __future__ import annotations

from datetime import datetime

TYPE_LABELS = {
    "acquisition": "Source of acquisition",
    "provenance": "Provenance",
    "copy_identification": "Copy identification",
    "binding": "Binding",
    "action": "Action",
}


def ordered(notes) -> list:
    return sorted(notes, key=lambda n: (n.display_order or 0, n.created_at or datetime.min))


def _parts(record):
    holdings = {h.holding_id: h for h in record.holdings}
    items = {i.item_id: (h, i) for h in record.holdings for i in h.items}
    return holdings, items


def is_public(note, holdings: dict, items: dict) -> bool:
    if note.is_private:
        return False
    if note.holding_id is not None:
        h = holdings.get(note.holding_id)
        return h is not None and not h.suppressed
    if note.item_id is not None:
        found = items.get(note.item_id)
        return found is not None and not found[0].suppressed and found[1].status != "withdrawn"
    return True


def public_notes(record) -> list:
    """The record's copy notes the public may see, in order."""
    holdings, items = _parts(record)
    return [n for n in ordered(record.copy_notes) if is_public(n, holdings, items)]


def holding_label(holding, paths: dict) -> str | None:
    where = paths.get(holding.location_id) if holding.location_id else None
    parts = [where.path if where is not None else None, holding.call_number]
    return ", ".join(p for p in parts if p) or None


def item_label(holding, item, paths: dict) -> str | None:
    parts = [item.enumeration, f"copy {item.copy_number}" if item.copy_number else None]
    return ", ".join(p for p in parts if p) or holding_label(holding, paths)


def applies_to(note, holdings: dict, items: dict, paths: dict) -> str | None:
    """What the note is about, for display: the cataloger's own words ($3)
    when there are any, else the holding or item it is narrowed to. Never a
    barcode, which the public does not see."""
    if note.materials_specified:
        return note.materials_specified
    if note.item_id is not None and note.item_id in items:
        return item_label(*items[note.item_id], paths)
    if note.holding_id is not None and note.holding_id in holdings:
        return holding_label(holdings[note.holding_id], paths)
    return None


def public_payload(record, paths: dict) -> list[dict]:
    holdings, items = _parts(record)
    return [
        {
            "note_type": n.note_type,
            "label": TYPE_LABELS.get(n.note_type, n.note_type),
            "text": n.text,
            "applies_to": applies_to(n, holdings, items, paths),
        }
        for n in ordered(record.copy_notes) if is_public(n, holdings, items)
    ]
