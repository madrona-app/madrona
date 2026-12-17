"""The Library system type of connection: a connection to another library's catalog.

Interlibrary loan (services/ill_search.py) asks these connections what each
library has and whether it is in. A connection is the library system's
Z39.50 address (every system in common use has one), how it likes to be
asked, and where in its records it says who has which copy. Several
libraries may share one system, and so one connection: the directory
(models/ill.py IllLibrary) says which are whose, by the codes the system
marks their copies with.

Where a system says what copies there are (``copies``):

  koha    Koha's 952 fields: branch, call number, due date, and whether the
          copy is lost, withdrawn, damaged, restricted or not for loan
  alma    Alma's AVA fields: how many at each library, and how many are in
  marc    MARC 21 holdings (852, with 876): who has it and where, not
          whether it is in
  opac    the holdings of an OPAC record (``record_syntax`` opac): who has
          it, where, and whether it is in
  custom  one field, its subfields named in ``copy_fields``
  none    nowhere: the library has what is in its catalog

A copy that isn't known to be in or out is ``unknown``: it can be asked for,
and the library looks.

A system with a SIP2 server (``sip_host`` and the rest) can also be asked
whether a reader's card and PIN are good (sip2/client.py).

Its catalog may also be copied into the shared catalog every night, so that
searching needn't wait for it (``harvest``; services/ill_harvest.py):

  none    it isn't: it is searched where it is
  oai     over OAI-PMH, at ``harvest_url``: what has changed since last time
  url     from a file of MARC records at ``harvest_url``
  upload  from files of MARC records that staff upload

A system that can't be searched from outside isn't asked (``asked`` is false):
it needs no address, and what was copied is what is searched. Its copies are
in or out as they were then.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Iterable
from urllib.parse import urlsplit

import jsonschema
from pymarc import Record

from app.connectors.base import BaseSourceConnector
from app.services import marc_crosswalk
from app.sip2 import client as sip2
from app.z3950 import client

LIBRARY_SYSTEM_KEY = "library-system"
CATEGORY = "library"

# The library systems named in the form, which fills in what is known of each.
SYSTEMS = {
    "koha": "Koha",
    "alma": "Ex Libris Alma",
    "apollo": "Biblionix Apollo",
    "destiny": "Follett Destiny",
    "evergreen": "Evergreen",
    "libraryworld": "LibraryWorld",
    "madrona": "Madrona Library",
    "opals": "OPALS",
    "polaris": "Polaris",
    "sierra": "Sierra",
    "symphony": "SirsiDynix Symphony",
    "verso": "Auto-Graphics VERSO",
    "other": "Another system",
}
COPIES = ("koha", "alma", "marc", "opac", "custom", "none")
SEARCH_STYLES = ("each_word", "word_list", "phrase")
HARVESTS = ("none", "oai", "url", "upload")
COPY_FIELDS = ("library", "location", "call_number", "barcode", "type", "due", "status", "note")

# What says where the system is searched.
ADDRESS = ("host", "port", "database")

DEFAULT_SECONDS = 10
DEFAULT_AT_ONCE = 4

_TEXT = {"type": ["string", "null"], "maxLength": 255}

# The connector definition. The data migration that registers it carries a
# frozen copy; tests/test_library_system.py checks the two agree.
CONFIG_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "system": {"type": "string", "enum": list(SYSTEMS)},
        "asked": {"type": "boolean"},
        "host": {"type": "string", "minLength": 1, "maxLength": 255},
        "port": {"type": "integer", "minimum": 1, "maximum": 65535},
        "database": {"type": "string", "minLength": 1, "maxLength": 255},
        "tls": {"type": "boolean"},
        "user": _TEXT,
        "password": _TEXT,
        "group": _TEXT,
        "record_syntax": {"type": "string", "enum": list(client.SYNTAX_OIDS)},
        "search_style": {"type": "string", "enum": list(SEARCH_STYLES)},
        "copies": {"type": "string", "enum": list(COPIES)},
        "copy_fields": {
            "type": ["object", "null"],
            "properties": {
                "tag": {"type": "string", "pattern": "^[0-9A-Za-z]{3}$"},
                **{name: {"type": ["string", "null"], "pattern": "^[0-9a-z]?$"} for name in COPY_FIELDS},
                "available_when": {"type": "array", "items": {"type": "string", "maxLength": 100}, "maxItems": 20},
            },
            "required": ["tag"],
            "additionalProperties": False,
        },
        "seconds": {"type": "integer", "minimum": 2, "maximum": 60},
        "at_once": {"type": "integer", "minimum": 1, "maximum": 20},
        "sip_host": _TEXT,
        "sip_port": {"type": ["integer", "null"], "minimum": 1, "maximum": 65535},
        "sip_tls": {"type": "boolean"},
        "sip_user": _TEXT,
        "sip_password": _TEXT,
        "sip_location": _TEXT,
        "sip_institution": _TEXT,
        "harvest": {"type": "string", "enum": list(HARVESTS)},
        "harvest_url": {"type": ["string", "null"], "maxLength": 1000},
        "harvest_set": _TEXT,
        "harvest_user": _TEXT,
        "harvest_password": _TEXT,
    },
    # ADDRESS is, of a system that is asked (check_config).
    "required": [],
    "additionalProperties": False,
}

DEFINITION: dict[str, Any] = {
    "key": LIBRARY_SYSTEM_KEY,
    "display_name": "Library system",
    "direction": "source",
    "implementation_key": "app.connectors.core.library_system:LibrarySystemConnector",
    "source_type": "library_system",
    "version": "1.3.0",
    "category": CATEGORY,
    "capabilities": {"search": True, "availability": True, "cards": True, "shared_catalog": True, "incremental": False,
                     "full_refresh": False},
    "config_schema": CONFIG_SCHEMA,
    "default_config": {"system": "other", "port": 210, "database": "Default", "record_syntax": "usmarc",
                       "copies": "marc", "search_style": "each_word"},
}


# A saved password is for the server it was given for: what each is kept in,
# and what says which server that is.
PASSWORDS = {"password": ("host", "port"), "sip_password": ("sip_host", "sip_port"),
             "harvest_password": ("harvest_url",)}


class LibrarySystemError(ValueError):
    """A connection's settings aren't right; the message is for staff."""


_FIELD_PROBLEMS = {
    "host": "Give the address of the library's catalog server",
    "port": "Give the port, a number from 1 to 65535",
    "database": "Give the name of the catalog on the server (its database name)",
    "seconds": "Give a time limit from 2 to 60 seconds",
    "at_once": "Give how many searches at once, from 1 to 20",
    "sip_port": "Give the port of its SIP2 server, a number from 1 to 65535",
    "copy_fields": "Give the three-character field, and single-character subfields, its copies are in",
}


def is_asked(config: dict[str, Any] | None) -> bool:
    """Whether a system is searched where it is, or only as it was copied."""
    return (config or {}).get("asked") is not False


def check_config(config: dict[str, Any]) -> None:
    """LibrarySystemError if a connection can't be made from ``config``."""
    missing = next((f for f in ADDRESS if f not in config), None) if is_asked(config) else None
    if missing is not None:
        raise LibrarySystemError(_FIELD_PROBLEMS[missing])
    for error in jsonschema.Draft7Validator(CONFIG_SCHEMA).iter_errors(config):
        if error.validator == "required":
            raise LibrarySystemError(_FIELD_PROBLEMS["copy_fields"])
        where = str(error.path[0]) if error.path else ""
        raise LibrarySystemError(_FIELD_PROBLEMS.get(where, f"The connection's settings aren't right: {error.message}"))
    host, sip_host = config.get("host"), (config.get("sip_host") or "").strip()
    if (host is not None and not host.strip()) or any(
            re.search(r"[\s/@]|://", h) for h in ((host or "").strip(), sip_host)):
        raise LibrarySystemError("Give the server's address alone, such as catalog.example.org, without http:// or a path")
    for key in ("sip_user", "sip_password", "sip_location", "sip_institution"):
        if config.get(key) and not sip2.sendable(config[key]):
            raise LibrarySystemError("What its SIP2 server is told can't have a | in it")
    if not str(config.get("database", "-")).strip():
        raise LibrarySystemError(_FIELD_PROBLEMS["database"])
    if not is_asked(config) and config.get("harvest", "none") == "none":
        raise LibrarySystemError("A system that isn't asked has to be copied. Choose how its catalog is copied")
    if config.get("harvest") in ("oai", "url"):
        try:
            address = urlsplit((config.get("harvest_url") or "").strip())
            ok = address.scheme in ("http", "https") and address.hostname and address.username is None
        except ValueError:
            ok = False
        if not ok:
            raise LibrarySystemError("Give the whole address its catalog is copied from, starting https://")
    if config.get("copies") == "opac" and config.get("record_syntax") != "opac":
        raise LibrarySystemError("To read copies from OPAC records, ask for records in the OPAC format")
    if config.get("copies") == "custom" and not (config.get("copy_fields") or {}).get("tag"):
        raise LibrarySystemError(_FIELD_PROBLEMS["copy_fields"])


