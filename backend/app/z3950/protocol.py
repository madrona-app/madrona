"""Z39.50 (ANSI/NISO Z39.50-2003) messages: what the server reads and writes.

Init, Search, Present and Close, in BER (app/z3950/ber.py), with the tags
the standard's ASN.1 gives them. A search's query is type-1 (RPN) with
Bib-1 attributes, turned into the same search SRU runs
(services/library_sru.py): ``bib1_to_cql``. Records go out as MARC 21
(USMARC), MARCXML, SUTRS or OPAC (MARC 21, with the copies and whether each
is in: ``opac_record``), each in an EXTERNAL; problems as Bib-1 diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services import library_sru
from app.z3950 import ber
from app.z3950.ber import CONTEXT, UNIVERSAL, BerError, Node

# PDU tags.
INIT_REQUEST, INIT_RESPONSE = 20, 21
SEARCH_REQUEST, SEARCH_RESPONSE = 22, 23
PRESENT_REQUEST, PRESENT_RESPONSE = 24, 25
CLOSE = 48

BIB1 = "1.2.840.10003.3.1"
BIB1_DIAG = "1.2.840.10003.4.1"
USMARC = "1.2.840.10003.5.10"
MARCXML = "1.2.840.10003.5.109.10"
SUTRS = "1.2.840.10003.5.101"
OPAC = "1.2.840.10003.5.102"
SYNTAXES = {USMARC: "usmarc", MARCXML: "marcxml", SUTRS: "sutrs", OPAC: "opac"}

# Options this server offers: search, present, named result sets.
OPTIONS = [0, 1, 14]
OPTION_BITS = 16
VERSIONS = [0, 1, 2]

# Close reasons.
FINISHED, SYSTEM_PROBLEM, PROTOCOL_ERROR, LACK_OF_ACTIVITY = 0, 2, 6, 7


class Diagnostic(Exception):
    """A Bib-1 diagnostic: ``condition`` from the Bib-1 list, ``addinfo``
    what it was about."""

    def __init__(self, condition: int, addinfo: str = ""):
        super().__init__(f"Bib-1 diagnostic {condition}: {addinfo}")
        self.condition = condition
        self.addinfo = addinfo


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

@dataclass
class Init:
    reference_id: bytes | None
    versions: set[int]
    options: set[int]
    preferred_message_size: int
    exceptional_record_size: int
    implementation: str


@dataclass
class Search:
    reference_id: bytes | None
    small_set_upper_bound: int
    large_set_lower_bound: int
    medium_set_present_number: int
    replace: bool
    result_set: str
    databases: list[str]
    syntax: str | None
    query: Node | None
    query_type: int


@dataclass
class Present:
    reference_id: bytes | None
    result_set: str
    start: int
    count: int
    syntax: str | None


@dataclass
class Close:
    reference_id: bytes | None
    reason: int


def _reference(node: Node) -> bytes | None:
    ref = node.ctx(2)
    return ref.value if ref is not None else None


def _int(node: Node, tag: int, default: int = 0) -> int:
    child = node.ctx(tag)
    return child.int() if child is not None else default


def parse(data: bytes):
    """A request PDU as Init, Search, Present or Close; BerError if it is
    none of those, or malformed."""
    pdu = ber.decode_all(data)
    if pdu.cls != CONTEXT or not pdu.constructed:
        raise BerError("Not a Z39.50 PDU")
    if pdu.tag == INIT_REQUEST:
        version, options = pdu.ctx(3), pdu.ctx(4)
        name = pdu.ctx(111)
        return Init(
            reference_id=_reference(pdu),
            versions=ber.decode_bits(version.value) if version else set(),
            options=ber.decode_bits(options.value) if options else set(),
            preferred_message_size=_int(pdu, 5, 1024 * 1024),
            exceptional_record_size=_int(pdu, 6, 1024 * 1024),
            implementation=name.text() if name is not None else "",
        )
    if pdu.tag == SEARCH_REQUEST:
        dbs = pdu.ctx(18)
        syntax = pdu.ctx(104)
        query = pdu.ctx(21)
        inner = query.children[0] if query is not None and query.children else None
        name = pdu.ctx(17)
        return Search(
            reference_id=_reference(pdu),
            small_set_upper_bound=_int(pdu, 13),
            large_set_lower_bound=_int(pdu, 14, 1),
            medium_set_present_number=_int(pdu, 15),
            replace=bool(pdu.ctx(16).bool()) if pdu.ctx(16) is not None else True,
            result_set=name.text() if name is not None else "default",
            databases=[d.text() for d in (dbs.children if dbs is not None else [])],
            syntax=syntax.oid() if syntax is not None else None,
            query=inner,
            query_type=inner.tag if inner is not None and inner.cls == CONTEXT else -1,
        )
    if pdu.tag == PRESENT_REQUEST:
        syntax = pdu.ctx(104)
        name = pdu.ctx(31)
        return Present(
            reference_id=_reference(pdu),
            result_set=name.text() if name is not None else "default",
            start=_int(pdu, 30, 1),
            count=_int(pdu, 29, 1),
            syntax=syntax.oid() if syntax is not None else None,
        )
    if pdu.tag == CLOSE:
        return Close(reference_id=_reference(pdu), reason=_int(pdu, 211))
    raise BerError(f"Z39.50 PDU {pdu.tag} is not supported")


# ---------------------------------------------------------------------------
# Bib-1 to CQL
# ---------------------------------------------------------------------------

# Use attributes (type 1) -> the SRU index searched.
USE = {
    4: "dc.title", 5: "dc.title", 6: "dc.title", 33: "dc.title", 43: "dc.title",
    1003: "dc.creator", 1004: "dc.creator", 1005: "dc.creator", 1006: "dc.creator", 2: "dc.creator",
    1: "dc.creator",
    21: "dc.subject", 25: "dc.subject", 27: "dc.subject", 29: "dc.subject", 47: "dc.subject",
    7: "bath.isbn", 8: "bath.issn", 9: "bath.lccn", 1007: "bath.standardIdentifier", 1211: "bath.standardIdentifier",
    12: "rec.id",
    31: "dc.date", 30: "dc.date",
    1018: "dc.publisher",
    1016: "cql.serverChoice", 1017: "cql.serverChoice", 1035: "cql.serverChoice",
}
# Relation attributes (type 2) -> CQL relation.
RELATION = {1: "<", 2: "<=", 3: "=", 4: ">=", 5: ">", 102: "=", 103: "="}


@dataclass
class _Attributes:
    use: int | None = None
    relation: int = 3
    structure: int | None = None
    other: list[tuple[int, int]] = field(default_factory=list)


def _attributes(node: Node) -> _Attributes:
    out = _Attributes()
    for element in node.children:
        type_ = element.ctx(120)
        value = element.ctx(121)
        if type_ is None:
            continue
        if value is None:
            # A complex value: not supported.
            raise Diagnostic(113, str(type_.int()))
        kind, number = type_.int(), value.int()
        if kind == 1:
            out.use = number
        elif kind == 2:
            out.relation = number
        elif kind == 4:
            out.structure = number
        elif kind in (3, 5, 6):
            # Position, truncation and completeness: each word is matched
            # anywhere within a field, as SRU matches it, whatever they say.
            continue
        else:
            raise Diagnostic(113, str(kind))
    return out


def _term(node: Node) -> str:
    for child in node.children:
        if child.cls == CONTEXT and child.tag in (45, 216):
            return child.text()
        if child.cls == CONTEXT and child.tag == 215:
            return str(child.int())
    raise Diagnostic(229, "term type")


def _operand(node: Node):
    """An operand (attributes plus term) as a CQL clause."""
    apt = node.ctx(102) if not (node.cls == CONTEXT and node.tag == 102) else node
    if apt is None:
        if node.ctx(31) is not None:
            raise Diagnostic(18, "result set as an operand")
        raise Diagnostic(108, "operand")
    attrs = _attributes(apt.ctx(44) or Node(CONTEXT, 44, True))
    term = _term(apt)
    if attrs.use is not None and attrs.use not in USE:
        raise Diagnostic(114, str(attrs.use))
    index = USE.get(attrs.use, "cql.serverChoice")
    if attrs.relation not in RELATION:
        raise Diagnostic(117, str(attrs.relation))
    relation = RELATION[attrs.relation]
    if relation != "=" and index != "dc.date":
        raise Diagnostic(117, str(attrs.relation))
    if relation == "=" and index != "dc.date":
        if attrs.structure == 1:
            relation = "adj"
        elif attrs.structure == 6:
            relation = "all"
        elif attrs.structure not in (None, 2, 3, 4, 5, 101, 103, 104, 105, 106, 107, 108, 109):
            raise Diagnostic(118, str(attrs.structure))
    return library_sru.Clause(index.lower(), relation, term)


def _rpn(node: Node):
    if node.cls == CONTEXT and node.tag == 0:
        if not node.children:
            raise Diagnostic(108, "empty operand")
        return _operand(node.children[0])
    if node.cls == CONTEXT and node.tag == 1:
        if len(node.children) != 3:
            raise Diagnostic(108, "operation")
        left, right, operator = node.children
        op = operator.children[0].tag if operator.children else -1
        name = {0: "and", 1: "or", 2: "not"}.get(op)
        if name is None:
            raise Diagnostic(110 if op == 3 else 108, "proximity" if op == 3 else "operator")
        return library_sru.Boolean(name, _rpn(left), _rpn(right))
    raise Diagnostic(108, "RPN structure")


def bib1_to_cql(query: Node):
    """A type-1 (RPN) query as the search tree SRU runs; Diagnostic if it
    can't be."""
    if len(query.children) != 2:
        raise Diagnostic(108, "RPN query")
    attribute_set, structure = query.children
    if attribute_set.cls == UNIVERSAL and attribute_set.tag == ber.OID and attribute_set.oid() != BIB1:
        raise Diagnostic(121, attribute_set.oid())
    return _rpn(structure)


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------

