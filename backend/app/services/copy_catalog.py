"""Copy cataloging: find a record for a book in another catalog and copy it.

Staff look a book up by ISBN or LCCN in the catalogs this server is set up
to search (``LIBRARY_COPY_CATALOG_SOURCES``, in order) and add the record
they choose to the library. Each source is searched on its own, so a slow
one never holds up a fast one:

  * ``loc``: the Library of Congress catalog, through its SRU service. The
    records are full MARC 21 records, as the Library of Congress made them.
  * ``openlibrary``: Open Library. Its data is not MARC, so a short MARC
    record is built from it. Its author names are not authority headings
    (they are in direct order, "Ursula K. Le Guin"), so they are kept as
    uncontrolled names (720) rather than matched to the library's names, and
    its subjects as uncontrolled index terms (653).

What is copied leaves out the source library's own data: its holdings and
items (852, 876-878) and its local fields (9XX). The library adds its own
holdings once the record is in.

Every record a source returns must carry the ISBN or LCCN that was searched
for; a source's loose match on something else is not offered.
"""

from __future__ import annotations

import io
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Callable
from uuid import UUID

import requests
from pymarc import Field, Indicators, Record, Subfield
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import BibRecord
from app.services import marc_crosswalk as mc

logger = logging.getLogger(__name__)

LOC_SRU_URL = "https://lx2.loc.gov/sru/lcdb"
OPEN_LIBRARY_URL = "https://openlibrary.org/api/books"
MAX_CANDIDATES = 5
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_RECORD_JSON_BYTES = 300_000  # a MARC record is at most 99,999 bytes; JSON roughly doubles it

# Fields that belong to the library the record came from, not to the book.
_HOLDING_TAGS = ("852", "876", "877", "878")


class CopyCatalogError(ValueError):
    """The request cannot be searched: a malformed ISBN or LCCN, an unknown source."""


class SourceUnavailable(RuntimeError):
    """The source could not be reached or did not answer usefully."""


# ============================================================================
# Identifiers
# ============================================================================

def _isbn10_check(first9: str) -> str:
    total = sum((10 - i) * int(c) for i, c in enumerate(first9))
    check = (11 - total % 11) % 11
    return "X" if check == 10 else str(check)


def _isbn13_check(first12: str) -> str:
    total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(first12))
    return str((10 - total % 10) % 10)


def normalize_isbn(value: str) -> str:
    """An ISBN as 10 or 13 characters, without hyphens or spaces.

    The check digit is not enforced: books are printed with wrong ISBNs, and a
    catalog may record one (020 $z) so it can still be found.
    """
    cleaned = re.sub(r"[\s\-]", "", value or "").upper()
    if re.fullmatch(r"\d{9}[\dX]", cleaned) or re.fullmatch(r"\d{13}", cleaned):
        return cleaned
    raise CopyCatalogError("An ISBN has 10 or 13 digits (the last of a 10-digit ISBN may be X).")


def isbn_forms(isbn: str | None) -> set[str]:
    """The ISBN and, when its check digit is right, its other form (10 and 13)."""
    if not isbn:
        return set()
    forms = {isbn}
    if len(isbn) == 10 and isbn[9] == _isbn10_check(isbn[:9]):
        body = "978" + isbn[:9]
        forms.add(body + _isbn13_check(body))
    elif len(isbn) == 13 and isbn.startswith("978") and isbn[12] == _isbn13_check(isbn[:12]):
        forms.add(isbn[3:12] + _isbn10_check(isbn[3:12]))
    return forms


