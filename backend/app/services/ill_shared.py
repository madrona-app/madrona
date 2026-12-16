"""Interlibrary loan: the shared catalog (models/ill_catalog.py IllRecord).

What services/ill_harvest.py copies from the libraries' catalogs: how a record
is kept (``row_of``), and how it is found again (``find``, ``titled``), as the
same titles that searching the catalogs themselves finds
(services/ill_search.py).

Words are found as they are and by their stems, whatever their case, accents
and punctuation. What comes first is what has the words in its title, then
what is by them, about them, or mentions them; of those, what more catalogs
have.
"""

from __future__ import annotations

import json
import uuid
from typing import Iterable

from pymarc import Record
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Session

from app.connectors.core import library_system
from app.connectors.core.library_system import NOT_LENT, UNKNOWN, CatalogSearch, Copy
from app.services import ill_search, marc_crosswalk
from app.services.ill_search import Catalog, Hit, normal, normal_title

# How many records that fit are put in order: of more than that, which is
# best isn't worth the wait.
MOST_RANKED = 4000
# How much of a record can be found by, and how many of its copies are kept.
MOST_TITLE, MOST_NAMES, MOST_SUBJECTS, MOST_REST = 1500, 1500, 2000, 4000
MOST_COPIES = 300

_IDS = bindparam("ids", type_=ARRAY(UUID(as_uuid=True)))


# ---------------------------------------------------------------------------
# Keeping a record
# ---------------------------------------------------------------------------

def _all(record: Record, tags: tuple[str, ...], codes: str) -> Iterable[str]:
    for f in record.get_fields(*tags):
        yield " ".join(s.value for s in f.subfields if s.code in codes)


def _words(parts: Iterable[str], most: int) -> str:
    return normal(" ".join(parts))[:most]


def is_hidden(record: Record, config: dict) -> bool:
    """Whether a library keeps a record from its own readers."""
    if (config.get("copies") or "marc") == "koha":
        return any(v.strip() == "1" for f in record.get_fields("942") for v in f.get_subfields("n"))
    return False


def row_of(record: Record, config: dict) -> dict | None:
    """A catalog's record as the shared catalog keeps it; None if it isn't
    something to lend."""
    about = ill_search.about(record)
    if about is None or is_hidden(record, config):
        return None
    number, _ = marc_crosswalk.control_number(record)
    copies = library_system.copies_of(record, None, config)
    as_was = not library_system.is_asked(config)
    isbns = [form for f in record.get_fields("020") for value in f.get_subfields("a")
             for form in library_system.isbn_forms(value.split()[0] if value.split() else "")]
    key = about.pop("key")
    row = {
        "key": key,
        "plain_title": normal_title(about["title"])[:200],
        "about": json.dumps({**about, "number": number}, ensure_ascii=False),
        "copies": json.dumps([_kept(c, as_was) for c in copies[:MOST_COPIES]], ensure_ascii=False),
        "titles": _words([
            *_all(record, ("245",), "abnp"), *_all(record, ("130", "240", "246", "247", "740"), "abnp"),
            *_all(record, ("700", "710"), "t")], MOST_TITLE),
        "names": _words([
            *_all(record, ("100", "110", "111", "700", "710", "711"), "abcq"), *_all(record, ("245",), "c")], MOST_NAMES),
        "subjects": _words(_all(record, ("600", "610", "611", "630", "648", "650", "651", "653", "655"), "abcdvxyz"),
                           MOST_SUBJECTS),
        "rest": _words([
            *isbns, *_all(record, ("010", "022"), "a"), about["oclc"] or "", *_all(record, ("440", "490", "830"), "a"),
            *_all(record, ("260", "264"), "b"), *_all(record, ("505", "520"), "abtr")], MOST_REST),
    }
    # What the database can't keep.
    return {k: v.replace("\x00", "").replace("\\u0000", "") if isinstance(v, str) else v for k, v in row.items()}


def _kept(copy: Copy, as_was: bool = False) -> dict:
    """``as_was``: with whether it is in, of a system that can't be asked."""
    out = {"library": copy.library, "location": copy.location, "call": copy.call_number}
    out = {k: v for k, v in out.items() if v}
    if copy.status == NOT_LENT:
        out["kept_back"] = True
    elif as_was and copy.status != UNKNOWN:
        out["status"] = copy.status
        if copy.due:
            out["due"] = copy.due
    if copy.count != 1:
        out["count"] = copy.count
    return out


def _copy(kept: dict, as_was: bool) -> Copy:
    """Whether a copy was in when it was copied here says nothing of now,
    unless there is nobody to ask (``as_was``)."""
    said = kept.get("status", UNKNOWN) if as_was else UNKNOWN
    return Copy(library=kept.get("library"), location=kept.get("location"), call_number=kept.get("call"),
                status=NOT_LENT if kept.get("kept_back") else said,
                due=kept.get("due") if as_was else None, count=kept.get("count", 1))


def _vector(name: str, weight: str, *, stems: bool = True) -> str:
    made = [f"setweight(to_tsvector('pg_catalog.simple', :{name}), '{weight}')"]
    if stems:
        made.append(f"setweight(to_tsvector('pg_catalog.english', :{name}), '{weight}')")
    return " || ".join(made)