def target_of(config: dict[str, Any]) -> client.Target:
    return client.Target(
        host=config["host"].strip(), port=config["port"], database=config["database"].strip(),
        syntax=config.get("record_syntax") or "usmarc", user=config.get("user") or None,
        password=config.get("password") or None, group=config.get("group") or None, tls=bool(config.get("tls")),
    )


def card_target_of(config: dict[str, Any] | None) -> sip2.Target | None:
    """Where a library's cards are checked; None if they can't be."""
    config = config or {}
    host = (config.get("sip_host") or "").strip()
    if not host:
        return None
    return sip2.Target(
        host=host, port=config.get("sip_port") or sip2.DEFAULT_PORT, tls=bool(config.get("sip_tls")),
        user=config.get("sip_user") or None, password=config.get("sip_password") or None,
        location=config.get("sip_location") or None, institution=config.get("sip_institution") or None,
    )


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CatalogSearch:
    """What to look for: everything given must be found."""
    anywhere: str = ""
    title: str = ""
    author: str = ""
    subject: str = ""
    isbn: str = ""

    def __bool__(self) -> bool:
        return any(v.strip() for v in (self.anywhere, self.title, self.author, self.subject, self.isbn))


def isbn_forms(value: str) -> list[str]:
    """An ISBN as it may be in a record: as given, and in its other form (10
    digits or 13)."""
    isbn = re.sub(r"[^0-9Xx]", "", value).upper()
    if len(isbn) == 13 and isbn.startswith("978"):
        core = isbn[3:12]
        check = (11 - sum((10 - i) * int(d) for i, d in enumerate(core)) % 11) % 11
        return [isbn, core + ("X" if check == 10 else str(check))]
    if len(isbn) == 10 and isbn[:9].isdigit():
        core = "978" + isbn[:9]
        check = (10 - sum((3 if i % 2 else 1) * int(d) for i, d in enumerate(core)) % 10) % 10
        return [isbn, core + str(check)]
    return [isbn] if isbn else []