def _ref(reference_id: bytes | None) -> bytes:
    return ber.tlv(CONTEXT, 2, reference_id) if reference_id is not None else b""


def init_response(request: Init, *, accepted: bool, message_size: int, record_size: int) -> bytes:
    versions = sorted(request.versions & set(VERSIONS)) or [2]
    options = sorted(request.options & set(OPTIONS)) if request.options else OPTIONS
    return ber.constructed(
        CONTEXT, INIT_RESPONSE,
        _ref(request.reference_id),
        ber.tlv(CONTEXT, 3, ber.encode_bits(versions, 3)),
        ber.tlv(CONTEXT, 4, ber.encode_bits(options, OPTION_BITS)),
        ber.ctx_int(5, message_size),
        ber.ctx_int(6, record_size),
        ber.ctx_bool(12, accepted),
        ber.ctx_text(110, "madrona"),
        ber.ctx_text(111, "Madrona Library Z39.50 server"),
        ber.ctx_text(112, "1"),
    )


@dataclass
class OpacCopy:
    """One copy, for an OPAC record."""
    available: bool
    due: str | None = None
    restrictions: str | None = None
    on_hold: bool = False
    enumeration: str | None = None
    temporary_location: str | None = None


@dataclass
class OpacHolding:
    """Copies shelved together, for an OPAC record."""
    library: str | None = None
    branch: str | None = None
    location: str | None = None
    call_number: str | None = None
    note: str | None = None
    enumeration: str | None = None
    copies: list[OpacCopy] = field(default_factory=list)


