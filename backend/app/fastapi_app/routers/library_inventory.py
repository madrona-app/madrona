"""Inventories (stocktaking) of the Library's shelves (FastAPI).

  GET    /api/organizations/{org_id}/library/inventories                       library.view
  POST   /api/organizations/{org_id}/library/inventories                       library.edit
  GET    /api/organizations/{org_id}/library/inventories/{id}                  library.view
  POST   /api/organizations/{org_id}/library/inventories/{id}/scans            library.edit
  GET    /api/organizations/{org_id}/library/inventories/{id}/results          library.view
  POST   /api/organizations/{org_id}/library/inventories/{id}/mark-missing     library.edit
  POST   /api/organizations/{org_id}/library/inventories/{id}/close            library.edit
  DELETE /api/organizations/{org_id}/library/inventories/{id}                  library.delete

What each does: services/library_inventory.py. Results come as the lists
on screen (the first ``SHOWN`` rows of each, and how many) or as one CSV
file with every row (``format=csv``). An inventory that marked copies
missing can't be deleted: close it instead, so what it did stays on record.
"""

from __future__ import annotations

import csv
import io
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.fastapi_app.dependencies.apps import require_app_permission
from app.fastapi_app.dependencies.auth import AuthContext
from app.fastapi_app.schemas.library import (
    LibraryInventoryCreate,
    LibraryInventoryDetail,
    LibraryInventoryListResponse,
    LibraryInventoryMarked,
    LibraryInventoryMarkMissing,
    LibraryInventoryResults,
    LibraryInventoryScanRequest,
    LibraryInventoryScanResponse,
)
from app.models import LibraryInventory, LibraryInventoryScan, User
from app.permissions import Permission
from app.services import library_csv, library_inventory, library_time
from app.services.library_inventory import InventoryRefused
from app.services.library_locations import location_paths

router = APIRouter(tags=["library"])

_APP = "library"
_BASE = "/api/organizations/{org_id}/library/inventories"
_VIEW = require_app_permission(_APP, Permission.LIBRARY_VIEW)
_EDIT = require_app_permission(_APP, Permission.LIBRARY_EDIT)
_DELETE = require_app_permission(_APP, Permission.LIBRARY_DELETE)

SHOWN = 500
RECENT = 50


def _get(db: Session, org_id: UUID, inventory_id: UUID, *, lock: bool = False) -> LibraryInventory:
    query = db.query(LibraryInventory).filter(
        LibraryInventory.organization_id == org_id, LibraryInventory.inventory_id == inventory_id,
    )
    inventory = (query.with_for_update() if lock else query).first()
    if inventory is None:
        raise HTTPException(status_code=404, detail="Inventory not found")
    return inventory


def _names(db: Session, inventories: list[LibraryInventory]) -> dict:
    ids = {i.started_by_id for i in inventories} | {i.closed_by_id for i in inventories}
    ids.discard(None)
    if not ids:
        return {}
    return {
        u.user_id: u.display_name or u.email
        for u in db.query(User.user_id, User.display_name, User.email).filter(User.user_id.in_(ids))
    }


def _scanned(db: Session, inventory_ids: list[UUID]) -> dict:
    from sqlalchemy import func

    if not inventory_ids:
        return {}
    return dict(
        db.query(LibraryInventoryScan.inventory_id, func.count())
        .filter(LibraryInventoryScan.inventory_id.in_(inventory_ids))
        .group_by(LibraryInventoryScan.inventory_id).all()
    )


def _out(inventory: LibraryInventory, paths: dict, names: dict, scanned: int) -> dict:
    return {
        "inventory_id": str(inventory.inventory_id),
        "name": inventory.name,
        "location_id": str(inventory.location_id),
        "location": paths[inventory.location_id].path if inventory.location_id in paths else "",
        "call_number_from": inventory.call_number_from,
        "call_number_to": inventory.call_number_to,
        "notes": inventory.notes,
        "status": inventory.status,
        "marked_missing": inventory.marked_missing,
        "started_at": inventory.started_at,
        "started_by": names.get(inventory.started_by_id),
        "closed_at": inventory.closed_at,
        "closed_by": names.get(inventory.closed_by_id),
        "scanned": scanned,
    }


