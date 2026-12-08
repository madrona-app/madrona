"""Interlibrary loan: search every library's catalog at once.

Each Bridge connection to a library system (connectors/core/library_system.py)
that a library in the directory uses is asked the same thing at the same
time. Answers are merged as they come (``run``): titles the libraries agree
on are one title, with who holds it, and whether it is in.

  * The same title, author and format is the same title, whatever the
    edition: a reader asking for a book wants the book. Large print, DVD,
    audiobook and the rest are formats of their own.
  * A library that doesn't answer in time, or answers with an error, is named
    with why; the others' answers stand.
  * A system is asked only so many things at once (its connection's
    ``at_once``), so that one everyone searches isn't overrun; what it
    answered is kept for two minutes, for the next person to search the same.

Whose a copy is comes from the directory: a connection's copies are its one
library's, or, where libraries share a system, the one the copy's code says.
A copy no library in the directory owns is left out.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import unicodedata
import uuid
import weakref
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import AsyncIterator

from pymarc import Record
from sqlalchemy.orm import Session

from app.connectors.core import library_system
from app.connectors.core.library_system import AVAILABLE, NOT_LENT, OUT, UNKNOWN, CatalogSearch, Copy
from app.models import ConnectorDefinition, ConnectorInstance, IllLibrary
from app.services import marc_crosswalk
from app.z3950.client import Z3950Error

logger = logging.getLogger(__name__)

# How many records each catalog is asked for, and titles shown of them all.
PER_CATALOG = 25
MAX_PER_CATALOG = 100
MAX_TITLES = 300
# Connections open at once, whoever is searching (per server process).
MAX_CONNECTIONS = 200
CACHE_SECONDS = 120
# The least time between telling whoever is searching what has been found and
# telling them again, which is all of it again: short at first, then longer.
FIRST_WAIT, MOST_WAIT = 0.3, 2.0
CACHE_ENTRIES = 500

# What a title is. Those that are read on a screen can't be lent.
FORMATS = {
    "book": "Book",
    "large_print": "Large print",
    "braille": "Braille",
    "audiobook": "Audiobook",
    "music": "Music recording",
    "dvd": "DVD",
    "bluray": "Blu-ray",
    "video": "Video",
    "periodical": "Magazine or journal",
    "score": "Music score",
    "map": "Map",
    "software": "Software or game",
    "kit": "Kit",
    "object": "Object or equipment",
    "manuscript": "Manuscript",
    "ebook": "E-book",
    "eaudio": "Online audio",
    "evideo": "Online video",
    "online": "Online resource",
    "other": "Other",
}
ONLINE_FORMATS = frozenset({"ebook", "eaudio", "evideo", "online"})


# ---------------------------------------------------------------------------
# Who is asked
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Lender:
    """A library, as searching needs to know it."""
    library_id: str
    name: str
    code: str
    branch_codes: tuple[str, ...]


@dataclass(frozen=True)
class Catalog:
    """A connection, and the libraries whose catalog it is."""
    connection_id: str
    name: str
    config: dict = field(hash=False, compare=False)
    libraries: tuple[Lender, ...] = ()

    def library_of(self, copy: Copy) -> Lender | None:
        """Whose ``copy`` is: the library its code names; or, if it has the
        catalog to itself, the only one."""
        if copy.library:
            code = copy.library.strip().lower()
            for library in self.libraries:
                if code in library.branch_codes:
                    return library
        return self.only

    @property
    def only(self) -> Lender | None:
        if len(self.libraries) == 1 and not self.libraries[0].branch_codes:
            return self.libraries[0]
        return None


def catalogs(db: Session, org_id: uuid.UUID, library_ids: set[uuid.UUID] | None = None) -> list[Catalog]:
    """The catalogs to search: every one a lending library in the directory
    uses, or only those of ``library_ids``. Copies in them are still told
    apart by every library that shares them."""
    rows = (
        db.query(ConnectorInstance, IllLibrary)
        .join(ConnectorDefinition,
              ConnectorDefinition.connector_definition_id == ConnectorInstance.connector_definition_id)
        .join(IllLibrary, IllLibrary.connector_instance_id == ConnectorInstance.connector_instance_id)
        .filter(
            ConnectorInstance.organization_id == org_id, ConnectorInstance.status == "active",
            ConnectorDefinition.key == library_system.LIBRARY_SYSTEM_KEY,
            IllLibrary.organization_id == org_id, IllLibrary.is_active, IllLibrary.lends, ~IllLibrary.outside,
        )
        .order_by(ConnectorInstance.name, IllLibrary.name)
    )
    found: "OrderedDict[uuid.UUID, tuple[ConnectorInstance, list[IllLibrary]]]" = OrderedDict()
    for instance, library in rows:
        found.setdefault(instance.connector_instance_id, (instance, []))[1].append(library)
    out = []
    for instance, libraries in found.values():
        if library_ids is not None and not any(lib.library_id in library_ids for lib in libraries):
            continue
        out.append(Catalog(
            connection_id=str(instance.connector_instance_id), name=instance.name, config=dict(instance.config or {}),
            libraries=tuple(
                Lender(str(lib.library_id), lib.name, lib.code,
                       tuple(str(c).strip().lower() for c in lib.branch_codes or [] if str(c).strip()))
                for lib in libraries
            ),
        ))
    return out


# ---------------------------------------------------------------------------
# What they have
# ---------------------------------------------------------------------------

@dataclass
class Holding:
    """What one library has of a title, in one of its records."""
    library: Lender
    connection_id: str
    record_id: str | None
    call_number: str | None
    location: str | None
    copies: int
    available: int
    status: str
    due: str | None

    def as_dict(self) -> dict:
        return {
            "library_id": self.library.library_id, "library": self.library.name, "code": self.library.code,
            "connection_id": self.connection_id, "record_id": self.record_id, "call_number": self.call_number,
            "location": self.location, "copies": self.copies, "available": self.available, "status": self.status,
            "due": self.due,
        }


@dataclass
class Hit:
    """A record one catalog found, with the libraries in the directory that
    hold it."""
    key: str
    title: str
    subtitle: str | None
    author: str | None
    format: str
    year: int | None
    edition: str | None
    publisher: str | None
    language: str | None
    isbns: list[str]
    lccn: str | None
    oclc: str | None
    summary: str | None
    subjects: list[str]
    holdings: list[Holding]
    position: int


def format_of(record: Record) -> str:
    """What a record describes: a key of FORMATS."""
    leader = str(record.leader)
    kind = leader[6] if len(leader) > 6 else "a"
    level = leader[7] if len(leader) > 7 else "m"
    f008 = next((f.data for f in record.get_fields("008")), "")
    f007s = [f.data or "" for f in record.get_fields("007")]
    form = f008[29:30] if kind in "efgkor" else f008[23:24]
    online = (
        form in ("o", "s")
        or any(f.get_subfields("b")[:1] == ["cr"] or f.get_subfields("a")[:1] == ["online resource"]
               for f in record.get_fields("338"))
        or any("electronic resource" in (v or "").lower() for f in record.get_fields("245") for v in f.get_subfields("h"))
        or any(d[:2] == "cr" for d in f007s)
    )
    if level in "sb":
        return "online" if online else "periodical"
    if kind == "i":
        return "eaudio" if online else "audiobook"
    if kind == "j":
        return "eaudio" if online else "music"
    if kind == "g":
        if online:
            return "evideo"
        carriers = {d[4:5] for d in f007s if d[:1] == "v"}
        if "s" in carriers:
            return "bluray"
        return "dvd" if "v" in carriers else "video"
    if kind in "cd":
        return "online" if online else "score"
    if kind in "ef":
        return "online" if online else "map"
    if kind == "m":
        return "online" if online else "software"
    if kind == "o":
        return "kit"
    if kind in "rk":
        return "object"
    if kind in "tp":
        return "manuscript"
    if kind == "a":
        if online:
            return "ebook"
        if form == "f" or any(d[:1] == "f" for d in f007s):
            return "braille"
        if form == "d" or any(d[:2] == "tb" for d in f007s):
            return "large_print"
        return "book"
    return "other"


_ARTICLES = re.compile(r"^(the|a|an) (?=\w)")


def normal(text: str | None) -> str:
    """Text without what catalogers differ on: case, accents, punctuation."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text.lower().replace("&", " and "))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", text.replace("'", "").replace("’", "")).strip()


