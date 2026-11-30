"""Library: notes about the library's own copy, and provenance roles for names

library.bib_copy_notes holds what is true of the library's copy rather than
of the edition: MARC 541 (source of acquisition), 561 (ownership and
custodial history), 562 (copy identification), 563 (binding) and 583
(action), each with a privacy flag, and optionally narrowed to one holding or
item. Org isolation by row-level security, seeded on boot like the other
Library tables.

Names on a record may now have provenance roles: former owner, donor,
bookseller, binder, inscriber, annotator, autographer, dedicatee.

Records imported before this keep those MARC fields only in marc_json, and
export now writes them from copy notes, so they are copied into notes here,
the way an import now reads them.

Revision ID: 98b40be89e09
Revises: 5d9a7c3e1b84
Create Date: 2026-11-30 15:00:00
"""
# MADRONA_MIGRATION_STRATEGY: owner
import json
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "98b40be89e09"
down_revision: Union[str, None] = "5d9a7c3e1b84"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ROLES_BEFORE = (
    "author", "editor", "translator", "illustrator", "narrator", "transcriber",
    "compiler", "contributor", "publisher", "other",
)
_ROLES = (
    "author", "editor", "translator", "illustrator", "narrator", "transcriber",
    "compiler", "contributor", "publisher",
    "former_owner", "donor", "bookseller", "binder", "inscriber", "annotator", "autographer", "dedicatee",
    "other",
)
_NOTE_TYPES = ("acquisition", "provenance", "copy_identification", "binding", "action")

# The import rules as of this migration (services/marc_crosswalk._copy_notes),
# copied so later changes to the service cannot change what this did.
_TYPE_BY_TAG = {"541": "acquisition", "561": "provenance", "562": "copy_identification",
                "563": "binding", "583": "action"}
_PRIVACY_TAGS = ("541", "561", "583")
_PRIVATE_BY_DEFAULT = ("acquisition", "action")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _exists() -> bool:
    # On a fresh database the consolidated migration builds it from the models.
    return bool(op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'library' AND table_name = 'bib_copy_notes'"
    )).scalar())


def _set_roles(roles: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE library.bib_record_names DROP CONSTRAINT IF EXISTS check_bib_record_name_role")
    op.execute(f"ALTER TABLE library.bib_record_names ADD CONSTRAINT check_bib_record_name_role "
               f"CHECK ({_in('role', roles)})")


def _notes_from(marc: dict) -> list[dict]:
    notes = []
    for entry in marc.get("fields") or []:
        if not isinstance(entry, dict) or len(entry) != 1:
            continue
        (tag, body), = entry.items()
        kind = _TYPE_BY_TAG.get(tag)
        if kind is None or not isinstance(body, dict):
            continue
        pairs = []
        for sub in body.get("subfields") or []:
            if isinstance(sub, dict) and len(sub) == 1:
                (code, value), = sub.items()
                if isinstance(value, str):
                    pairs.append([code, value])
        ind1 = body.get("ind1") or " "
        if tag in _PRIVACY_TAGS and ind1 in ("0", "1"):
            private = ind1 == "0"
        else:
            private = kind in _PRIVATE_BY_DEFAULT
        materials = " ".join(v.strip() for c, v in pairs if c == "3" and v.strip()).rstrip(" /:;,=") or None
        kept = [[c, v] for c, v in pairs if c not in "3568"]
        public = [[c, v] for c, v in kept if c != "x"]
        text = " ".join(v.strip() for _, v in public if v.strip())
        if text:
            notes.append({"kind": kind, "text": text, "materials": materials, "private": private, "subs": public})
        hidden = [[c, v] for c, v in kept if c == "x" and v.strip()]
        if hidden:
            notes.append({"kind": kind, "text": " ".join(v.strip() for _, v in hidden), "materials": materials,
                          "private": True, "subs": hidden})
    return notes


def _backfill() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT r.bib_record_id, r.organization_id, r.marc_json FROM library.bib_records r "
        "WHERE r.marc_json IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM library.bib_copy_notes n WHERE n.bib_record_id = r.bib_record_id) "
        "AND jsonb_path_exists(r.marc_json, '$.fields[*] ? (exists(@.\"541\") || exists(@.\"561\") || "
        "exists(@.\"562\") || exists(@.\"563\") || exists(@.\"583\"))')"
    )).all()
    insert = sa.text(
        "INSERT INTO library.bib_copy_notes (copy_note_id, organization_id, bib_record_id, note_type, text, "
        "materials_specified, is_private, marc_subfields, display_order, created_at, updated_at) "
        "VALUES (:id, :org, :rec, :kind, :text, :materials, :private, CAST(:subs AS jsonb), :order, now(), now())"
    )
    for record_id, org_id, marc in rows:
        marc = marc if isinstance(marc, dict) else json.loads(marc)
        values = [
            {"id": uuid.uuid4(), "org": org_id, "rec": record_id, "kind": n["kind"], "text": n["text"],
             "materials": (n["materials"] or None) and n["materials"][:500], "private": n["private"],
             "subs": json.dumps(n["subs"]), "order": order}
            for order, n in enumerate(_notes_from(marc), 1)
        ]
        if values:
            bind.execute(insert, values)