def normalize_lccn(value: str) -> str:
    """An LCCN in the Library of Congress's normalized form ("n78-890351" -> "n78890351").

    The rules are the Library of Congress's: remove blanks; drop a slash and
    everything after it; remove a hyphen and pad the digits after it to six.
    """
    lccn = re.sub(r"\s", "", value or "").lower()
    lccn = lccn.split("/", 1)[0]
    if "-" in lccn:
        prefix, _, serial = lccn.partition("-")
        if not serial.isdigit():
            raise CopyCatalogError("An LCCN has a number after its hyphen, as in 2009-8593.")
        lccn = prefix + serial.zfill(6)
    if re.fullmatch(r"[a-z]{0,3}\d{8}", lccn) or re.fullmatch(r"[a-z]{0,2}\d{10}", lccn):
        return lccn
    raise CopyCatalogError("That is not an LCCN. An LCCN looks like 2009008593 or 85-2.")


def _lccn_or_none(value: str | None) -> str | None:
    try:
        return normalize_lccn(value) if value else None
    except CopyCatalogError:
        return None


def record_isbns(record: Record) -> set[str]:
    found: set[str] = set()
    for f in record.get_fields("020"):
        for value in f.get_subfields("a", "z"):
            isbn = mc._isbn(value)
            if isbn:
                found |= isbn_forms(isbn)
    return found


def record_lccns(record: Record) -> set[str]:
    found = set()
    for f in record.get_fields("010"):
        for value in f.get_subfields("a", "z"):
            lccn = _lccn_or_none(value)
            if lccn:
                found.add(lccn)
    return found


def _carries(record: Record, kind: str, value: str) -> bool:
    if kind == "isbn":
        return bool(isbn_forms(value) & record_isbns(record))
    return value in record_lccns(record)


# ============================================================================
# Sources
# ============================================================================

# Both sources drop the odd request: the Library of Congress answered a burst
# of searches with 502s, and Open Library resets connections now and then. A
# dropped connection or a 5xx is tried once more; a timeout is not, since it
# has already made the person wait.
_RETRY_STATUSES = (500, 502, 503, 504)
_RETRY_DELAY_SECONDS = 0.5


def _get(url: str, params: dict, *, accept: str, label: str) -> requests.Response:
    from app.services.deployment_identity import outbound_user_agent

    timeout = get_settings().library_copy_catalog_timeout_seconds
    headers = {"Accept": accept, "User-Agent": outbound_user_agent()}
    for attempt in (1, 2):
        last = attempt == 2
        try:
            response = requests.get(url, params=params, timeout=timeout, headers=headers)
        except requests.Timeout:
            raise SourceUnavailable(f"{label} did not answer within {timeout:g} seconds.") from None
        except requests.RequestException as exc:
            logger.warning("Copy cataloging: %s could not be reached (attempt %s): %s", label, attempt, exc)
            if last:
                raise SourceUnavailable(f"{label} could not be reached.") from None
            time.sleep(_RETRY_DELAY_SECONDS)
            continue
        if response.status_code in _RETRY_STATUSES and not last:
            logger.warning("Copy cataloging: %s answered HTTP %s; trying again", label, response.status_code)
            time.sleep(_RETRY_DELAY_SECONDS)
            continue
        break
    if response.status_code != 200:
        logger.warning("Copy cataloging: %s answered HTTP %s", label, response.status_code)
        raise SourceUnavailable(f"{label} answered with an error (HTTP {response.status_code}).")
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise SourceUnavailable(f"{label} sent more than expected.")
    return response


def _search_loc(kind: str, value: str) -> list[Record]:
    import defusedxml.sax
    from pymarc.marcxml import XmlHandler
    from xml.sax.handler import feature_namespaces

    label = "The Library of Congress"
    # Both forms of an ISBN: a record may carry only the one it was printed with.
    values = sorted(isbn_forms(value)) if kind == "isbn" else [value]
    query = " or ".join(f"bath.{kind}={v}" for v in values)
    response = _get(
        LOC_SRU_URL,
        {
            "version": "1.1", "operation": "searchRetrieve",
            "query": query, "maximumRecords": str(MAX_CANDIDATES), "recordSchema": "marcxml",
        },
        accept="application/xml", label=label,
    )
    if b"diagnostic" in response.content and b"<record" not in response.content:
        logger.warning("Copy cataloging: SRU diagnostic for %s: %.300s", query, response.text)
        raise SourceUnavailable(f"{label} could not run the search.")
    handler = XmlHandler(normalize_form="NFC")
    parser = defusedxml.sax.make_parser()
    parser.setContentHandler(handler)
    parser.setFeature(feature_namespaces, 1)
    try:
        parser.parse(io.BytesIO(response.content))
    except Exception:  # noqa: BLE001 - any parse failure means the answer is unusable
        logger.warning("Copy cataloging: unreadable SRU response for %s", query)
        raise SourceUnavailable(f"{label} sent an answer that could not be read.") from None
    return list(handler.records)