def query_of(search: CatalogSearch, style: str = "each_word", *, anywhere_in: Iterable[int] = (client.ANY,)):
    """The Z39.50 query for ``search``. A system that can't search anywhere
    is asked in each of ``anywhere_in`` instead."""
    parts = []
    if search.anywhere.strip():
        # Punctuation isn't indexed as words: "Frankenstein;" finds nothing.
        text = _searchable(search.anywhere)
        asked = [q for q in (client.words(use, text, style) for use in anywhere_in) if q is not None]
        if asked:
            parts.append(asked[0] if len(asked) == 1 else client.Or(tuple(asked)))
    for value, use in ((search.title, client.TITLE), (search.author, client.AUTHOR), (search.subject, client.SUBJECT)):
        asked = client.words(use, _searchable(value), style)
        if asked is not None:
            parts.append(asked)
    forms = isbn_forms(search.isbn) if search.isbn.strip() else []
    if forms:
        terms = tuple(client.Term(client.ISBN, f) for f in forms)
        parts.append(terms[0] if len(terms) == 1 else client.Or(terms))
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else client.And(tuple(parts))


def _searchable(text: str) -> str:
    """Words as a catalog indexes them: no punctuation but what is inside one."""
    return " ".join(w for w in (re.sub(r"^\W+|\W+$", "", w) for w in text.split()) if w)