def upgrade() -> None:
    if not _exists():
        op.create_table(
            "bib_copy_notes",
            sa.Column("copy_note_id", postgresql.UUID(as_uuid=True), primary_key=True,
                      server_default=sa.text("gen_random_uuid()")),
            sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("public.organizations.organization_id", ondelete="CASCADE"), nullable=False),
            sa.Column("bib_record_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("library.bib_records.bib_record_id", ondelete="CASCADE"), nullable=False),
            sa.Column("holding_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("library.bib_holdings.holding_id", ondelete="CASCADE"), nullable=True),
            sa.Column("item_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("library.bib_items.item_id", ondelete="CASCADE"), nullable=True),
            sa.Column("note_type", sa.String(30), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("materials_specified", sa.String(500), nullable=True),
            sa.Column("is_private", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("marc_subfields", postgresql.JSONB(), nullable=True),
            sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("created_by", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("public.users.user_id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("updated_by", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("public.users.user_id", ondelete="SET NULL"), nullable=True),
            sa.CheckConstraint(_in("note_type", _NOTE_TYPES), name="check_bib_copy_note_type"),
            sa.CheckConstraint("holding_id IS NULL OR item_id IS NULL", name="check_bib_copy_note_one_scope"),
            schema="library",
        )
        op.create_index("ix_bib_copy_notes_record", "bib_copy_notes", ["organization_id", "bib_record_id"],
                        schema="library")
        op.create_index("ix_bib_copy_notes_holding", "bib_copy_notes", ["holding_id"], schema="library")
        op.create_index("ix_bib_copy_notes_item", "bib_copy_notes", ["item_id"], schema="library")
    _set_roles(_ROLES)
    _backfill()


def downgrade() -> None:
    # Names with a provenance role have no older role to fall back to; they
    # become "other", which the earlier constraint allows. A name a record
    # already has as "other", or with two provenance roles, keeps one link.
    new_role = lambda alias: f"NOT ({_in(alias + '.role', _ROLES_BEFORE)})"  # noqa: E731
    op.execute(
        "DELETE FROM library.bib_record_names a USING library.bib_record_names b "
        "WHERE a.bib_record_id = b.bib_record_id AND a.name_id = b.name_id AND a.link_id <> b.link_id "
        f"AND {new_role('a')} AND (b.role = 'other' OR ({new_role('b')} AND b.link_id < a.link_id))"
    )
    op.execute(f"UPDATE library.bib_record_names SET role = 'other' WHERE {new_role('bib_record_names')}")
    _set_roles(_ROLES_BEFORE)
    if _exists():
        op.drop_table("bib_copy_notes", schema="library")