def _texts(*fields: tuple[int, str | None]) -> list[bytes]:
    return [ber.ctx_text(tag, text) for tag, text in fields if text]


def opac_record(marc: bytes, holdings: list[OpacHolding]) -> bytes:
    """An OPACRecord (Z39.50 appendix REC.2): the record in MARC 21, and its
    holdings, each as HoldingsAndCircData."""
    out = []
    for h in holdings:
        copies = [
            ber.constructed(
                UNIVERSAL, ber.SEQUENCE,
                ber.ctx_bool(1, c.available),
                *_texts((2, c.due), (4, c.restrictions)),
                # Whether it can be renewed, which depends on who has it: not said to be.
                ber.ctx_bool(6, False),
                ber.ctx_bool(7, c.on_hold),
                *_texts((8, c.enumeration), (10, c.temporary_location)),
            )
            for c in h.copies
        ]
        out.append(ber.constructed(
            CONTEXT, 2,
            *_texts((8, h.library), (9, h.branch), (10, h.location), (11, h.call_number), (14, h.note),
                    (17, h.enumeration)),
            *([ber.constructed(CONTEXT, 19, *copies)] if copies else []),
        ))
    return ber.constructed(
        UNIVERSAL, ber.SEQUENCE,
        ber.constructed(CONTEXT, 1, ber.uni_oid(USMARC), ber.tlv(CONTEXT, 1, marc)),
        *([ber.constructed(CONTEXT, 2, *out)] if out else []),
    )