def _scan_out(row: dict) -> dict:
    return {**row, "scan_id": str(row["scan_id"]), "item_id": str(row["item_id"]) if row["item_id"] else None}


def _detail(db: Session, org_id: UUID, inventory: LibraryInventory) -> dict:
    from sqlalchemy.orm import selectinload

    from app.models import BibHolding, BibItem

    paths = location_paths(db, org_id)
    counts = library_inventory.counts(db, inventory)
    recent = (
        db.query(LibraryInventoryScan)
        .filter(LibraryInventoryScan.inventory_id == inventory.inventory_id)
        .options(selectinload(LibraryInventoryScan.item).selectinload(BibItem.holding)
                 .selectinload(BibHolding.record))
        .order_by(LibraryInventoryScan.scanned_at.desc(), LibraryInventoryScan.scan_id.desc())
        .limit(RECENT).all()
    )
    return {
        **_out(inventory, paths, _names(db, [inventory]), counts["scanned"]),
        "counts": counts,
        "not_seen": library_inventory.not_seen_count(db, org_id, inventory),
        "recent": [_scan_out(library_inventory.scan_row(s, paths)) for s in recent],
    }


@router.get(_BASE, response_model=LibraryInventoryListResponse, summary="List inventories")
def list_inventories(org_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db)):
    inventories = (
        db.query(LibraryInventory).filter(LibraryInventory.organization_id == org_id)
        .order_by(LibraryInventory.status != "open", LibraryInventory.started_at.desc()).all()
    )
    paths = location_paths(db, org_id)
    names = _names(db, inventories)
    scanned = _scanned(db, [i.inventory_id for i in inventories])
    return {"items": [_out(i, paths, names, scanned.get(i.inventory_id, 0)) for i in inventories]}