def normal_title(text: str | None) -> str:
    return _ARTICLES.sub("", normal(text))


def normal_author(heading: str | None) -> str:
    """The family name and first initial: "Tolkien, J. R. R. (John...), 1892-"
    and "Tolkien, John" are the same person."""
    if not heading:
        return ""
    if "," not in heading:
        return normal(heading)
    family, rest = heading.split(",", 1)
    given = normal(rest)
    return f"{normal(family)} {given[:1]}".strip()


def title_key(title: str | None, author: str | None, format_: str) -> str:
    said = "|".join((normal_title(title), normal_author(author), format_))
    return hashlib.sha256(said.encode()).hexdigest()[:24]


def _heading(record: Record) -> str | None:
    """Who a title is by: the main entry, or the first person named."""
    for tag in ("100", "110", "111", "700", "710"):
        for f in record.get_fields(tag):
            name = marc_crosswalk._sub(f, "aq" if tag in ("100", "700") else "ab")
            if name:
                return name
    return None


def _summary(record: Record) -> str | None:
    for f in record.get_fields("520"):
        text = marc_crosswalk._sub(f, "ab")
        if text:
            return text[:1200]
    return None


def hit_of(catalog: Catalog, found: library_system.CatalogRecord, position: int) -> Hit | None:
    """A catalog's record, as a title some of the libraries hold; None if none
    of them does, or it can't be lent."""
    record = found.record
    columns = marc_crosswalk.mapped_columns(record)
    if not columns["title"]:
        return None
    format_ = format_of(record)
    if format_ in ONLINE_FORMATS:
        return None
    holdings = _holdings(catalog, found)
    if not holdings:
        return None
    author = _heading(record)
    isbns: list[str] = []
    for f in record.get_fields("020"):
        for value in f.get_subfields("a"):
            for form in library_system.isbn_forms(value.split()[0] if value.split() else "")[:1]:
                if len(form) in (10, 13) and form not in isbns:
                    isbns.append(form)
    subjects: list[str] = []
    for subject in marc_crosswalk.mapped_subjects(record):
        if subject.heading and subject.heading not in subjects:
            subjects.append(subject.heading)
    return Hit(
        key=title_key(columns["title"], author, format_), title=columns["title"], subtitle=columns["subtitle"],
        author=author, format=format_, year=columns["date_latest"] or columns["date_earliest"],
        edition=columns["edition"], publisher=columns["publisher"], language=columns["language"], isbns=isbns[:10],
        lccn=columns["lccn"], oclc=columns["oclc_number"], summary=_summary(record), subjects=subjects[:12],
        holdings=holdings, position=position,
    )