@dataclass
class CatalogRecord:
    """A record a library system found, and its copies."""
    record: Record
    copies: list["Copy"]


@dataclass
class CatalogFound:
    count: int
    records: list[CatalogRecord]


async def search_catalog(config: dict[str, Any], search: CatalogSearch, *, start: int = 1, count: int = 25,
                         seconds: float | None = None) -> CatalogFound:
    """Search a library's catalog. client.Z3950Error if it can't be."""
    target = target_of(config)
    style = config.get("search_style") or "each_word"
    limit = seconds or config.get("seconds") or DEFAULT_SECONDS
    query = query_of(search, style)
    if query is None:
        return CatalogFound(0, [])
    try:
        found = await client.find(target, query, start=start, count=count, seconds=limit)
    except client.Z3950Error as error:
        # A system that can't search anywhere, asked in what it can.
        if error.condition != client.UNSUPPORTED_USE or not search.anywhere.strip():
            raise
        query = query_of(search, style, anywhere_in=(client.TITLE, client.AUTHOR, client.SUBJECT))
        found = await client.find(target, query, start=start, count=count, seconds=limit)
    return await _read_all(found, config)


async def find_in_catalog(config: dict[str, Any], query, *, count: int = 25, seconds: float | None = None) -> CatalogFound:
    """The records a Z39.50 query finds. client.Z3950Error if it can't be asked."""
    return await _read_all(
        await client.find(target_of(config), query, count=count, seconds=seconds or config.get("seconds") or DEFAULT_SECONDS),
        config)


async def _read_all(found: client.Found, config: dict[str, Any]) -> CatalogFound:
    # Reading MARC takes the processor, which would hold up the other libraries.
    records = await asyncio.to_thread(lambda: [r for r in (read(raw, config) for raw in found.records) if r])
    return CatalogFound(found.count, records)


def read(raw: client.RawRecord, config: dict[str, Any]) -> CatalogRecord | None:
    """A record as sent; None if it can't be read."""
    try:
        records, _errors = marc_crosswalk.read_records(raw.data)
    except marc_crosswalk.MARCError:
        return None
    if not records:
        return None
    record = records[0][1]
    return CatalogRecord(record, copies_of(record, raw, config))


# ---------------------------------------------------------------------------
# Copies
# ---------------------------------------------------------------------------

AVAILABLE, OUT, NOT_LENT, UNKNOWN = "available", "out", "not_lent", "unknown"


@dataclass(frozen=True)
class Copy:
    """One copy (or ``count`` alike) as its library's system says it is."""
    library: str | None = None
    location: str | None = None
    call_number: str | None = None
    barcode: str | None = None
    type: str | None = None
    status: str = UNKNOWN
    due: str | None = None
    note: str | None = None
    count: int = 1


def copies_of(record: Record, raw: client.RawRecord | None, config: dict[str, Any]) -> list[Copy]:
    """The copies a record says there are. Without it ``raw`` as Z39.50 sent it,
    what OPAC records say isn't to be had, and MARC's holdings do instead."""
    kind = config.get("copies") or "marc"
    if kind == "opac" and raw is None:
        kind = "marc"
    if kind == "koha":
        return _koha(record)
    if kind == "alma":
        return _alma(record)
    if kind == "marc":
        return _marc(record)
    if kind == "opac":
        return _opac(raw.holdings)
    if kind == "custom":
        return _custom(record, config.get("copy_fields") or {})
    return []


def _get(field, code: str | None) -> str | None:
    if not code:
        return None
    return next((s.value.strip() for s in field.subfields if s.code == code and s.value.strip()), None)


def _due(value: str | None) -> str | None:
    """A date as a library system writes it, as YYYY-MM-DD; None if it isn't one."""
    if not value:
        return None
    text = value.strip()
    for form, size in (("%Y-%m-%d", 10), ("%Y%m%d", 8), ("%m/%d/%Y", 10), ("%d-%m-%Y", 10)):
        try:
            return datetime.strptime(text[:size], form).date().isoformat()
        except ValueError:
            continue
    return None


