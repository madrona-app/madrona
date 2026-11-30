"""The triggers that keep a Library record's updated_at (its OAI-PMH
datestamp) true when something a harvester receives changes: holdings,
copies, name and subject links, the headings themselves, shelving locations.

A test runs in one transaction, where now() does not move, so each test first
backdates the records and then checks which ones the change brought to now().
"""
from __future__ import annotations

from sqlalchemy import text

from tests.test_discover_library import _seed


def _backdate(db):
    db.execute(text("UPDATE library.bib_records SET updated_at = '2020-01-01'"))


def _touched(db, *records) -> list[bool]:
    return [
        db.execute(text("SELECT updated_at > '2021-01-01' FROM library.bib_records WHERE bib_record_id = :id"),
                   {"id": r.bib_record_id}).scalar()
        for r in records
    ]


def _bystander(db, org):
    from app.models import BibRecord

    other = BibRecord(organization_id=org.organization_id, title="Not involved")
    db.add(other)
    db.flush()
    return other


def test_renaming_a_heading_touches_the_records_that_use_it(db_session):
    from app.models import LibraryName, LibrarySubject

    s = _seed(db_session)
    other = _bystander(db_session, s.org)
    _backdate(db_session)
    name = db_session.query(LibraryName).filter(LibraryName.organization_id == s.org.organization_id).one()
    name.heading = "Writer, Anne"
    db_session.flush()
    assert _touched(db_session, s.rec, other) == [True, False]

    _backdate(db_session)
    subject = db_session.query(LibrarySubject).filter(LibrarySubject.organization_id == s.org.organization_id).one()
    subject.notes = "only a note"  # not part of a harvested record
    db_session.flush()
    assert _touched(db_session, s.rec) == [False]
    subject.heading = "Made-up examples"
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]


def test_moving_or_renaming_a_location_touches_what_is_shelved_under_it(db_session):
    from app.models import ShelvingLocation

    s = _seed(db_session)
    building = ShelvingLocation(organization_id=s.org.organization_id, name="Main")
    db_session.add(building)
    db_session.flush()
    _backdate(db_session)
    db_session.get(ShelvingLocation, s.room.location_id).parent_id = building.location_id
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]
    _backdate(db_session)
    building.name = "Central"  # the room's path changes with it
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]


def test_holdings_and_copies_count_but_staff_only_and_circulation_do_not(db_session):
    from app.models import BibHolding, BibItem

    s = _seed(db_session)
    holding = db_session.query(BibHolding).filter(
        BibHolding.bib_record_id == s.rec.bib_record_id, BibHolding.suppressed == False,  # noqa: E712
    ).one()
    item = db_session.query(BibItem).filter(BibItem.holding_id == holding.holding_id).first()

    _backdate(db_session)
    holding.staff_note = "changed"
    item.status = "checked_out"
    db_session.flush()
    assert _touched(db_session, s.rec) == [False]

    holding.call_number = "QA1 .W7"
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]

    _backdate(db_session)
    item.enumeration = "v.9"
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]

    _backdate(db_session)
    db_session.delete(item)
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]


def test_withdrawing_a_copy_counts_but_its_other_flags_do_not(db_session):
    """A withdrawn copy leaves what harvesters receive; damage, loan and
    access flags are not in it."""
    from app.models import BibHolding, BibItem

    s = _seed(db_session)
    holding = db_session.query(BibHolding).filter(
        BibHolding.bib_record_id == s.rec.bib_record_id, BibHolding.suppressed == False,  # noqa: E712
    ).one()
    item = db_session.query(BibItem).filter(BibItem.holding_id == holding.holding_id).first()

    _backdate(db_session)
    item.damaged, item.not_for_loan, item.restricted = True, True, True
    db_session.flush()
    assert _touched(db_session, s.rec) == [False]

    item.withdrawn = True
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]

    _backdate(db_session)
    item.withdrawn = False
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]


def test_links_added_and_removed(db_session):
    from app.models import BibRecordSubject

    s = _seed(db_session)
    _backdate(db_session)
    link = db_session.query(BibRecordSubject).filter(BibRecordSubject.bib_record_id == s.rec.bib_record_id).one()
    db_session.delete(link)
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]


def test_deleting_a_record_with_its_holdings_is_not_an_error(db_session):
    from app.models import BibRecord

    s = _seed(db_session)
    db_session.delete(db_session.get(BibRecord, s.rec.bib_record_id))
    db_session.flush()  # holdings, copies and links go by cascade; their triggers find no record


def test_copy_notes_added_changed_and_removed(db_session):
    from app.models import BibCopyNote

    s = _seed(db_session)
    other = _bystander(db_session, s.org)
    _backdate(db_session)
    note = BibCopyNote(organization_id=s.org.organization_id, bib_record_id=s.rec.bib_record_id,
                       note_type="provenance", text="Bookplate.", is_private=True)
    db_session.add(note)
    db_session.flush()
    assert _touched(db_session, s.rec, other) == [True, False]
    _backdate(db_session)
    note.is_private = False  # a private note made public reaches harvesters
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]
    _backdate(db_session)
    db_session.delete(note)
    db_session.flush()
    assert _touched(db_session, s.rec) == [True]