_KEEP = text(f"""
    INSERT INTO library.ill_records
        (organization_id, connector_instance_id, source_id, generation, key, plain_title, about, copies, words)
    VALUES (:organization_id, :connector_instance_id, :source_id, :generation, :key, :plain_title,
            CAST(:about AS jsonb), CAST(:copies AS jsonb),
            {_vector("titles", "A")} || {_vector("names", "B", stems=False)} || {_vector("subjects", "C")}
            || {_vector("rest", "D")})
    ON CONFLICT (connector_instance_id, source_id) DO UPDATE SET
        generation = excluded.generation, key = excluded.key, plain_title = excluded.plain_title,
        about = excluded.about, copies = excluded.copies, words = excluded.words
""")


def keep(db: Session, org_id: uuid.UUID, connection_id: uuid.UUID, generation: int, rows: list[dict]) -> None:
    """Put records in the shared catalog, each with its ``source_id``."""
    if rows:
        db.execute(_KEEP, [{**row, "organization_id": org_id, "connector_instance_id": connection_id,
                            "generation": generation} for row in rows])


# ---------------------------------------------------------------------------
# Finding them
# ---------------------------------------------------------------------------

def _query(search: CatalogSearch) -> tuple[str, dict[str, str]] | None:
    """What to look for, in SQL and its parameters; None if it is nothing."""
    parts: list[str] = []
    values: dict[str, str] = {}

    def look_for(name: str, said: str, where: str, *, stems: bool = True, any_of: bool = False) -> None:
        words = list(dict.fromkeys(normal(said).split()))[:20]
        if not words:
            return
        values[name] = (" | " if any_of else " & ").join(f"'{w}'{where}" for w in words)
        asked = f"to_tsquery('pg_catalog.simple', :{name})"
        # The stems alone, so that "dogs" finds "dog"; but not of the little
        # words, which have none, and may be all there is ("It").
        parts.append(f"({asked} || to_tsquery('pg_catalog.english', :{name}))" if stems else asked)

    look_for("anywhere", search.anywhere, "")
    look_for("title", search.title, ":A")
    look_for("author", search.author, ":B", stems=False)
    look_for("subject", search.subject, ":C")
    look_for("isbn", " ".join(library_system.isbn_forms(search.isbn)) if search.isbn.strip() else "", ":D",
             stems=False, any_of=True)
    return (" && ".join(parts), values) if parts else None


_MINE = "r.organization_id = :org AND r.connector_instance_id = ANY(:ids)"


def find(db: Session, org_id: uuid.UUID, catalogs: list[Catalog], search: CatalogSearch,
         most: int = ill_search.MAX_TITLES) -> tuple[list[Hit], bool]:
    """The titles the shared catalog has in ``catalogs``, best first, and
    whether there are more than ``most``."""
    shared = [c for c in catalogs if c.shared]
    query = _query(search)
    if not shared or query is None:
        return [], False
    sql, values = query
    # What is called just what was asked for, however much else fits.
    asked = normal_title(search.title or search.anywhere)[:200]
    ranked = db.execute(text(f"""
        WITH q AS MATERIALIZED (SELECT {sql} AS q),
        found AS (
            (SELECT r.key, r.connector_instance_id AS c, r.plain_title, r.words FROM library.ill_records r, q
             WHERE {_MINE} AND r.plain_title = :asked AND r.words @@ q.q LIMIT :ranked)
            UNION ALL
            (SELECT r.key, r.connector_instance_id, r.plain_title, r.words FROM library.ill_records r, q
             WHERE {_MINE} AND r.words @@ q.q LIMIT :ranked)
        )
        SELECT f.key FROM found f, q GROUP BY f.key
        ORDER BY bool_or(f.plain_title = :asked) DESC,
                 max(ts_rank('{{0.05, 0.2, 0.4, 1}}', f.words, q.q, 1)) * (1 + ln(count(DISTINCT f.c)) / 5) DESC, f.key
        LIMIT :most
    """).bindparams(_IDS), {
        **values, "org": org_id, "ids": [uuid.UUID(c.connection_id) for c in shared], "asked": asked,
        "ranked": MOST_RANKED, "most": most + 1,
    }).scalars().all()
    return _hits(db, org_id, shared, ranked[:most]), len(ranked) > most


def titled(db: Session, org_id: uuid.UUID, catalogs: list[Catalog], key: str) -> list[Hit]:
    """One title, wherever the shared catalog has it in ``catalogs``."""
    return _hits(db, org_id, [c for c in catalogs if c.shared], [key])


def _hits(db: Session, org_id: uuid.UUID, catalogs: list[Catalog], keys: list[str]) -> list[Hit]:
    if not keys or not catalogs:
        return []
    by_id = {c.connection_id: c for c in catalogs}
    place = {key: i for i, key in enumerate(keys)}
    out = []
    for key, connection_id, about, copies in db.execute(text(f"""
        SELECT r.key, r.connector_instance_id, r.about, r.copies FROM library.ill_records r
        WHERE {_MINE} AND r.key = ANY(:keys) ORDER BY r.connector_instance_id, r.source_id
    """).bindparams(_IDS), {"org": org_id, "ids": [uuid.UUID(i) for i in by_id], "keys": keys}):
        about = dict(about)
        catalog = by_id[str(connection_id)]
        holdings = ill_search.holdings_of(
            catalog, [_copy(c, catalog.as_of is not None) for c in copies], about.pop("number", None), checked=False)
        if holdings:
            out.append(Hit(key=key, **about, holdings=holdings, position=place[key]))
    return out