# Koha's marks that keep a copy from being lent, by 952 subfield: "0" (or
# nothing) is none.
_KOHA_MARKS = (("0", "Withdrawn"), ("1", "Lost"), ("4", "Damaged"), ("5", "Restricted"), ("7", "Not for loan"))


def _koha(record: Record) -> list[Copy]:
    out = []
    for f in record.get_fields("952"):
        # The library that owns it, which is the one to ask, wherever it is now.
        copy = Copy(library=_get(f, "a") or _get(f, "b"), location=_get(f, "c"), call_number=_get(f, "o"),
                    barcode=_get(f, "p"), type=_get(f, "y"), status=AVAILABLE, note=_get(f, "z"))
        mark = next((label for code, label in _KOHA_MARKS if (_get(f, code) or "0") not in ("0", "")), None)
        if mark is not None:
            # "Not for loan" with a minus is on its way (on order), not kept back.
            on_order = mark == "Not for loan" and (_get(f, "7") or "").startswith("-")
            copy = replace(copy, status=OUT if on_order else NOT_LENT, note="On order" if on_order else mark)
        elif _get(f, "q"):
            copy = replace(copy, status=OUT, due=_due(_get(f, "q")))
        out.append(copy)
    return out


def _alma(record: Record) -> list[Copy]:
    out = []
    for f in record.get_fields("AVA"):
        total = _number(_get(f, "f"), 1)
        away = min(_number(_get(f, "g"), 0), total)
        said = (_get(f, "e") or "").lower()
        base = Copy(library=_get(f, "b"), location=_get(f, "c"), call_number=_get(f, "d"), note=_get(f, "t"))
        if said == "available":
            out.append(replace(base, status=AVAILABLE, count=max(total - away, 1)))
            if away:
                out.append(replace(base, status=OUT, count=away))
        elif said == "unavailable":
            out.append(replace(base, status=OUT, count=max(total, 1)))
        else:
            out.append(replace(base, status=UNKNOWN, count=max(total, 1)))
    return out


def _number(value: str | None, default: int) -> int:
    return int(value) if value and value.isdigit() else default


def _marc(record: Record) -> list[Copy]:
    """Each 852 is at least one copy; more with several barcodes ($p), or an
    876 each."""
    out: list[Copy] = []
    for f in record.get_fields("852"):
        call = " ".join(filter(None, (_get(f, c) for c in "khijlm"))) or None
        base = Copy(library=_get(f, "b") or _get(f, "a"), location=_get(f, "c"), call_number=call, note=_get(f, "z"))
        barcodes = [s.value.strip() for s in f.subfields if s.code == "p" and s.value.strip()]
        out.extend([replace(base, barcode=b) for b in barcodes] or [base])
    items = record.get_fields("876")
    # 876s beside one 852 without barcodes are its copies. With several, MARC
    # doesn't say which are whose.
    if items and len(out) == 1 and out[0].barcode is None:
        base = out[0]
        out = [replace(base, barcode=_get(f, "p")) for f in items]
    return out


# What a system says of a copy it doesn't lend, among an OPAC record's "restrictions".
_STAYS_IN = re.compile(r"library use|use only|not for loan|non.?circulat|does not circulate|reference|restricted",
                       re.IGNORECASE)


def _opac(holdings: list[dict]) -> list[Copy]:
    out = []
    for h in holdings:
        base = Copy(library=h.get("location") or h.get("library"), location=h.get("shelving_location"),
                    call_number=h.get("call_number"), note=h.get("note"))
        for c in h.get("circulation") or []:
            status = UNKNOWN
            if c.get("available") is not None:
                status = AVAILABLE if c["available"] and not c.get("on_hold") else OUT
            # In, perhaps, but only to be used there.
            if status == AVAILABLE and _STAYS_IN.search(c.get("note") or ""):
                status = NOT_LENT
            out.append(replace(base, barcode=c.get("barcode"), status=status, note=c.get("note") or base.note,
                               due=_due(c.get("due")) if status == OUT else None))
        if not h.get("circulation"):
            out.append(base)
    return out