@router.post(_BASE, status_code=201, response_model=LibraryInventoryDetail, summary="Start an inventory")
def start_inventory(
    org_id: UUID, body: LibraryInventoryCreate, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db),
):
    try:
        location_id = UUID(body.location_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Choose a shelving location") from None
    try:
        inventory = library_inventory.start(
            db, org_id, name=body.name, location_id=location_id, call_number_from=body.call_number_from,
            call_number_to=body.call_number_to, notes=body.notes, user_id=auth.user_id, now=library_time.now(),
        )
    except InventoryRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    db.commit()
    return _detail(db, org_id, inventory)


@router.get(_BASE + "/{inventory_id}", response_model=LibraryInventoryDetail, summary="Get an inventory")
def get_inventory(
    org_id: UUID, inventory_id: UUID, auth: AuthContext = Depends(_VIEW), db: Session = Depends(get_db),
):
    return _detail(db, org_id, _get(db, org_id, inventory_id))


@router.post(
    _BASE + "/{inventory_id}/scans", response_model=LibraryInventoryScanResponse, summary="Scan barcodes",
)
def scan_barcodes(
    org_id: UUID,
    inventory_id: UUID,
    body: LibraryInventoryScanRequest,
    auth: AuthContext = Depends(_EDIT),
    db: Session = Depends(get_db),
):
    inventory = _get(db, org_id, inventory_id)
    try:
        scans = library_inventory.scan(db, org_id, inventory, body.barcodes, user_id=auth.user_id,
                                       now=library_time.now())
    except InventoryRefused as exc:
        raise HTTPException(status_code=409 if inventory.status != "open" else 422, detail=str(exc)) from None
    db.commit()
    paths = location_paths(db, org_id)
    return {
        "scans": [_scan_out(library_inventory.scan_row(s, paths)) for s in scans],
        "counts": library_inventory.counts(db, inventory),
    }


_CSV_COLUMNS = (
    ("list", "List"), ("barcode", "Barcode"), ("title", "Title"), ("call_number", "Call number"),
    ("copy_label", "Copy"), ("location", "Location"), ("status", "Status now"), ("outcome_label", "Scan found"),
    ("item_status", "Status when scanned"), ("belongs_at", "Belongs at"), ("scanned_at", "Scanned"),
)


@router.get(
    _BASE + "/{inventory_id}/results", response_model=LibraryInventoryResults,
    summary="What an inventory found",
    responses={200: {"content": {"text/csv": {}}}},
)
def inventory_results(
    org_id: UUID,
    inventory_id: UUID,
    format: Literal["json", "csv"] = Query("json"),
    auth: AuthContext = Depends(_VIEW),
    db: Session = Depends(get_db),
):
    inventory = _get(db, org_id, inventory_id)
    lists = library_inventory.results(db, org_id, inventory)
    if format == "csv":
        zone = library_time.zone(db, org_id)
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow([label for _, label in _CSV_COLUMNS])
        for key, label in library_inventory.LISTS.items():
            for row in lists[key]:
                values = {**row, "list": label}
                if values.get("scanned_at"):
                    values["scanned_at"] = values["scanned_at"].astimezone(zone).strftime("%Y-%m-%d %H:%M")
                writer.writerow([library_csv.escape(str(values.get(field) or "")) for field, _ in _CSV_COLUMNS])
        filename = f"inventory-{inventory.started_at.astimezone(zone).date().isoformat()}.csv"
        return Response(
            content=(library_csv.BOM + buffer.getvalue()).encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return {
        "lists": [
            {"key": key, "label": label, "total": len(lists[key]),
             "rows": [{**r, "item_id": str(r["item_id"]) if r.get("item_id") else None} for r in lists[key][:SHOWN]]}
            for key, label in library_inventory.LISTS.items()
        ],
        "shown": SHOWN,
    }


@router.post(
    _BASE + "/{inventory_id}/mark-missing", response_model=LibraryInventoryMarked,
    summary="Mark copies not seen as missing",
)
def mark_missing(
    org_id: UUID,
    inventory_id: UUID,
    body: LibraryInventoryMarkMissing,
    auth: AuthContext = Depends(_EDIT),
    db: Session = Depends(get_db),
):
    inventory = _get(db, org_id, inventory_id)
    try:
        ids = [UUID(i) for i in body.item_ids]
    except ValueError:
        raise HTTPException(status_code=422, detail="Those aren't copies") from None
    try:
        marked, skipped = library_inventory.mark_missing(
            db, org_id, inventory, ids, user_id=auth.user_id, now=library_time.now(),
        )
    except InventoryRefused as exc:
        raise HTTPException(status_code=409 if inventory.status != "open" else 422, detail=str(exc)) from None
    db.commit()
    return {"marked": marked, "skipped": skipped,
            "not_seen": library_inventory.not_seen_count(db, org_id, inventory)}


@router.post(_BASE + "/{inventory_id}/close", response_model=LibraryInventoryDetail, summary="Close an inventory")
def close_inventory(
    org_id: UUID, inventory_id: UUID, auth: AuthContext = Depends(_EDIT), db: Session = Depends(get_db),
):
    inventory = _get(db, org_id, inventory_id, lock=True)
    try:
        library_inventory.close(inventory, user_id=auth.user_id, now=library_time.now())
    except InventoryRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    db.commit()
    return _detail(db, org_id, inventory)


@router.delete(_BASE + "/{inventory_id}", status_code=204, summary="Delete an inventory")
def delete_inventory(
    org_id: UUID, inventory_id: UUID, auth: AuthContext = Depends(_DELETE), db: Session = Depends(get_db),
):
    inventory = _get(db, org_id, inventory_id, lock=True)
    if inventory.marked_missing:
        raise HTTPException(
            status_code=409,
            detail="This inventory marked copies missing, so it stays on record. Close it instead.",
        )
    db.delete(inventory)
    db.commit()
    return Response(status_code=204)
