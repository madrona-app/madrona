"""The copy-notes migration fills notes from what older imports kept in
marc_json. It carries its own copy of the import rules, so later changes to
the service cannot change what it did; when it was written, the two agreed."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from app.services import marc_crosswalk as mc
from tests.test_marc_crosswalk import _copy_book

_PATH = Path(__file__).parent.parent / "migrations" / "versions" / "20261130_1500-98b40be89e09_library_copy_notes.py"


def _migration():
    spec = importlib.util.spec_from_file_location("copy_notes_migration", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_backfill_reads_marc_the_way_import_does():
    record = _copy_book()
    from_import = [(n.note_type, n.text, n.materials_specified, n.is_private, n.marc_subfields)
                   for n in mc.to_library(record).copy_notes]
    from_migration = [(n["kind"], n["text"], n["materials"], n["private"], n["subs"])
                      for n in _migration()._notes_from(record.as_dict())]
    assert from_migration == from_import
    assert len(from_import) == 8


def test_the_backfill_ignores_what_is_not_a_note():
    notes = _migration()._notes_from({"fields": [
        {"001": "x"}, {"561": {"ind1": " ", "ind2": " ", "subfields": [{"5": "XxU"}]}}, "junk", {"561": "junk"},
    ]})
    assert notes == []


def test_materials_specified_loses_only_its_joining_punctuation():
    from pymarc import Field, Subfield

    record = _copy_book()
    record.add_field(Field(tag="561", indicators=[" ", " "], subfields=[Subfield("3", "v. 3."), Subfield("a", "x")]))
    (last_import,) = [n.materials_specified for n in mc.to_library(record).copy_notes][-1:]
    (last_migration,) = [n["materials"] for n in _migration()._notes_from(record.as_dict())][-1:]
    assert last_import == last_migration == "v. 3."
