"""Import MARC records into Library: preview first, then import.

The preview reads the file and reports what an import would do: the records
by type, the ones that look like records the library already has (the same
ISBN, LCCN or OCLC number, this library's own record number from an earlier
export, or a repeat within the file), the location codes it cannot place, and
every warning and unreadable record. Nothing is written.

The import writes the records in one transaction, with their names, subjects,
holdings and items:
  * names match the library's own name headings by Library of Congress
    identifier, then by heading; the rest are added to the name list;
  * subjects match by vocabulary and identifier, then by heading; the rest are
    added to the subject list;
  * holdings are shelved at the library location whose code (852 $b) or name
    (852 $c) matches. A code that matches nothing is kept in the holding's
    shelving notes, and no location is created;
  * an item whose barcode the library already uses is left out, with a
    warning, so an import never moves a barcode from one copy to another;
  * notes about the copy (541, 561, 562, 563, 583) become the record's copy
    notes, private where the field says so (first indicator 0). A note whose
    $5 names another library is about that library's copy, and is left out
    when the library has set its MARC organization code; without one there
    is no telling, so the note is kept and the import says so.

Collections is never read or written: these are the library's own records.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from pymarc import Record
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import (
    BibCopyNote,
    BibHolding,
    BibItem,
    BibRecord,
    BibRecordName,
    BibRecordSubject,
    LibraryName,
    LibrarySubject,
    ShelvingLocation,
)
from app.services import marc_crosswalk as mc
from app.services.library_copy_notes import TYPE_LABELS
from app.services.library_settings import marc_org_code

DUPLICATE_KEYS = ("isbn", "lccn", "oclc_number")
_KEY_LABELS = {"isbn": "ISBN", "lccn": "LCCN", "oclc_number": "OCLC number", "own_number": "record number"}
PREVIEW_LIMIT = 2000


@dataclass
class Planned:
    index: int
    data: mc.LibraryData
    duplicate: str | None  # why it looks like a record already held, or None


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def _own_number(record: Record, org_code: str | None) -> str | None:
    """The id of a record of this library's, when the record carries one: an
    export from here names the record in 001, with the library's code in 003."""
    number, org = mc.control_number(record)
    if not number or not mc.same_code(org, org_code):
        return None
    try:
        return str(UUID(number))
    except ValueError:
        return None


def _keep_own_notes(lib: mc.LibraryData, org_code: str | None, named: set[str]) -> None:
    """Leave out the notes about another library's copy ($5 names it). Without
    the library's own code there is no telling; ``named`` collects the codes
    seen, so the caller can say so."""
    kept = []
    for n in lib.copy_notes:
        if n.institution and not org_code:
            named.add(n.institution)
        if n.institution and org_code and not mc.same_code(n.institution, org_code):
            tag = mc.COPY_NOTE_TAGS[n.note_type]
            lib.warnings.append(
                f"Left out a {TYPE_LABELS[n.note_type].lower()} note ({tag}) about another library's copy "
                f"($5 {n.institution})."
            )
            continue
        kept.append(n)
    lib.copy_notes = kept


def _unchecked_notes_warning(named: set[str]) -> list[str]:
    if not named:
        return []
    return [
        f"Notes about copies here name the library that holds the copy ($5: {', '.join(sorted(named))}). "
        "They are imported as this library's. To leave out notes about other libraries' copies, set the "
        "library's MARC organization code in Library settings before importing."
    ]


