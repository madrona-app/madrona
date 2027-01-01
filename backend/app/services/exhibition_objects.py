"""The objects of an exhibition, as its printed and CSV lists show them.

Staff keep an exhibition's list on its page (``ExhibitionObject``). Where an
object hangs (``Placement``) is a separate record, made over the API only. The
downloads read the placements alone, so for an exhibition made in the app every
list came out empty.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    CollectionObject,
    EntityCurrent,
    ExhibitionLoan,
    ExhibitionLoanObject,
    ExhibitionObject,
    LoanIn,
    Placement,
    Shipment,
    ShipmentItem,
    ShipmentReference,
)
from app.models.loans import LoanType

OBJECT_STATUS_LABELS = {
    "planned": "Planned",
    "confirmed": "Confirmed",
    "on_display": "On display",
    "returned": "Returned",
}
PLACEMENT_STATUS_LABELS = {"draft": "Draft", "proposed": "Proposed", "approved": "Approved"}


def attachment_header(name: str, extension: str) -> dict[str, str]:
    """The header that names a download after a title in any script.

    A header holds Latin-1 only: a title in Japanese put there as it is failed
    the whole download. The plain name is the fallback; browsers use the other.
    """
    name = " ".join(re.sub(r'[\x00-\x1f\\/:*?"<>|]', " ", name).split())[:80].strip() or "export"
    plain = re.sub(r"[^A-Za-z0-9._ -]", "_", name)
    return {
        "Content-Disposition": f'attachment; filename="{plain}.{extension}"; '
                               f"filename*=UTF-8''{quote(name, safe='')}.{extension}"
    }


def _creator_names(creators: Any) -> str:
    if isinstance(creators, str):
        return creators
    names = [c.get("name") for c in creators or [] if isinstance(c, dict)]
    return "; ".join(n for n in names if n)


def _lenders(db: Session, exhibition_id: UUID) -> dict[UUID, str]:
    """Who lends each object, from the loans linked to the exhibition."""
    rows = db.execute(
        select(ExhibitionLoanObject.object_id, ExhibitionLoan.party_name)
        .join(ExhibitionLoan, ExhibitionLoan.link_id == ExhibitionLoanObject.link_id)
        .where(
            ExhibitionLoan.exhibition_id == exhibition_id,
            # The other party to a loan out borrows.
            ExhibitionLoan.loan_type.is_distinct_from(LoanType.LOAN_OUT),
        )
    )
    return {object_id: party for object_id, party in rows if party}


def _packing_notes(db: Session, exhibition_id: UUID) -> dict[UUID, str]:
    rows = db.execute(
        select(ShipmentItem.object_id, ShipmentItem.packing_notes)
        .join(Shipment, Shipment.shipment_id == ShipmentItem.shipment_id)
        .join(ShipmentReference, ShipmentReference.shipment_id == Shipment.shipment_id)
        .where(
            ShipmentReference.procedure_type == "exhibition_venue",
            ShipmentReference.procedure_id == exhibition_id,
        )
        .order_by(Shipment.estimated_dispatch_date)
    )
    return {object_id: notes for object_id, notes in rows if notes}


def exhibition_object_rows(
    db: Session, org_id: UUID, exhibition_id: UUID, *, show_lenders: bool = True
) -> list[dict[str, Any]]:
    """One row per object: the exhibition's list in its own order, then
    anything placed on a wall that is not on the list."""
    listed = db.execute(
        select(ExhibitionObject)
        .where(
            ExhibitionObject.exhibition_id == exhibition_id,
            ExhibitionObject.organization_id == org_id,
        )
        .order_by(ExhibitionObject.display_order, ExhibitionObject.created_at)
    ).scalars().all()
    placements = db.execute(
        select(Placement)
        .where(Placement.exhibition_id == exhibition_id)
        .order_by(Placement.wall_id, Placement.position_x)
    ).scalars().all()

    object_ids = {eo.object_id for eo in listed if eo.object_id} | {p.source_id for p in placements if p.source_id}
    objects = {
        o.object_id: o
        for o in db.execute(
            select(CollectionObject)
            .options(selectinload(CollectionObject.title_links))
            .where(CollectionObject.object_id.in_(object_ids), CollectionObject.organization_id == org_id)
        ).scalars()
    } if object_ids else {}
    entity_keys = {eo.entity_key for eo in listed if eo.entity_key}
    entities = {
        e.entity_key: e.payload or {}
        for e in db.execute(
            select(EntityCurrent)
            .where(EntityCurrent.entity_key.in_(entity_keys), EntityCurrent.organization_id == org_id)
        ).scalars()
    } if entity_keys else {}

    packing_notes = _packing_notes(db, exhibition_id)
    lenders: dict[UUID, str] = {}
    loans_in: dict[UUID, str] = {}
    if show_lenders:
        lenders = _lenders(db, exhibition_id)
        loan_ids = {eo.loan_in_id for eo in listed if eo.loan_in_id}
        if loan_ids:
            loans_in = {
                loan_id: name
                for loan_id, name in db.execute(
                    select(LoanIn.loan_in_id, LoanIn.lender_name)
                    .where(LoanIn.loan_in_id.in_(loan_ids), LoanIn.organization_id == org_id)
                )
                if name
            }

    def row(object_id: UUID | None, entity_key: str | None = None) -> dict[str, Any]:
        obj = objects.get(object_id)
        payload = entities.get(entity_key) or {}
        if obj:
            number = obj.object_number
            title = obj.title_links[0].title if obj.title_links else obj.object_name
            creator = _creator_names(obj.creators)
        else:
            number = payload.get("object_number") or payload.get("accession_number")
            title = payload.get("title") or payload.get("name")
            creator = _creator_names(payload.get("creators") or payload.get("artist") or payload.get("creator"))
        return {
            "object_id": str(object_id) if object_id else "",
            "object_number": str(number or ""),
            "display_title": str(title or "Untitled"),
            "display_artist": creator,
            "lender_name": lenders.get(object_id, ""),
            "packing_notes": packing_notes.get(object_id, ""),
            "section": "",
            "status_label": "",
            "notes": "",
            "placement_status": "",
            "placement_status_label": "",
            "wall_id": "",
            "mount_type": "",
        }

    rows: list[dict[str, Any]] = []
    by_object: dict[UUID, dict[str, Any]] = {}
    for eo in listed:
        entry = row(eo.object_id, eo.entity_key)
        entry["lender_name"] = entry["lender_name"] or loans_in.get(eo.loan_in_id, "")
        entry["section"] = eo.section or ""
        entry["status_label"] = OBJECT_STATUS_LABELS.get(eo.object_status, eo.object_status)
        entry["notes"] = "\n".join(n for n in (eo.special_requirements, eo.installation_notes) if n)
        rows.append(entry)
        if eo.object_id:
            by_object.setdefault(eo.object_id, entry)

    for p in placements:
        entry = by_object.get(p.source_id) if p.source_id else None
        if entry is None or entry["placement_status"]:
            # Not on the list, or hung twice.
            entry = row(p.source_id)
            rows.append(entry)
            entry["display_title"] = p.display_title or entry["display_title"]
            entry["display_artist"] = p.display_artist or entry["display_artist"]
        entry["placement_status"] = p.placement_status
        entry["placement_status_label"] = PLACEMENT_STATUS_LABELS.get(p.placement_status, p.placement_status)
        entry["wall_id"] = p.wall_id or ""
        entry["mount_type"] = p.mount_type or ""
    return rows