def _strings(value) -> list[str]:
    """Open Library values: a string, a list of strings, or a list of {"name": ...}."""
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    out = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("name") or item.get("value")
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
    return out


# Open Library subjects include machine tags ("open_syllabus_project",
# "nyt:hardcover-fiction=2009-08-23"); they are not subjects.
_MACHINE_TAG = re.compile(r"[_:=]")


def _field(tag: str, ind1: str, ind2: str, *pairs: tuple[str, str | None]) -> Field | None:
    subfields = [Subfield(code, value) for code, value in pairs if value]
    return Field(tag=tag, indicators=Indicators(ind1, ind2), subfields=subfields) if subfields else None


def record_from_openlibrary(entry: dict, today: date | None = None) -> Record:
    """A short MARC record built from an Open Library books-API entry."""
    today = today or date.today()
    ids = entry.get("identifiers") if isinstance(entry.get("identifiers"), dict) else {}
    classes = entry.get("classifications") if isinstance(entry.get("classifications"), dict) else {}
    publish_date = _strings(entry.get("publish_date"))[:1]
    year = re.search(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)", publish_date[0]) if publish_date else None

    # Leader: language material, monograph, Unicode; encoding level 3 (abbreviated),
    # descriptive form n (not ISBD, no ISBD punctuation).
    record = Record(leader="     nam a22     3n 4500", force_utf8=True)
    f008 = (
        today.strftime("%y%m%d")
        + ("s" + year.group(1) if year else "nuuuu")
        + "    " + "xx " + "|" * 17 + "|||" + " " + "d"
    )
    record.add_field(Field(tag="008", data=f008))

    fields: list[Field | None] = []
    for lccn in _strings(ids.get("lccn"))[:1]:
        fields.append(_field("010", " ", " ", ("a", lccn)))
    for isbn in _strings(ids.get("isbn_13")) + _strings(ids.get("isbn_10")):
        fields.append(_field("020", " ", " ", ("a", isbn)))
    for oclc in _strings(ids.get("oclc"))[:1]:
        fields.append(_field("035", " ", " ", ("a", f"(OCoLC){oclc}")))
    for lc_class in _strings(classes.get("lc_classifications"))[:1]:
        fields.append(_field("050", " ", "4", ("a", lc_class)))
    for ddc in _strings(classes.get("dewey_decimal_class"))[:1]:
        fields.append(_field("082", "0", "4", ("a", ddc)))
    by_statement = (_strings(entry.get("by_statement")) or [None])[0]
    authors = _strings(entry.get("authors"))
    fields.append(_field(
        "245", "0", "0",
        ("a", (_strings(entry.get("title")) or [None])[0]),
        ("b", (_strings(entry.get("subtitle")) or [None])[0]),
        ("c", by_statement or (", ".join(authors) if authors else None)),
    ))
    imprint = [("a", p) for p in _strings(entry.get("publish_places"))[:3]]
    imprint += [("b", p) for p in _strings(entry.get("publishers"))[:3]]
    imprint += [("c", d) for d in publish_date]
    fields.append(_field("264", " ", "1", *imprint))
    pages = entry.get("number_of_pages")
    extent = f"{pages} pages" if isinstance(pages, int) and pages > 0 else (_strings(entry.get("pagination")) or [None])[0]
    fields.append(_field("300", " ", " ", ("a", extent)))
    for note in _strings(entry.get("notes"))[:3]:
        fields.append(_field("500", " ", " ", ("a", note)))
    key = (_strings(entry.get("key")) or [""])[0].rsplit("/", 1)[-1]
    if key:
        fields.append(_field("588", "0", " ", ("a", f"Description based on Open Library record {key}.")))
    seen: set[str] = set()
    for ind2, values in (("0", entry.get("subjects")), ("1", entry.get("subject_people")),
                         ("5", entry.get("subject_places")), ("4", entry.get("subject_times"))):
        for term in _strings(values):
            if _MACHINE_TAG.search(term) or term.lower() in seen or len(seen) >= 25:
                continue
            seen.add(term.lower())
            fields.append(_field("653", " ", ind2, ("a", term)))
    for name in authors[:20]:
        fields.append(_field("720", " ", " ", ("a", name), ("e", "author")))
    for f in fields:
        if f is not None:
            record.add_field(f)
    return record