def _plan(db: Session, org_id: UUID, data: bytes) -> tuple[list[Planned], list[str], list[str]]:
    """The records to write, the records that could not be read, and warnings
    about the file as a whole."""
    records, errors = mc.read_records(data)
    org_code = marc_org_code(db, org_id)
    named: set[str] = set()
    parsed: list[tuple[int, mc.LibraryData, str | None]] = []
    for index, record in records:
        lib = mc.to_library(record)
        if not lib.columns["title"]:
            errors.append(f"Record {index} has no title (245 $a) and was left out.")
            continue
        _keep_own_notes(lib, org_code, named)
        parsed.append((index, lib, _own_number(record, org_code)))

    # Existing records with the same identifiers, looked up in one query per key.
    existing: dict[tuple[str, str], str] = {}
    own_numbers = {own for _, _, own in parsed if own}
    if own_numbers:
        for record_id, title in (
            db.query(BibRecord.bib_record_id, BibRecord.title)
            .filter(BibRecord.organization_id == org_id, BibRecord.bib_record_id.in_(own_numbers))
            .all()
        ):
            existing[("own_number", str(record_id))] = title
    for key in DUPLICATE_KEYS:
        values = {lib.columns[key] for _, lib, _ in parsed if lib.columns.get(key)}
        if not values:
            continue
        column = getattr(BibRecord, key)
        for value, title in (
            db.query(column, BibRecord.title)
            .filter(BibRecord.organization_id == org_id, column.in_(values))
            .all()
        ):
            existing.setdefault((key, value), title)

    planned: list[Planned] = []
    seen: dict[tuple[str, str], int] = {}
    for index, lib, own in parsed:
        # This library's own record number first: it is the surest match.
        keys = [("own_number", own)] + [(key, lib.columns.get(key)) for key in DUPLICATE_KEYS]
        keys = [(key, value) for key, value in keys if value]
        duplicate = None
        for key, value in keys:
            if (key, value) in existing:
                duplicate = f"Same {_KEY_LABELS[key]} as “{existing[(key, value)]}”, already in the library"
                break
            if (key, value) in seen:
                duplicate = f"Same {_KEY_LABELS[key]} as record {seen[(key, value)]} in this file"
                break
        for key, value in keys:
            seen.setdefault((key, value), index)
        planned.append(Planned(index=index, data=lib, duplicate=duplicate))
    return planned, errors, _unchecked_notes_warning(named)


def _locations(db: Session, org_id: UUID) -> tuple[dict[str, UUID], dict[str, UUID]]:
    """The library's locations by code, and by name or path ("Main Library,
    Reading Room", as an export from here writes 852 $c and 876 $l)."""
    from app.services.library_locations import location_paths

    by_code: dict[str, UUID] = {}
    by_name: dict[str, UUID] = {}
    for loc_id, code, name in db.query(
        ShelvingLocation.location_id, ShelvingLocation.code, ShelvingLocation.name,
    ).filter(ShelvingLocation.organization_id == org_id).all():
        if code:
            by_code.setdefault(_norm(code), loc_id)
        by_name.setdefault(_norm(name), loc_id)
    for loc_id, where in location_paths(db, org_id).items():
        by_name.setdefault(_norm(where.path), loc_id)
    return by_code, by_name


def _place(holding: mc.HoldingData, by_code: dict, by_name: dict) -> UUID | None:
    if holding.location_code and _norm(holding.location_code) in by_code:
        return by_code[_norm(holding.location_code)]
    if holding.location_name and _norm(holding.location_name) in by_name:
        return by_name[_norm(holding.location_name)]
    return None


def _place_label(label: str | None, by_code: dict, by_name: dict) -> UUID | None:
    """A location named by code, name or path (876 $l)."""
    key = _norm(label)
    return (by_code.get(key) or by_name.get(key)) if key else None