def _custom(record: Record, fields: dict[str, Any]) -> list[Copy]:
    out = []
    in_words = {w.strip().lower() for w in fields.get("available_when") or []}
    for f in record.get_fields(fields.get("tag") or ""):
        due, said = _get(f, fields.get("due")), _get(f, fields.get("status"))
        status = UNKNOWN
        if due:
            status = OUT
        elif said is not None and in_words:
            status = AVAILABLE if said.lower() in in_words else OUT
        elif fields.get("due") and not fields.get("status"):
            status = AVAILABLE  # It says when copies are due, and this one isn't.
        out.append(Copy(library=_get(f, fields.get("library")), location=_get(f, fields.get("location")),
                        call_number=_get(f, fields.get("call_number")), barcode=_get(f, fields.get("barcode")),
                        type=_get(f, fields.get("type")), status=status, due=_due(due), note=_get(f, fields.get("note"))))
    return out


# ---------------------------------------------------------------------------
# Trying it
# ---------------------------------------------------------------------------

# Words every library has something about.
TRIAL_WORDS = "history"


async def try_connection(config: dict[str, Any], *, harvest: bool = True) -> dict[str, Any]:
    """Connect, search and read a few records: whether it worked and, in words
    for staff, what was found or what went wrong. With ``cards``, the same of
    the server its cards are checked with, if it has one; and with ``harvest``
    of where its catalog is copied from."""
    try:
        check_config(config)
    except LibrarySystemError as error:
        return {"ok": False, "message": str(error)}
    tried = [_try_catalog(config), _try_cards(config)]
    if harvest:
        from app.services.ill_harvest import try_source

        tried.append(asyncio.to_thread(try_source, config))
    catalog, *others = await asyncio.gather(*tried)
    return {**catalog, **{k: v for k, v in zip(("cards", "harvest"), others) if v is not None}}


async def _try_cards(config: dict[str, Any]) -> dict[str, Any] | None:
    target = card_target_of(config)
    if target is None:
        return None
    try:
        await sip2.try_out(target)
    except sip2.SipClientError as error:
        return {"ok": False, "message": error.message}
    return {"ok": True, "message": "Readers' cards can be checked with it."}


async def _try_catalog(config: dict[str, Any]) -> dict[str, Any]:
    if not is_asked(config):
        return {"ok": True, "message": "Its system isn't asked. What was last copied is searched."}
    try:
        found = await search_catalog(config, CatalogSearch(anywhere=TRIAL_WORDS), count=5)
    except client.Z3950Error as error:
        return {"ok": False, "message": error.message}
    copies = [c for r in found.records for c in r.copies]
    out = {
        "ok": True, "found": found.count, "read": len(found.records), "copies": len(copies),
        "knows_availability": any(c.status != UNKNOWN for c in copies),
        "library_codes": sorted({c.library for c in copies if c.library}),
        "sample": [title for title in (marc_crosswalk.mapped_columns(r.record)["title"] for r in found.records) if title],
    }
    if not found.count:
        out["message"] = f"It connected, but a search for “{TRIAL_WORDS}” found nothing. Check the database name."
    elif not found.records:
        out["ok"] = False
        out["message"] = "It connected and found titles, but its records couldn't be read. Try another record format."
    elif not copies and config.get("copies") != "none":
        out["message"] = "It works, but no copies were found in its records. Check where the system keeps them."
    elif not out["knows_availability"]:
        out["message"] = "It works. Its records don't say which copies are in, so libraries will check the shelf."
    else:
        out["message"] = "It works, and says which copies are in."
    return out


class LibrarySystemConnector(BaseSourceConnector):
    """The type. Its catalog is searched where it is; pipelines
    don't copy it."""

    direction = "source"

    def validate_config(self) -> None:
        check_config(self.config)

    def extract(self, cursor: dict[str, Any] | None = None, limit: int | None = None) -> Iterable[dict[str, Any]]:
        raise NotImplementedError("A library system is searched for interlibrary loan, not run in a pipeline")

    def normalize(self, record: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError("A library system is searched for interlibrary loan, not run in a pipeline")