def _search_openlibrary(kind: str, value: str) -> list[Record]:
    label = "Open Library"
    key = f"{'ISBN' if kind == 'isbn' else 'LCCN'}:{value}"
    response = _get(
        OPEN_LIBRARY_URL, {"bibkeys": key, "format": "json", "jscmd": "data"},
        accept="application/json", label=label,
    )
    try:
        data = response.json()
    except ValueError:
        raise SourceUnavailable(f"{label} sent an answer that could not be read.") from None
    entry = data.get(key) if isinstance(data, dict) else None
    if not isinstance(entry, dict) or not _strings(entry.get("title")):
        return []
    return [record_from_openlibrary(entry)]


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    search: Callable[[str, str], list[Record]]
    note: str | None = None


SOURCES: dict[str, Source] = {
    "loc": Source("loc", "Library of Congress", _search_loc),
    "openlibrary": Source(
        "openlibrary", "Open Library", _search_openlibrary,
        note=(
            "A short record built from Open Library's data. Its names are not linked to the library's "
            "names; link the record to them after adding it."
        ),
    ),
}


def enabled_sources() -> list[Source]:
    """The sources this server searches, in the order the setting gives them."""
    wanted = [s.strip().lower() for s in (get_settings().library_copy_catalog_sources or "").split(",")]
    sources = []
    for key in wanted:
        if not key:
            continue
        if key not in SOURCES:
            logger.warning("LIBRARY_COPY_CATALOG_SOURCES names an unknown source %r; ignored", key)
            continue
        if SOURCES[key] not in sources:
            sources.append(SOURCES[key])
    return sources


# ============================================================================
# Search and copy
# ============================================================================

# What a source library records about its own copy (source of acquisition,
# provenance, markings, binding, actions) and its local notes (59X). Copied
# into this library's record, they would describe a copy it does not have.
_SOURCE_COPY_TAGS = ("541", "561", "562", "563", "583")


def strip_local(record: Record) -> list[str]:
    """Remove the source library's holdings, items, notes about its own copy
    and local fields; return their tags."""
    removed = []
    for f in list(record.fields):
        if f.tag in _HOLDING_TAGS or f.tag in _SOURCE_COPY_TAGS or f.tag.startswith(("59", "9")):
            record.remove_field(f)
            removed.append(f.tag)
    return sorted(set(removed))


def existing_records(db: Session, org_id: UUID, record: Record, lib: mc.LibraryData) -> list[dict]:
    """Records the library already has with the same ISBN, LCCN or OCLC number."""
    isbns = record_isbns(record)
    lccns = record_lccns(record)
    oclc = lib.columns.get("oclc_number")
    clauses = []
    if isbns:
        clauses.append(BibRecord.isbn.in_(isbns))
    if lccns:
        clauses.append(func.lower(func.replace(BibRecord.lccn, " ", "")).in_(lccns))
    if oclc:
        clauses.append(BibRecord.oclc_number == oclc)
    if not clauses:
        return []
    rows = (
        db.query(BibRecord.bib_record_id, BibRecord.title, BibRecord.isbn, BibRecord.lccn, BibRecord.oclc_number)
        .filter(BibRecord.organization_id == org_id, or_(*clauses))
        .order_by(BibRecord.title)
        .limit(5)
        .all()
    )
    out = []
    for rid, title, isbn, lccn, oclc_number in rows:
        if isbn and isbn in isbns:
            matched = "ISBN"
        elif lccn and _lccn_or_none(lccn) in lccns:
            matched = "LCCN"
        else:
            matched = "OCLC number"
        out.append({"bib_record_id": str(rid), "title": title, "matched_on": matched})
    return out