def preview(db: Session, org_id: UUID, data: bytes) -> dict:
    planned, errors, warnings = _plan(db, org_id, data)
    by_code, by_name = _locations(db, org_id)
    by_type: dict[str, int] = {}
    unknown_locations: set[str] = set()
    summaries = []
    for p in planned:
        cols = p.data.columns
        by_type[cols["record_type"]] = by_type.get(cols["record_type"], 0) + 1
        for h in p.data.holdings:
            if (h.location_code or h.location_name) and _place(h, by_code, by_name) is None:
                unknown_locations.add(h.location_code or h.location_name)
            for i in h.items:
                if i.temporary_location and _place_label(i.temporary_location, by_code, by_name) is None:
                    unknown_locations.add(i.temporary_location)
        if len(summaries) < PREVIEW_LIMIT:
            summaries.append({
                "index": p.index,
                "title": cols["title"],
                "record_type": cols["record_type"],
                "statement_of_responsibility": cols["statement_of_responsibility"],
                "date_display": cols["date_display"],
                "isbn": cols["isbn"],
                "names": len(p.data.names),
                "subjects": len(p.data.subjects),
                "holdings": len(p.data.holdings),
                "items": sum(len(h.items) for h in p.data.holdings),
                "copy_notes": len(p.data.copy_notes),
                "duplicate": p.duplicate,
                "warnings": p.data.warnings,
            })
    duplicates = sum(1 for p in planned if p.duplicate)
    return {
        "dry_run": True,
        "total": len(planned),
        "new": len(planned) - duplicates,
        "duplicates": duplicates,
        "by_type": by_type,
        "records": summaries,
        "errors": errors,
        "warnings": warnings,
        "unknown_locations": sorted(unknown_locations),
    }


class _Authorities:
    """The library's name and subject headings, matched or added once per import."""

    def __init__(self, db: Session, org_id: UUID, actor: UUID | None, planned: list[Planned]):
        self.db, self.org_id, self.actor = db, org_id, actor
        self.names_added = self.names_matched = self.subjects_added = self.subjects_matched = 0
        all_names = [n for p in planned for n in p.data.names]
        all_subjects = [s for p in planned for s in p.data.subjects]

        self.name_by_lc: dict[str, LibraryName] = {}
        self.name_by_heading: dict[tuple[str, str], LibraryName] = {}
        lc_ids = {n.lcnaf_id for n in all_names if n.lcnaf_id}
        headings = {_norm(n.heading) for n in all_names}
        if lc_ids or headings:
            q = db.query(LibraryName).filter(LibraryName.organization_id == org_id)
            for name in q.filter(
                (LibraryName.lcnaf_id.in_(lc_ids)) | (func.lower(LibraryName.heading).in_(headings))
            ).all():
                if name.lcnaf_id:
                    self.name_by_lc.setdefault(name.lcnaf_id, name)
                self.name_by_heading.setdefault((_norm(name.heading), name.name_type), name)

        self.subject_by_id: dict[tuple[str, str], LibrarySubject] = {}
        self.subject_by_heading: dict[tuple[str, str], LibrarySubject] = {}
        sub_ids = {s.authority_id for s in all_subjects if s.authority_id}
        sub_headings = {_norm(s.heading) for s in all_subjects}
        if sub_ids or sub_headings:
            q = db.query(LibrarySubject).filter(LibrarySubject.organization_id == org_id)
            for subject in q.filter(
                (LibrarySubject.authority_id.in_(sub_ids)) | (func.lower(LibrarySubject.heading).in_(sub_headings))
            ).all():
                if subject.authority_id:
                    self.subject_by_id.setdefault((subject.vocabulary, subject.authority_id), subject)
                self.subject_by_heading.setdefault((_norm(subject.heading), subject.vocabulary), subject)

    def name(self, n: mc.NameHeading) -> LibraryName:
        found = self.name_by_lc.get(n.lcnaf_id) if n.lcnaf_id else None
        if found is None:
            by_heading = self.name_by_heading.get((_norm(n.heading), n.name_type))
            # The same heading under another LC identifier is another person.
            if by_heading is not None and (not n.lcnaf_id or not by_heading.lcnaf_id):
                found = by_heading
        if found is not None:
            self.names_matched += 1
            return found
        name = LibraryName(
            organization_id=self.org_id, name_type=n.name_type, heading=n.heading, dates=n.dates,
            lcnaf_id=n.lcnaf_id, created_by_id=self.actor, updated_by_id=self.actor,
        )
        self.db.add(name)
        if n.lcnaf_id:
            self.name_by_lc[n.lcnaf_id] = name
        self.name_by_heading[(_norm(n.heading), n.name_type)] = name
        self.names_added += 1
        return name

    def subject(self, s: mc.SubjectHeading) -> LibrarySubject:
        found = self.subject_by_id.get((s.vocabulary, s.authority_id)) if s.authority_id else None
        if found is None:
            by_heading = self.subject_by_heading.get((_norm(s.heading), s.vocabulary))
            if by_heading is not None and (not s.authority_id or not by_heading.authority_id):
                found = by_heading
        if found is not None:
            self.subjects_matched += 1
            return found
        subject = LibrarySubject(
            organization_id=self.org_id, heading=s.heading, subject_type=s.subject_type, vocabulary=s.vocabulary,
            authority_id=s.authority_id, created_by_id=self.actor, updated_by_id=self.actor,
        )
        self.db.add(subject)
        if s.authority_id:
            self.subject_by_id[(s.vocabulary, s.authority_id)] = subject
        self.subject_by_heading[(_norm(s.heading), s.vocabulary)] = subject
        self.subjects_added += 1
        return subject