def _records(records: list[tuple[str, str, bytes]], database: str) -> bytes:
    """Response records: (syntax OID, kind, bytes) each, as NamePlusRecord."""
    out = []
    for syntax, _kind, data in records:
        if syntax == SUTRS:
            # SUTRS is an ASN.1 type (InternationalString), so it goes as
            # one: single-ASN1-type, [0] holding a GeneralString. Clients
            # read octet-aligned content of a syntax they know as that
            # syntax's own BER, which plain text isn't; YAZ and ZOOM refuse
            # it ("Required data element missing").
            encoding = ber.constructed(CONTEXT, 0, ber.tlv(UNIVERSAL, ber.GENERAL_STRING, data))
        elif syntax == OPAC:
            # ASN.1 too, and already in BER.
            encoding = ber.constructed(CONTEXT, 0, data)
        else:
            # MARC 21 and MARCXML aren't ASN.1: their bytes go as they are.
            encoding = ber.tlv(CONTEXT, 1, data)
        external = ber.constructed(UNIVERSAL, ber.EXTERNAL, ber.uni_oid(syntax), encoding)
        out.append(ber.constructed(
            UNIVERSAL, ber.SEQUENCE,
            ber.ctx_text(0, database),
            ber.constructed(CONTEXT, 1, ber.constructed(CONTEXT, 1, external)),
        ))
    return ber.constructed(CONTEXT, 28, *out)


def search_response(request: Search, *, count: int, records: list | None = None, database: str = "",
                    diagnostic: Diagnostic | None = None) -> bytes:
    returned = len(records or [])
    parts = [
        _ref(request.reference_id),
        ber.ctx_int(23, count),
        ber.ctx_int(24, returned),
        ber.ctx_int(25, returned + 1),
        ber.ctx_bool(22, diagnostic is None),
    ]
    if diagnostic is not None:
        # No result set was made.
        parts.append(ber.ctx_int(26, 3))
        parts.append(ber.constructed(CONTEXT, 130, *_diag_parts(diagnostic)))
    else:
        parts.append(ber.ctx_int(27, 0))
        if records:
            parts.append(_records(records, database))
    return ber.constructed(CONTEXT, SEARCH_RESPONSE, *parts)


def _diag_parts(diagnostic: Diagnostic) -> list[bytes]:
    """A DefaultDiagFormat's contents: Bib-1, the condition, what it was about."""
    return [
        ber.uni_oid(BIB1_DIAG),
        ber.uni_int(diagnostic.condition),
        ber.tlv(UNIVERSAL, ber.VISIBLE_STRING, diagnostic.addinfo.encode("ascii", "replace")),
    ]


def present_response(request: Present, *, records: list | None = None, next_position: int = 0, database: str = "",
                     diagnostic: Diagnostic | None = None) -> bytes:
    parts = [_ref(request.reference_id), ber.ctx_int(24, len(records or [])), ber.ctx_int(25, next_position)]
    if diagnostic is not None:
        parts.append(ber.ctx_int(27, 5))
        parts.append(ber.constructed(CONTEXT, 130, *_diag_parts(diagnostic)))
    else:
        parts.append(ber.ctx_int(27, 0))
        parts.append(_records(records or [], database))
    return ber.constructed(CONTEXT, PRESENT_RESPONSE, *parts)


def close(reference_id: bytes | None, reason: int, why: str = "") -> bytes:
    return ber.constructed(
        CONTEXT, CLOSE,
        _ref(reference_id),
        ber.ctx_int(211, reason),
        ber.ctx_text(3, why) if why else b"",
    )
