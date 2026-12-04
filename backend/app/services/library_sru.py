"""SRU: searching the public library catalog over HTTP, as other library
systems do (Search/Retrieve via URL, versions 1.1 and 1.2, with CQL).

Interlibrary loan systems, union catalogs and cataloging clients search a
library this way; a Z39.50 gateway put in front of it (docker/metaproxy/)
gives the same search to those that speak only Z39.50.

What it serves is the public catalog: the same gate (discovery_service.
get_library_catalog_org), only records shown there, as MARCXML or Dublin
Core made the way OAI-PMH makes them (services/library_oai.py), so nothing
private leaves: no hidden record, holding or copy, no private copy note, no
local field.

Operations: ``explain`` (also with no operation), saying what can be
searched; ``searchRetrieve``, with ``query`` (CQL), ``startRecord``
(from 1), ``maximumRecords`` (default 10, at most 100), ``recordSchema``
(marcxml, the default, or dc) and ``recordPacking`` (xml or string).

CQL: terms, quoted phrases, ``and``, ``or``, ``not``, parentheses, and
``index relation term``; at most ``MAX_QUERY_LENGTH`` characters,
``MAX_BOOLEANS`` boolean operators (diagnostic 38) and parentheses
``MAX_NESTING`` deep. Indexes, by their usual names:

- anywhere: ``cql.serverChoice``, ``cql.anywhere``, ``cql.keywords``,
  ``bath.any`` and a bare term: the title, names, subjects, publisher,
  series, notes and identifiers;
- ``dc.title``, ``bath.title``; ``dc.creator``, ``bath.author``,
  ``bath.name``, ``dc.contributor`` (names linked to the record, and the
  statement of responsibility); ``dc.subject``, ``bath.subject``;
  ``dc.publisher``, ``bath.publisher``;
- ``bath.isbn`` (either form, 10 or 13), ``bath.issn``, ``bath.lccn``,
  ``bath.standardIdentifier`` (any of those and the OCLC number);
  ``rec.id`` (the record's id);
- ``dc.date``, ``bath.date``: the year, with ``= < > <= >=``.

An index may be named without its context set (``title``, ``author``,
``isbn``), as in dc, bath, cql or rec.

Relations: ``=`` and ``all`` (every word), ``any`` (any word), ``adj`` and
``==``/``exact`` (the phrase; for identifiers, the value). Anything else is
answered with the SRU diagnostic for it. Results come in title order.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, exists, false, func, or_
from sqlalchemy.orm import Session

from app.models import BibRecord, BibRecordName, BibRecordSubject, LibraryName, LibrarySubject

SRW = "http://www.loc.gov/zing/srw/"
DIAG = "http://www.loc.gov/zing/srw/diagnostic/"
ZEEREX = "http://explain.z3950.org/dtd/2.0/"
VERSIONS = ("1.1", "1.2")
DEFAULT_RECORDS = 10
MAX_RECORDS = 100
SCHEMAS = {
    "marcxml": "info:srw/schema/1/marcxml-v1.1",
    "dc": "info:srw/schema/1/dc-v1.1",
}
_SCHEMA_ALIASES = {
    "marcxml": "marcxml", "marc21": "marcxml", "marc": "marcxml", SCHEMAS["marcxml"]: "marcxml",
    "info:srw/schema/1/marcxml-v1.1-light": "marcxml",
    "dc": "dc", "oai_dc": "dc", SCHEMAS["dc"]: "dc",
}

# Index -> what it searches.
_ANYWHERE = "anywhere"
_INDEXES = {
    "cql.serverchoice": _ANYWHERE, "cql.anywhere": _ANYWHERE, "cql.keywords": _ANYWHERE, "bath.any": _ANYWHERE,
    "dc.anywhere": _ANYWHERE,
    "dc.title": "title", "bath.title": "title",
    "dc.creator": "name", "dc.contributor": "name", "bath.author": "name", "bath.name": "name",
    "bath.personalname": "name", "bath.corporatename": "name",
    "dc.subject": "subject", "bath.subject": "subject",
    "dc.publisher": "publisher", "bath.publisher": "publisher",
    "bath.isbn": "isbn", "bath.issn": "issn", "bath.lccn": "lccn", "bath.standardidentifier": "identifier",
    "dc.identifier": "identifier", "rec.id": "id",
    "dc.date": "date", "bath.date": "date",
}
_TEXT_RELATIONS = {"=", "all", "any", "adj", "==", "exact"}
_DATE_RELATIONS = {"=", "==", "<", ">", "<=", ">=", "exact"}

# Bounds on a query, so that reading and running it stay within limits
# whatever is sent: its length, its boolean operators (diagnostic 38), and
# how deeply its parentheses nest.
MAX_QUERY_LENGTH = 4000
MAX_BOOLEANS = 100
MAX_NESTING = 32


class SRUError(Exception):
    """An SRU diagnostic: ``number`` from the SRU diagnostics list, ``details``
    what it was about."""

    def __init__(self, number: int, message: str, details: str = ""):
        super().__init__(message)
        self.number = number
        self.message = message
        self.details = details


# ---------------------------------------------------------------------------
# CQL
# ---------------------------------------------------------------------------

@dataclass
class Clause:
    index: str
    relation: str
    term: str


@dataclass
class Boolean:
    op: str  # and, or, not
    left: object
    right: object


_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|(<=|>=|<>|==|=|<|>)|([^\s()"=<>]+))')


def _tokens(query: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    query = query.strip()
    while pos < len(query):
        m = _TOKEN.match(query, pos)
        if not m or m.end() == pos:
            raise SRUError(10, "Query syntax error", query)
        pos = m.end()
        if m.group(1):
            out.append(("(", "("))
        elif m.group(2):
            out.append((")", ")"))
        elif m.group(3) is not None:
            out.append(("term", re.sub(r"\\(.)", r"\1", m.group(3))))
        elif m.group(4):
            out.append(("rel", m.group(4)))
        else:
            out.append(("word", m.group(5)))
    return out


class _Parser:
    def __init__(self, query: str):
        if len(query) > MAX_QUERY_LENGTH:
            raise SRUError(10, "Query syntax error", f"The query is longer than {MAX_QUERY_LENGTH} characters")
        self.tokens = _tokens(query)
        self.at = 0
        self.booleans = 0
        self.depth = 0
        if not self.tokens:
            raise SRUError(10, "Query syntax error", "An empty query")

    def peek(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else (None, None)

    def take(self):
        token = self.peek()
        self.at += 1
        return token

    def parse(self):
        tree = self.query()
        if self.at != len(self.tokens):
            raise SRUError(10, "Query syntax error", f"Unexpected {self.peek()[1]!r}")
        return tree

    def query(self):
        left = self.clause()
        while True:
            kind, value = self.peek()
            if kind == "word" and value.lower() in ("and", "or", "not", "prox"):
                op = value.lower()
                self.take()
                if op == "prox":
                    raise SRUError(37, "Unsupported boolean operator", "prox")
                self.booleans += 1
                if self.booleans > MAX_BOOLEANS:
                    raise SRUError(38, "Too many boolean operators in query", str(MAX_BOOLEANS))
                left = Boolean(op, left, self.clause())
            else:
                return left

    def clause(self):
        kind, value = self.peek()
        if kind == "(":
            self.take()
            self.depth += 1
            if self.depth > MAX_NESTING:
                raise SRUError(10, "Query syntax error", f"Parentheses nested more than {MAX_NESTING} deep")
            inner = self.query()
            if self.take()[0] != ")":
                raise SRUError(10, "Query syntax error", "A parenthesis is not closed")
            self.depth -= 1
            return inner
        if kind not in ("word", "term"):
            raise SRUError(10, "Query syntax error", f"Expected a search term, found {value!r}")
        self.take()
        # index relation term, or a bare term.
        nxt_kind, nxt = self.peek()
        if kind == "word" and nxt_kind == "word" and "/" in nxt and self._term_follows():
            # A relation with modifiers: all/stem, =/relevant.
            raise SRUError(20, "Unsupported relation modifier", nxt)
        if kind == "word" and (nxt_kind == "rel" or (nxt_kind == "word" and nxt.lower() in _TEXT_RELATIONS
                                                     and self._term_follows())):
            index, relation = value, self.take()[1]
            term_kind, term = self.take()
            if term_kind not in ("word", "term"):
                raise SRUError(10, "Query syntax error", f"Expected a search term after {index} {relation}")
            return Clause(index.lower(), relation.lower(), term)
        return Clause("cql.serverchoice", "=", value)

    def _term_follows(self) -> bool:
        after = self.tokens[self.at + 1] if self.at + 1 < len(self.tokens) else (None, None)
        return after[0] in ("word", "term") and not (after[0] == "word" and after[1].lower() in ("and", "or", "not"))


def parse(query: str):
    """``query`` (CQL) as a tree of Clause and Boolean, or SRUError 10."""
    return _Parser(query).parse()


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------

def _words(term: str) -> list[str]:
    return [w for w in re.split(r"\s+", term.strip()) if w]


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _text_fields(what: str):
    R = BibRecord
    names = lambda pattern: exists().where(  # noqa: E731
        BibRecordName.bib_record_id == R.bib_record_id, BibRecordName.name_id == LibraryName.name_id,
        LibraryName.heading.ilike(pattern, escape="\\"),
    )
    subjects = lambda pattern: exists().where(  # noqa: E731
        BibRecordSubject.bib_record_id == R.bib_record_id, BibRecordSubject.subject_id == LibrarySubject.subject_id,
        LibrarySubject.heading.ilike(pattern, escape="\\"),
    )
    columns = {
        "title": [R.title, R.subtitle],
        "name": [R.statement_of_responsibility],
        "subject": [],
        "publisher": [R.publisher],
        _ANYWHERE: [R.title, R.subtitle, R.statement_of_responsibility, R.publisher, R.series_statement, R.notes,
                    R.isbn, R.issn, R.lccn, R.oclc_number, R.call_number],
    }[what]
    linked = {"title": [], "name": [names], "subject": [subjects], "publisher": [],
              _ANYWHERE: [names, subjects]}[what]

    def matches(pattern: str):
        return or_(*[c.ilike(pattern, escape="\\") for c in columns], *[f(pattern) for f in linked])
    return matches


def _identifier(what: str, relation: str, term: str):
    from app.services.copy_catalog import CopyCatalogError, isbn_forms, normalize_isbn, normalize_lccn

    if relation not in ("=", "==", "exact", "adj", "all", "any"):
        raise SRUError(19, "Unsupported relation", relation)
    R = BibRecord
    stored_isbn = func.upper(func.regexp_replace(func.coalesce(R.isbn, ""), "[^0-9Xx]", "", "g"))
    stored_issn = func.upper(func.regexp_replace(func.coalesce(R.issn, ""), "[^0-9Xx]", "", "g"))
    stored_lccn = func.lower(func.regexp_replace(func.coalesce(R.lccn, ""), r"\s", "", "g"))
    stored_oclc = func.regexp_replace(func.coalesce(R.oclc_number, ""), "[^0-9]", "", "g")
    conditions = []
    if what in ("isbn", "identifier"):
        try:
            conditions.append(stored_isbn.in_(isbn_forms(normalize_isbn(term))))
        except CopyCatalogError:
            if what == "isbn":
                return R.bib_record_id.is_(None)
    if what in ("issn", "identifier"):
        cleaned = re.sub(r"[^0-9Xx]", "", term).upper()
        if len(cleaned) == 8:
            conditions.append(stored_issn == cleaned)
        elif what == "issn":
            return R.bib_record_id.is_(None)
    if what in ("lccn", "identifier"):
        try:
            conditions.append(stored_lccn == normalize_lccn(term))
        except CopyCatalogError:
            if what == "lccn":
                return R.bib_record_id.is_(None)
    if what == "identifier":
        digits = re.sub(r"[^0-9]", "", term)
        if digits:
            conditions.append(stored_oclc == digits)
    return or_(*conditions) if conditions else R.bib_record_id.is_(None)


def _date(relation: str, term: str):
    if relation not in _DATE_RELATIONS:
        raise SRUError(19, "Unsupported relation", relation)
    if not re.fullmatch(r"-?\d{1,4}", term.strip()):
        raise SRUError(36, "Term in invalid format for index or relation", term)
    year = int(term)
    R = BibRecord
    start, end = R.date_earliest, func.coalesce(R.date_latest, R.date_earliest)
    if relation in ("=", "==", "exact"):
        return (start <= year) & (end >= year)
    if relation == "<":
        return start < year
    if relation == "<=":
        return start <= year
    if relation == ">":
        return end > year
    return end >= year


def _index(name: str) -> str | None:
    """What an index searches; one named without its context set (title,
    author, isbn) as in dc, bath, cql or rec."""
    if name in _INDEXES:
        return _INDEXES[name]
    if "." not in name:
        for prefix in ("dc", "bath", "cql", "rec"):
            if f"{prefix}.{name}" in _INDEXES:
                return _INDEXES[f"{prefix}.{name}"]
    return None


def _clause(clause: Clause):
    what = _index(clause.index)
    if what is None:
        raise SRUError(16, "Unsupported index", clause.index)
    if what == "date":
        return _date(clause.relation, clause.term)
    if what == "id":
        try:
            return BibRecord.bib_record_id == UUID(clause.term.strip())
        except ValueError:
            return BibRecord.bib_record_id.is_(None)
    if what in ("isbn", "issn", "lccn", "identifier"):
        return _identifier(what, clause.relation, clause.term)
    if clause.relation not in _TEXT_RELATIONS:
        raise SRUError(19, "Unsupported relation", clause.relation)
    matches = _text_fields(what)
    if clause.relation in ("adj", "==", "exact"):
        return matches(_like(clause.term.strip()))
    words = _words(clause.term)
    if not words:
        raise SRUError(27, "Empty term unsupported")
    parts = [matches(_like(w)) for w in words]
    return or_(*parts) if clause.relation == "any" else and_(*parts)


def condition(tree):
    """The tree as a filter on BibRecord."""
    if isinstance(tree, Clause):
        return _clause(tree)
    left, right = condition(tree.left), condition(tree.right)
    if tree.op == "and":
        return and_(left, right)
    if tree.op == "or":
        return or_(left, right)
    # A match on an empty field is unknown (NULL), not false, and NOT of
    # unknown is still unknown: without this, "a not b" would drop every
    # record with an empty field b searches.
    return and_(left, ~func.coalesce(right, false()))


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------

def _root(name: str, version: str) -> ET.Element:
    root = ET.Element(f"{{{SRW}}}{name}")
    ET.SubElement(root, f"{{{SRW}}}version").text = version
    return root


def _diagnostic(parent: ET.Element, error: SRUError) -> None:
    diagnostics = ET.SubElement(parent, f"{{{SRW}}}diagnostics")
    d = ET.SubElement(diagnostics, f"{{{DIAG}}}diagnostic")
    ET.SubElement(d, f"{{{DIAG}}}uri").text = f"info:srw/diagnostic/1/{error.number}"
    if error.details:
        ET.SubElement(d, f"{{{DIAG}}}details").text = error.details
    ET.SubElement(d, f"{{{DIAG}}}message").text = error.message


def _bytes(root: ET.Element) -> bytes:
    ET.register_namespace("srw", SRW)
    ET.register_namespace("diag", DIAG)
    ET.register_namespace("zr", ZEEREX)
    ET.register_namespace("marc", "http://www.loc.gov/MARC21/slim")
    ET.register_namespace("oai_dc", "http://www.openarchives.org/OAI/2.0/oai_dc/")
    ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")


@dataclass
class Server:
    """What the response says about where it is."""
    title: str
    host: str
    port: int
    database: str
    repo: object  # library_oai.Repository, for making records


def explain(server: Server, version: str = "1.2", error: SRUError | None = None) -> bytes:
    root = _root("explainResponse", version)
    record = ET.SubElement(root, f"{{{SRW}}}record")
    ET.SubElement(record, f"{{{SRW}}}recordSchema").text = "http://explain.z3950.org/dtd/2.0/"
    ET.SubElement(record, f"{{{SRW}}}recordPacking").text = "xml"
    data = ET.SubElement(record, f"{{{SRW}}}recordData")
    zr = ET.SubElement(data, f"{{{ZEEREX}}}explain")
    info = ET.SubElement(zr, f"{{{ZEEREX}}}serverInfo", {"protocol": "SRU", "version": version})
    ET.SubElement(info, f"{{{ZEEREX}}}host").text = server.host
    ET.SubElement(info, f"{{{ZEEREX}}}port").text = str(server.port)
    ET.SubElement(info, f"{{{ZEEREX}}}database").text = server.database
    db_info = ET.SubElement(zr, f"{{{ZEEREX}}}databaseInfo")
    ET.SubElement(db_info, f"{{{ZEEREX}}}title", {"lang": "en", "primary": "true"}).text = server.title
    index_info = ET.SubElement(zr, f"{{{ZEEREX}}}indexInfo")
    for name, identifier in (("cql", "info:srw/cql-context-set/1/cql-v1.2"),
                             ("dc", "info:srw/cql-context-set/1/dc-v1.1"),
                             ("bath", "http://zing.z3950.org/cql/bath/2.0/"),
                             ("rec", "info:srw/cql-context-set/2/rec-1.1")):
        ET.SubElement(index_info, f"{{{ZEEREX}}}set", {"name": name, "identifier": identifier})
    for index in _INDEXES:
        set_name, _, name = index.partition(".")
        element = ET.SubElement(index_info, f"{{{ZEEREX}}}index")
        ET.SubElement(element, f"{{{ZEEREX}}}title").text = index
        mapping = ET.SubElement(element, f"{{{ZEEREX}}}map")
        ET.SubElement(mapping, f"{{{ZEEREX}}}name", {"set": set_name}).text = name
    schema_info = ET.SubElement(zr, f"{{{ZEEREX}}}schemaInfo")
    for name, identifier in SCHEMAS.items():
        schema = ET.SubElement(schema_info, f"{{{ZEEREX}}}schema", {"identifier": identifier, "name": name})
        ET.SubElement(schema, f"{{{ZEEREX}}}title").text = {"marcxml": "MARC 21 XML", "dc": "Dublin Core"}[name]
    config = ET.SubElement(zr, f"{{{ZEEREX}}}configInfo")
    ET.SubElement(config, f"{{{ZEEREX}}}default", {"type": "numberOfRecords"}).text = str(DEFAULT_RECORDS)
    ET.SubElement(config, f"{{{ZEEREX}}}setting", {"type": "maximumRecords"}).text = str(MAX_RECORDS)
    ET.SubElement(config, f"{{{ZEEREX}}}default", {"type": "retrieveSchema"}).text = "marcxml"
    if error is not None:
        _diagnostic(root, error)
    return _bytes(root)


def _int(value: str | None, name: str, default: int, low: int, high: int | None = None) -> int:
    if value is None or value == "":
        return default
    if not re.fullmatch(r"\d+", value):
        raise SRUError(6, "Unsupported parameter value", name)
    number = int(value)
    if number < low or (high is not None and number > high):
        raise SRUError(6, "Unsupported parameter value", name)
    return number


def search_retrieve(db: Session, server: Server, org_id: UUID, args: dict[str, str], version: str) -> bytes:
    from pymarc.marcxml import record_to_xml_node

    from app.services import library_oai
    from app.services.library_locations import location_paths

    root = _root("searchRetrieveResponse", version)
    try:
        query = args.get("query")
        if not query:
            raise SRUError(7, "Mandatory parameter not supplied", "query")
        start = _int(args.get("startRecord"), "startRecord", 1, 1)
        maximum = _int(args.get("maximumRecords"), "maximumRecords", DEFAULT_RECORDS, 0, MAX_RECORDS)
        schema_name = (args.get("recordSchema") or "marcxml").strip()
        schema = _SCHEMA_ALIASES.get(schema_name) or _SCHEMA_ALIASES.get(schema_name.lower())
        if schema is None:
            raise SRUError(66, "Unknown schema for retrieval", schema_name)
        packing = (args.get("recordPacking") or "xml").lower()
        if packing not in ("xml", "string"):
            raise SRUError(71, "Unsupported record packing", packing)
        if args.get("sortKeys"):
            raise SRUError(80, "Sort not supported")
        found = (
            db.query(BibRecord.bib_record_id)
            .filter(BibRecord.organization_id == org_id, BibRecord.suppressed == False,  # noqa: E712
                    condition(parse(query)))
        )
        total = found.count()
        if total and start > total:
            raise SRUError(61, "First record position out of range", str(start))
        # Nothing found: nothing to fetch, from wherever it starts (a start
        # past what the database can count would fail there).
        ids = [] if start > total else [
            row[0] for row in found.order_by(func.lower(BibRecord.title), BibRecord.bib_record_id)
            .offset(start - 1).limit(maximum)
        ]
    except SRUError as error:
        ET.SubElement(root, f"{{{SRW}}}numberOfRecords").text = "0"
        _diagnostic(root, error)
        return _bytes(root)

    ET.SubElement(root, f"{{{SRW}}}numberOfRecords").text = str(total)
    if ids:
        records = library_oai.load_public(db, org_id, ids)
        paths = location_paths(db, org_id)
        container = ET.SubElement(root, f"{{{SRW}}}records")
        for position, record_id in enumerate(ids, start=start):
            record = records.get(record_id)
            if record is None:
                continue
            element = ET.SubElement(container, f"{{{SRW}}}record")
            ET.SubElement(element, f"{{{SRW}}}recordSchema").text = SCHEMAS[schema]
            ET.SubElement(element, f"{{{SRW}}}recordPacking").text = packing
            data = ET.SubElement(element, f"{{{SRW}}}recordData")
            if schema == "dc":
                body = library_oai.dublin_core(server.repo, record)
            else:
                body = record_to_xml_node(
                    library_oai.public_marc(db, record, paths, server.repo.marc_org_code), namespace=True,
                )
            if packing == "string":
                data.text = ET.tostring(body, encoding="unicode")
            else:
                data.append(body)
            ET.SubElement(element, f"{{{SRW}}}recordPosition").text = str(position)
        if start + len(ids) <= total:
            ET.SubElement(root, f"{{{SRW}}}nextRecordPosition").text = str(start + len(ids))
    echoed = ET.SubElement(root, f"{{{SRW}}}echoedSearchRetrieveRequest")
    ET.SubElement(echoed, f"{{{SRW}}}version").text = version
    ET.SubElement(echoed, f"{{{SRW}}}query").text = args.get("query")
    ET.SubElement(echoed, f"{{{SRW}}}startRecord").text = str(start)
    ET.SubElement(echoed, f"{{{SRW}}}maximumRecords").text = str(maximum)
    ET.SubElement(echoed, f"{{{SRW}}}recordSchema").text = SCHEMAS[schema]
    return _bytes(root)


def respond(db: Session, server: Server, org_id: UUID, args: dict[str, str]) -> bytes:
    """Answer an SRU request: explain (also with no operation) or
    searchRetrieve; anything else, a diagnostic."""
    operation = args.get("operation") or ("searchRetrieve" if args.get("query") else "explain")
    version = args.get("version") or "1.2"
    if version not in VERSIONS:
        return explain(server, "1.2", SRUError(5, "Unsupported version", version))
    if operation == "explain":
        return explain(server, version)
    if operation == "searchRetrieve":
        return search_retrieve(db, server, org_id, args, version)
    root = _root("explainResponse" if operation == "scan" else "searchRetrieveResponse", version)
    _diagnostic(root, SRUError(4, "Unsupported operation", operation))
    return _bytes(root)