class _Writer:
    """Writes library records with their names, subjects, holdings and items.

    One writer serves one import, so a name or subject added for one record is
    matched, not added again, by the next.
    """

    def __init__(self, db: Session, org_id: UUID, actor: UUID | None, planned: list[Planned],
                 write_restricted: set[str] | frozenset):
        self.db, self.org_id, self.actor = db, org_id, actor
        self.write_restricted = write_restricted
        self.by_code, self.by_name = _locations(db, org_id)
        self.authorities = _Authorities(db, org_id, actor, planned)
        barcodes = {i.barcode for p in planned for h in p.data.holdings for i in h.items if i.barcode}
        self.taken = {
            b for (b,) in db.query(BibItem.barcode)
            .filter(BibItem.organization_id == org_id, BibItem.barcode.in_(barcodes)).all()
        } if barcodes else set()
        self.holdings = self.items = self.items_skipped = self.copy_notes = 0
        self.warnings: list[str] = []

    def write(self, p: Planned) -> BibRecord:
        db, org_id, actor = self.db, self.org_id, self.actor
        columns = {k: v for k, v in p.data.columns.items() if k not in self.write_restricted}
        record = BibRecord(
            organization_id=org_id, marc_json=p.data.marc_json,
            created_by_id=actor, updated_by_id=actor, **columns,
        )
        db.add(record)
        for w in p.data.warnings:
            self.warnings.append(f"Record {p.index}: {w}")

        linked_names: set[tuple[int, str]] = set()
        for order, n in enumerate(p.data.names, 1):
            name = self.authorities.name(n)
            key = (id(name), n.role)
            if key in linked_names:
                continue
            linked_names.add(key)
            db.add(BibRecordName(
                organization_id=org_id, record=record, name=name, role=n.role,
                display_order=order, created_by_id=actor,
            ))
        linked_subjects: set[int] = set()
        for order, s in enumerate(p.data.subjects, 1):
            subject = self.authorities.subject(s)
            if id(subject) in linked_subjects:
                continue
            linked_subjects.add(id(subject))
            db.add(BibRecordSubject(
                organization_id=org_id, record=record, subject=subject,
                display_order=order, created_by_id=actor,
            ))

        for h in p.data.holdings:
            location_id = _place(h, self.by_code, self.by_name)
            unplaced = (h.location_code or h.location_name) if location_id is None else None
            holding = BibHolding(
                organization_id=org_id, record=record, location_id=location_id,
                call_number=h.call_number, public_note=h.public_note, staff_note=h.staff_note,
                shelving_notes=f"Location from import: {unplaced}" if unplaced else None,
                created_by_id=actor, updated_by_id=actor,
            )
            db.add(holding)
            self.holdings += 1
            for i in h.items:
                if i.barcode and i.barcode in self.taken:
                    self.items_skipped += 1
                    self.warnings.append(
                        f"Record {p.index}: barcode {i.barcode} is already in use; that item was left out."
                    )
                    continue
                if i.barcode:
                    self.taken.add(i.barcode)
                temporary = _place_label(i.temporary_location, self.by_code, self.by_name)
                if i.temporary_location and temporary is None:
                    self.warnings.append(
                        f"Record {p.index}: temporary location {i.temporary_location} is not one of the "
                        "library's shelving locations; the copy was added without it."
                    )
                db.add(BibItem(
                    organization_id=org_id, holding=holding, barcode=i.barcode, copy_number=i.copy_number,
                    enumeration=i.enumeration, temporary_location_id=temporary, status="available",
                    created_by_id=actor, updated_by_id=actor,
                ))
                self.items += 1
        # Notes about the copy are the record's: MARC gives no reliable way to
        # tell which holding or item a bibliographic 561 means, beyond the
        # cataloger's words in $3, which are kept.
        for order, n in enumerate(p.data.copy_notes, 1):
            db.add(BibCopyNote(
                organization_id=org_id, record=record, note_type=n.note_type, text=n.text,
                materials_specified=n.materials_specified, is_private=n.is_private,
                marc_subfields=n.marc_subfields, display_order=order,
                created_by_id=actor, updated_by_id=actor,
            ))
            self.copy_notes += 1
        return record