def _holdings(catalog: Catalog, found: library_system.CatalogRecord) -> list[Holding]:
    record_id, _ = marc_crosswalk.control_number(found.record)
    if not found.copies:
        # The catalog doesn't say what copies there are: it has the title.
        only = catalog.only
        return [Holding(only, catalog.connection_id, record_id, None, None, 1, 0, UNKNOWN, None)] if only else []
    by_library: "OrderedDict[str, tuple[Lender, list[Copy]]]" = OrderedDict()
    for copy in found.copies:
        library = catalog.library_of(copy)
        if library is not None:
            by_library.setdefault(library.library_id, (library, []))[1].append(copy)
    out = []
    for library, copies in by_library.values():
        lendable = [c for c in copies if c.status != NOT_LENT]
        available = sum(c.count for c in lendable if c.status == AVAILABLE)
        if available:
            status = AVAILABLE
        elif any(c.status == UNKNOWN for c in lendable):
            status = UNKNOWN
        else:
            status = OUT if lendable else NOT_LENT
        shown = next((c for c in copies if c.status == status), copies[0])
        dues = sorted(c.due for c in lendable if c.status == OUT and c.due)
        out.append(Holding(
            library, catalog.connection_id, record_id, shown.call_number, shown.location,
            sum(c.count for c in copies), available, status, dues[0] if status == OUT and dues else None,
        ))
    return out