def _display_fields(record: Record) -> list[dict]:
    out = []
    for f in record.fields:
        if f.is_control_field():
            out.append({"tag": f.tag, "indicators": None, "text": f.data})
        else:
            out.append({
                "tag": f.tag,
                "indicators": f"{f.indicator1}{f.indicator2}".replace(" ", "_"),
                "text": " ".join(f"${s.code} {s.value}" for s in f.subfields),
            })
    return out


def candidate(db: Session, org_id: UUID, source: Source, record: Record) -> dict:
    removed = strip_local(record)
    lib = mc.to_library(record)
    cols = lib.columns
    notes = []
    if source.note:
        notes.append(source.note)
    if removed:
        notes.append(f"Left out {source.label}'s own fields: {', '.join(removed)}.")
    return {
        "source": source.key,
        "source_label": source.label,
        "title": cols["title"],
        "subtitle": cols["subtitle"],
        "statement_of_responsibility": cols["statement_of_responsibility"],
        "edition": cols["edition"],
        "place": cols["place"],
        "publisher": cols["publisher"],
        "date_display": cols["date_display"],
        "extent": cols["extent"],
        "record_type": cols["record_type"],
        "language": cols["language"],
        "isbn": cols["isbn"],
        "lccn": cols["lccn"],
        "oclc_number": cols["oclc_number"],
        "call_number": cols["call_number"],
        "names": [{"heading": n.heading, "role": n.role} for n in lib.names],
        "subjects": [s.heading for s in lib.subjects],
        "notes": notes,
        "existing": existing_records(db, org_id, record, lib),
        "fields": _display_fields(record),
        "marc": record.as_dict(),
    }


def search(db: Session, org_id: UUID, source_key: str, *, isbn: str | None, lccn: str | None) -> dict:
    """Search one source for one ISBN or LCCN; raise SourceUnavailable if it fails."""
    source = next((s for s in enabled_sources() if s.key == source_key), None)
    if source is None:
        raise CopyCatalogError("That catalog is not one this server searches.")
    if bool(isbn) == bool(lccn):
        raise CopyCatalogError("Search by an ISBN or an LCCN.")
    kind, value = ("isbn", normalize_isbn(isbn)) if isbn else ("lccn", normalize_lccn(lccn))
    records = [r for r in source.search(kind, value) if _carries(r, kind, value)][:MAX_CANDIDATES]
    return {
        "source": source.key,
        "source_label": source.label,
        "query": {kind: value},
        "candidates": [candidate(db, org_id, source, r) for r in records],
    }


def record_from_json(marc: dict) -> Record:
    """The MARC-in-JSON record a search returned, checked and stripped again."""
    from pymarc.marcjson import JSONReader

    text = json.dumps(marc)
    if len(text) > MAX_RECORD_JSON_BYTES:
        raise CopyCatalogError("That record is too large to be a MARC record.")
    try:
        record = next(iter(JSONReader(text)))
    except Exception:  # noqa: BLE001 - anything that does not parse is not a record
        raise CopyCatalogError("That is not a MARC record.") from None
    if not isinstance(record, Record):
        raise CopyCatalogError("That is not a MARC record.")
    mc._normalized(record)
    strip_local(record)
    f245 = record.get_fields("245")
    if not f245 or not any(v.strip() for v in f245[0].get_subfields("a")):
        raise CopyCatalogError("The record has no title (245 $a).")
    return record