def _check_title_writable(write_restricted: set[str] | frozenset) -> None:
    if "title" in write_restricted:
        raise mc.MARCError("You may not set the title of library records, so you cannot import them.")


def import_records(
    db: Session,
    org_id: UUID,
    data: bytes,
    actor: UUID | None,
    *,
    duplicates: str = "skip",
    write_restricted: set[str] | frozenset = frozenset(),
) -> dict:
    """Write the file's records. The caller commits.

    ``duplicates``: "skip" leaves out records that look like ones the library
    already has; "create" imports them anyway. ``write_restricted`` names the
    columns the caller may not write; those are left empty, as when the
    record is created by hand.
    """
    planned, errors, warnings = _plan(db, org_id, data)
    _check_title_writable(write_restricted)
    writer = _Writer(db, org_id, actor, planned, write_restricted)
    writer.warnings.extend(warnings)
    created = skipped = 0
    for p in planned:
        if p.duplicate and duplicates == "skip":
            skipped += 1
            continue
        writer.write(p)
        created += 1
    db.flush()
    return {
        "created": created,
        "skipped_duplicates": skipped,
        "names_added": writer.authorities.names_added,
        "names_matched": writer.authorities.names_matched,
        "subjects_added": writer.authorities.subjects_added,
        "subjects_matched": writer.authorities.subjects_matched,
        "holdings": writer.holdings,
        "items": writer.items,
        "items_skipped": writer.items_skipped,
        "copy_notes": writer.copy_notes,
        "warnings": writer.warnings,
        "errors": errors,
    }


def create_record(
    db: Session,
    org_id: UUID,
    record: Record,
    actor: UUID | None,
    *,
    write_restricted: set[str] | frozenset = frozenset(),
) -> tuple[BibRecord, dict]:
    """Write one MARC record, as an import of a one-record file would. The caller commits.

    Returns the new record and what was matched and added. Duplicates are the
    caller's to check (copy cataloging warns before it gets here).
    """
    _check_title_writable(write_restricted)
    lib = mc.to_library(record)
    if not lib.columns["title"]:
        raise mc.MARCError("The record has no title (245 $a).")
    named: set[str] = set()
    _keep_own_notes(lib, marc_org_code(db, org_id), named)
    planned = [Planned(index=1, data=lib, duplicate=None)]
    writer = _Writer(db, org_id, actor, planned, write_restricted)
    writer.warnings.extend(_unchecked_notes_warning(named))
    bib = writer.write(planned[0])
    db.flush()
    return bib, {
        "names_added": writer.authorities.names_added,
        "names_matched": writer.authorities.names_matched,
        "subjects_added": writer.authorities.subjects_added,
        "subjects_matched": writer.authorities.subjects_matched,
        "warnings": [w.removeprefix("Record 1: ") for w in writer.warnings],
    }