# ---------------------------------------------------------------------------
# Together
# ---------------------------------------------------------------------------

# Best first, where a library has the title more than once.
_STATUS_ORDER = {AVAILABLE: 0, UNKNOWN: 1, OUT: 2, NOT_LENT: 3}


class Results:
    """What the catalogs found, as one list of titles."""

    def __init__(self, search: CatalogSearch):
        self.search = search
        self._groups: "OrderedDict[str, list[Hit]]" = OrderedDict()

    def add(self, hits: list[Hit]) -> None:
        for hit in hits:
            self._groups.setdefault(hit.key, []).append(hit)

    def titles(self, limit: int = MAX_TITLES) -> list[dict]:
        ranked = sorted(self._groups.values(), key=self._rank)
        return [self._title(hits) for hits in ranked[:limit]]

    def __len__(self) -> int:
        return len(self._groups)

    def _rank(self, hits: list[Hit]):
        """What was asked for by name first; then what is nearest the top of
        any catalog's own list; then what most libraries have."""
        asked = normal_title(self.search.title or self.search.anywhere)
        title = normal_title(hits[0].title)
        exact = 0 if asked and title == asked else 1 if asked and title.startswith(asked) else 2
        return exact, min(h.position for h in hits), -len({x.library.library_id for h in hits for x in h.holdings}), title

    @staticmethod
    def _title(hits: list[Hit]) -> dict:
        # The fullest record speaks for the title.
        best = max(hits, key=lambda h: (bool(h.summary), len(h.subjects), bool(h.isbns), bool(h.subtitle)))
        holdings: dict[str, Holding] = {}
        for hit in hits:
            for holding in hit.holdings:
                held = holdings.get(holding.library.library_id)
                if held is None:
                    holdings[holding.library.library_id] = holding
                    continue
                first, second = sorted((held, holding), key=lambda h: _STATUS_ORDER[h.status])
                holdings[holding.library.library_id] = Holding(
                    first.library, first.connection_id, first.record_id, first.call_number, first.location,
                    first.copies + second.copies, first.available + second.available, first.status, first.due,
                )
        listed = sorted(holdings.values(), key=lambda h: (_STATUS_ORDER[h.status], h.library.name.lower()))
        years = sorted({h.year for h in hits if h.year})
        isbns = list(dict.fromkeys(i for h in [best, *hits] for i in h.isbns))
        return {
            "key": best.key, "title": best.title, "subtitle": best.subtitle, "author": best.author,
            "format": best.format, "format_label": FORMATS[best.format],
            "year": years[-1] if years else None, "first_year": years[0] if years else None,
            "edition": best.edition, "publisher": best.publisher, "language": best.language,
            "isbns": isbns[:10], "lccn": next((h.lccn for h in [best, *hits] if h.lccn), None),
            "oclc": next((h.oclc for h in [best, *hits] if h.oclc), None),
            "summary": best.summary, "subjects": best.subjects,
            "holdings": [h.as_dict() for h in listed],
            "libraries": len(listed), "available_at": sum(1 for h in listed if h.status == AVAILABLE),
        }


# ---------------------------------------------------------------------------
# Asking
# ---------------------------------------------------------------------------

# A semaphore belongs to the event loop it was first waited on in.
_limits: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Semaphore]]" = (
    weakref.WeakKeyDictionary())


def _limit(name: str, size: int) -> asyncio.Semaphore:
    limits = _limits.setdefault(asyncio.get_running_loop(), {})
    # Named with its size, so that changing a connection's takes effect.
    return limits.setdefault(f"{name}/{size}", asyncio.Semaphore(size))


_cache: "OrderedDict[str, tuple[float, int, list[Hit]]]" = OrderedDict()


def _cache_key(catalog: Catalog, search: CatalogSearch, count: int) -> str:
    said = json.dumps([catalog.connection_id, catalog.config, [vars(lib) for lib in catalog.libraries], vars(search), count],
                      sort_keys=True, default=str)
    # Hashed: a connection's settings have its password in them.
    return hashlib.sha256(said.encode()).hexdigest()


def forget() -> None:
    """Forget what catalogs answered."""
    _cache.clear()


async def ask(catalog: Catalog, search: CatalogSearch, count: int = PER_CATALOG) -> tuple[int, list[Hit]]:
    """What one catalog has: how many records it found, and the titles among
    the first ``count`` that the libraries hold. Z3950Error if it can't say."""
    key = _cache_key(catalog, search, count)
    kept = _cache.get(key)
    if kept is not None and time.monotonic() - kept[0] < CACHE_SECONDS:
        return kept[1], kept[2]
    seconds = catalog.config.get("seconds") or library_system.DEFAULT_SECONDS
    try:
        # Waiting its turn counts against its time.
        async with asyncio.timeout(seconds):
            async with (_limit(catalog.connection_id, catalog.config.get("at_once") or library_system.DEFAULT_AT_ONCE),
                        _limit("all", MAX_CONNECTIONS)):
                found = await library_system.search_catalog(catalog.config, search, count=count, seconds=seconds)
    except TimeoutError:
        raise Z3950Error("timeout", f"The library's system took more than {seconds:g} seconds") from None
    hits = await asyncio.to_thread(
        lambda: [h for h in (hit_of(catalog, r, i) for i, r in enumerate(found.records)) if h is not None])
    _cache[key] = (time.monotonic(), found.count, hits)
    while len(_cache) > CACHE_ENTRIES:
        _cache.popitem(last=False)
    return found.count, hits


async def run(asked: list[Catalog], search: CatalogSearch, count: int = PER_CATALOG) -> AsyncIterator[dict]:
    """Search, and say what has been found as each catalog answers:

        {"titles": [...], "catalogs": [{"connection_id", "name", "state",
         "found", "shown", "message"}...], "searching": 3, "done": false}

    ``state`` is searching, found (with how many) or failed (with why). The
    first says only who is being asked; the last is ``done``."""
    results = Results(search)
    states = OrderedDict(
        (c.connection_id, {"connection_id": c.connection_id, "name": c.name, "state": "searching", "found": 0,
                           "shown": 0, "message": None})
        for c in asked
    )

    def said(waiting: int) -> dict:
        return {"titles": results.titles(), "total": len(results), "catalogs": list(states.values()),
                "searching": waiting, "done": waiting == 0}

    async def one(catalog: Catalog):
        try:
            return catalog, await ask(catalog, search, count), None
        except Z3950Error as error:
            return catalog, None, error.message
        except Exception:  # noqa: BLE001 - one library's answer must not lose the others'
            logger.exception("Interlibrary loan: searching %s failed", catalog.connection_id)
            return catalog, None, "Something went wrong reading this library's answer"

    tasks = {asyncio.create_task(one(c)) for c in asked}
    try:
        yield said(len(tasks))
        wait, at = FIRST_WAIT, time.monotonic()
        while tasks:
            finished, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            soon = at + wait - time.monotonic()
            if tasks and soon > 0:
                # Those that answer at about the same time are told of together.
                also, tasks = await asyncio.wait(tasks, timeout=soon)
                finished |= also
            for task in finished:
                catalog, answer, problem = task.result()
                state = states[catalog.connection_id]
                if answer is None:
                    state.update(state="failed", message=problem)
                    continue
                total, hits = answer
                results.add(hits)
                state.update(state="found", found=total, shown=min(total, count))
            yield said(len(tasks))
            wait, at = min(wait * 1.5, MOST_WAIT), time.monotonic()
    finally:
        # Whoever was searching has gone, or has everything.
        for task in tasks:
            task.cancel()
