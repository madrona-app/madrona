"""An OAI-PMH 2.0 repository for a Library's public catalog.

Union catalogs, discovery layers (VuFind, Blacklight, commercial ones) and
aggregators harvest library records this way. One repository per
organization, at /api/discover/{slug}/library/oai, on only when its public
catalog is (discovery_service.get_library_catalog_org).

What it serves is what the public catalog shows, and nothing else:
  * records not hidden from the public catalog;
  * as ``oai_dc`` (required by the protocol) or ``marc21`` (MARCXML);
  * the MARC is the record's own, written by marc_crosswalk.to_marc, with
    the holdings the public sees (hidden holdings left out) and no barcodes
    or staff notes; with the copy notes the public catalog shows
    (services/library_copy_notes), the nonpublic part of an action note (583
    $x) removed; and without the fields MARC marks private (541, 561, 583
    with first indicator 0) or local (9XX);
  * a record deleted or hidden after it was public is reported as deleted
    (tombstones, services/library_tombstones.py): deletedRecord "persistent".

Sets are record types ("type:braille"). Datestamps are a record's last
change, to the second, in UTC. Resumption tokens carry the position (the last
datestamp and id), so they never expire and need no storage.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID
from xml.etree import ElementTree as ET

from sqlalchemy import and_, func, literal, or_, select, union_all
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BIB_RECORD_TYPES,
    BibHolding,
    BibRecord,
    BibRecordName,
    BibRecordSubject,
    BibRecordTombstone,
)

OAI = "http://www.openarchives.org/OAI/2.0/"
OAI_DC = "http://www.openarchives.org/OAI/2.0/oai_dc/"
DC = "http://purl.org/dc/elements/1.1/"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
MARC = "http://www.loc.gov/MARC21/slim"
PAGE_SIZE = 100
FORMATS = {
    "oai_dc": ("http://www.openarchives.org/OAI/2.0/oai_dc.xsd", OAI_DC),
    "marc21": ("http://www.loc.gov/standards/marcxml/schema/MARC21slim.xsd", MARC),
}
VERBS = ("Identify", "ListMetadataFormats", "ListSets", "ListIdentifiers", "ListRecords", "GetRecord")
_ARGS = {
    "Identify": (set(), set()),
    "ListMetadataFormats": (set(), {"identifier"}),
    "ListSets": (set(), {"resumptionToken"}),
    "ListIdentifiers": ({"metadataPrefix"}, {"from", "until", "set", "resumptionToken"}),
    "ListRecords": ({"metadataPrefix"}, {"from", "until", "set", "resumptionToken"}),
    "GetRecord": ({"identifier", "metadataPrefix"}, set()),
}
_DC_TYPES = {
    "book": "Text", "serial": "Text", "pamphlet": "Text", "braille": "Text", "large_print": "Text", "manuscript": "Text",
    "audio": "Sound", "video": "MovingImage",
}
_PRIVATE_WHEN_IND1_0 = ("541", "561", "583")
_SET_NAMES = {
    "book": "Books", "serial": "Serials", "pamphlet": "Pamphlets", "braille": "Braille", "large_print": "Large print",
    "audio": "Audio", "video": "Video", "manuscript": "Manuscripts", "other": "Other",
}

for prefix, uri in (("", OAI), ("oai_dc", OAI_DC), ("dc", DC), ("xsi", XSI), ("marc", MARC)):
    ET.register_namespace(prefix, uri)


class OAIError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Repository:
    org: object
    base_url: str       # the repository's own URL
    portal_url: str     # the public catalog, for record links
    host: str           # for oai identifiers
    marc_org_code: str | None  # the library's, for the MARC it sends


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: str, *, end: bool) -> datetime:
    try:
        if len(value) == 10:
            day = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return day + timedelta(days=1) if end else day
        moment = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return moment + timedelta(seconds=1) if end else moment
    except ValueError:
        raise OAIError("badArgument", f"Not a UTC datestamp: {value}") from None


def identifier(repo: Repository, record_id) -> str:
    return f"oai:{repo.host}:{repo.org.slug}/library/{record_id}"


def _record_id(repo: Repository, value: str) -> UUID:
    prefix = f"oai:{repo.host}:{repo.org.slug}/library/"
    try:
        if not value.startswith(prefix):
            raise ValueError
        return UUID(value[len(prefix):])
    except ValueError:
        raise OAIError("idDoesNotExist", f"No record has the identifier {value}") from None


def _encode_token(state: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(state, separators=(",", ":")).encode()).decode().rstrip("=")


def _decode_token(token: str) -> dict:
    try:
        state = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
        if not isinstance(state, dict) or state.get("p") not in FORMATS:
            raise ValueError
        return state
    except (ValueError, TypeError):
        raise OAIError("badResumptionToken", "The resumption token is not valid") from None


# ----------------------------------------------------------------------------
# Records
# ----------------------------------------------------------------------------

def _entries(db: Session, org_id, *, start: datetime | None, end: datetime | None, record_type: str | None,
             after: tuple[datetime, str] | None, limit: int):
    """(id, datestamp, deleted) for public records and tombstones, in datestamp order."""
    live = select(
        BibRecord.bib_record_id.label("id"), BibRecord.updated_at.label("stamp"), literal(False).label("deleted"),
    ).where(BibRecord.organization_id == org_id, BibRecord.suppressed == False)  # noqa: E712
    gone = select(
        BibRecordTombstone.bib_record_id.label("id"), BibRecordTombstone.removed_at.label("stamp"),
        literal(True).label("deleted"),
    ).where(BibRecordTombstone.organization_id == org_id)
    if record_type:
        live = live.where(BibRecord.record_type == record_type)
        gone = gone.where(BibRecordTombstone.record_type == record_type)
    both = union_all(live, gone).subquery()
    query = select(both.c.id, both.c.stamp, both.c.deleted)
    if start is not None:
        query = query.where(both.c.stamp >= start)
    if end is not None:
        query = query.where(both.c.stamp < end)
    if after is not None:
        stamp, last_id = after
        query = query.where(or_(both.c.stamp > stamp, and_(both.c.stamp == stamp, both.c.id > UUID(last_id))))
    return db.execute(query.order_by(both.c.stamp, both.c.id).limit(limit)).all()


def _load(db: Session, org_id, ids: list) -> dict:
    records = (
        db.query(BibRecord)
        .filter(BibRecord.organization_id == org_id, BibRecord.bib_record_id.in_(ids),
                BibRecord.suppressed == False)  # noqa: E712
        .options(
            selectinload(BibRecord.holdings).selectinload(BibHolding.items),
            selectinload(BibRecord.name_links).selectinload(BibRecordName.name),
            selectinload(BibRecord.subject_links).selectinload(BibRecordSubject.subject),
            selectinload(BibRecord.copy_notes),
        )
        .all()
    ) if ids else []
    return {r.bib_record_id: r for r in records}


def _public_marc(db: Session, record: BibRecord, paths: dict, org_code: str | None):
    from app.services import marc_crosswalk as mc

    names = [(link.name, link.role) for link in sorted(record.name_links, key=lambda x: x.display_order)
             if link.name is not None]
    subjects = [link.subject for link in sorted(record.subject_links, key=lambda x: x.display_order)
                if link.subject is not None]
    holdings = []
    for h in record.holdings:
        if h.suppressed:
            continue
        where = paths.get(h.location_id) if h.location_id else None
        holdings.append(mc.HoldingData(
            location_code=where.code if where else None, location_name=where.path if where else None,
            call_number=h.call_number, public_note=h.public_note, staff_note=None,
            items=[mc.ItemData(None, i.copy_number, i.enumeration) for i in h.items if i.status != "withdrawn"],
        ))
    from app.services.library_copy_notes import public_notes

    marc = mc.to_marc(record, names, subjects, holdings, copy_notes=public_notes(record), org_code=org_code)
    # Private copy notes were never written; this also holds for anything
    # else in the record MARC marks private, and for local fields.
    for f in list(marc.fields):
        tag = f.tag
        if tag.startswith("9") or (tag in _PRIVATE_WHEN_IND1_0 and getattr(f, "indicator1", None) == "0"):
            marc.remove_field(f)
        elif tag == "583":
            # $x is the action note's nonpublic part.
            for sub in [s for s in f.subfields if s.code == "x"]:
                f.subfields.remove(sub)
    return marc


def _dc(repo: Repository, record: BibRecord) -> ET.Element:
    dc = ET.Element(f"{{{OAI_DC}}}dc", {
        f"{{{XSI}}}schemaLocation": f"{OAI_DC} {FORMATS['oai_dc'][0]}",
    })

    def add(name: str, value):
        if value:
            ET.SubElement(dc, f"{{{DC}}}{name}").text = str(value)

    add("title", f"{record.title}: {record.subtitle}" if record.subtitle else record.title)
    for link in sorted(record.name_links, key=lambda x: x.display_order):
        if link.name is not None:
            add("creator" if link.role == "author" else "contributor", link.name.heading)
    for link in sorted(record.subject_links, key=lambda x: x.display_order):
        if link.subject is not None:
            add("subject", link.subject.heading)
    add("description", record.notes)
    add("publisher", record.publisher)
    add("date", record.date_display or record.date_earliest)
    add("type", _DC_TYPES.get(record.record_type, "Text"))
    add("format", record.extent)
    if record.isbn:
        add("identifier", f"urn:isbn:{record.isbn}")
    if record.issn:
        add("identifier", f"urn:issn:{record.issn}")
    add("identifier", f"{repo.portal_url}/{record.bib_record_id}")
    add("language", record.language)
    add("relation", record.series_statement)
    return dc


def _header(repo: Repository, parent: ET.Element, record_id, stamp: datetime, deleted: bool, record_type: str | None):
    header = ET.SubElement(parent, f"{{{OAI}}}header", {"status": "deleted"} if deleted else {})
    ET.SubElement(header, f"{{{OAI}}}identifier").text = identifier(repo, record_id)
    ET.SubElement(header, f"{{{OAI}}}datestamp").text = _stamp(stamp)
    if record_type:
        ET.SubElement(header, f"{{{OAI}}}setSpec").text = f"type:{record_type}"
    return header


def _record_element(repo: Repository, db: Session, parent: ET.Element, prefix: str, record_id, stamp, deleted,
                    record: BibRecord | None, record_type: str | None, paths: dict, *, with_metadata: bool):
    from pymarc.marcxml import record_to_xml_node

    if not with_metadata:
        _header(repo, parent, record_id, stamp, deleted, record_type)
        return
    element = ET.SubElement(parent, f"{{{OAI}}}record")
    _header(repo, element, record_id, stamp, deleted, record_type)
    if deleted or record is None:
        return
    metadata = ET.SubElement(element, f"{{{OAI}}}metadata")
    if prefix == "oai_dc":
        metadata.append(_dc(repo, record))
    else:
        metadata.append(record_to_xml_node(_public_marc(db, record, paths, repo.marc_org_code), namespace=True))


# ----------------------------------------------------------------------------
# Verbs
# ----------------------------------------------------------------------------

def _check_args(verb: str, args: dict) -> None:
    required, optional = _ARGS[verb]
    given = set(args) - {"verb"}
    if "resumptionToken" in given and given != {"resumptionToken"}:
        raise OAIError("badArgument", "resumptionToken is an exclusive argument")
    if "resumptionToken" in given:
        return
    missing = required - given
    extra = given - required - optional
    if missing:
        raise OAIError("badArgument", f"Missing argument: {', '.join(sorted(missing))}")
    if extra:
        raise OAIError("badArgument", f"Not an argument of {verb}: {', '.join(sorted(extra))}")


def _identify(repo: Repository, db: Session, root: ET.Element) -> None:
    from app.services.deployment_identity import support_address

    earliest = db.query(func.min(BibRecord.updated_at)).filter(BibRecord.organization_id == repo.org.organization_id).scalar()
    gone = db.query(func.min(BibRecordTombstone.removed_at)).filter(
        BibRecordTombstone.organization_id == repo.org.organization_id).scalar()
    first = min([d for d in (earliest, gone) if d] or [datetime(2000, 1, 1, tzinfo=timezone.utc)])
    el = ET.SubElement(root, f"{{{OAI}}}Identify")
    for tag, text in (
        ("repositoryName", f"{repo.org.name} library catalog"),
        ("baseURL", repo.base_url),
        ("protocolVersion", "2.0"),
        ("adminEmail", support_address()),
        ("earliestDatestamp", _stamp(first)),
        ("deletedRecord", "persistent"),
        ("granularity", "YYYY-MM-DDThh:mm:ssZ"),
    ):
        ET.SubElement(el, f"{{{OAI}}}{tag}").text = text


def _list_formats(repo: Repository, db: Session, root: ET.Element, args: dict) -> None:
    if "identifier" in args:
        rid = _record_id(repo, args["identifier"])
        known = db.query(BibRecord.bib_record_id).filter(
            BibRecord.organization_id == repo.org.organization_id, BibRecord.bib_record_id == rid,
            BibRecord.suppressed == False,  # noqa: E712
        ).first() or db.query(BibRecordTombstone.bib_record_id).filter(
            BibRecordTombstone.organization_id == repo.org.organization_id, BibRecordTombstone.bib_record_id == rid,
        ).first()
        if not known:
            raise OAIError("idDoesNotExist", f"No record has the identifier {args['identifier']}")
    el = ET.SubElement(root, f"{{{OAI}}}ListMetadataFormats")
    for prefix, (schema, namespace) in FORMATS.items():
        fmt = ET.SubElement(el, f"{{{OAI}}}metadataFormat")
        ET.SubElement(fmt, f"{{{OAI}}}metadataPrefix").text = prefix
        ET.SubElement(fmt, f"{{{OAI}}}schema").text = schema
        ET.SubElement(fmt, f"{{{OAI}}}metadataNamespace").text = namespace


def _list_sets(repo: Repository, db: Session, root: ET.Element, args: dict) -> None:
    if "resumptionToken" in args:
        raise OAIError("badResumptionToken", "ListSets returns every set at once")
    el = ET.SubElement(root, f"{{{OAI}}}ListSets")
    for record_type in BIB_RECORD_TYPES:
        s = ET.SubElement(el, f"{{{OAI}}}set")
        ET.SubElement(s, f"{{{OAI}}}setSpec").text = f"type:{record_type}"
        ET.SubElement(s, f"{{{OAI}}}setName").text = _SET_NAMES.get(record_type, record_type.replace("_", " ").capitalize())


def _list(repo: Repository, db: Session, root: ET.Element, verb: str, args: dict) -> None:
    from app.services.library_locations import location_paths

    if "resumptionToken" in args:
        state = _decode_token(args["resumptionToken"])
    else:
        state = {"p": args["metadataPrefix"], "f": args.get("from"), "u": args.get("until"), "s": args.get("set")}
    prefix = state["p"]
    if prefix not in FORMATS:
        raise OAIError("cannotDisseminateFormat", f"The format {prefix} is not available")
    record_type = None
    if state.get("s"):
        if not str(state["s"]).startswith("type:") or state["s"][5:] not in BIB_RECORD_TYPES:
            raise OAIError("badArgument", f"No set {state['s']}")
        record_type = state["s"][5:]
    start = _parse_date(state["f"], end=False) if state.get("f") else None
    end = _parse_date(state["u"], end=True) if state.get("u") else None
    if state.get("f") and state.get("u") and len(state["f"]) != len(state["u"]):
        raise OAIError("badArgument", "from and until must have the same granularity")
    after = (datetime.fromisoformat(state["a"]), state["i"]) if state.get("a") else None

    org_id = repo.org.organization_id
    rows = _entries(db, org_id, start=start, end=end, record_type=record_type, after=after, limit=PAGE_SIZE + 1)
    if not rows and after is None:
        raise OAIError("noRecordsMatch", "No records match")
    page, more = rows[:PAGE_SIZE], len(rows) > PAGE_SIZE
    loaded = _load(db, org_id, [r.id for r in page if not r.deleted])
    types = dict(db.query(BibRecordTombstone.bib_record_id, BibRecordTombstone.record_type).filter(
        BibRecordTombstone.bib_record_id.in_([r.id for r in page if r.deleted]),
    ).all()) if any(r.deleted for r in page) else {}
    paths = location_paths(db, org_id) if verb == "ListRecords" and prefix == "marc21" else {}
    el = ET.SubElement(root, f"{{{OAI}}}{verb}")
    for row in page:
        record = loaded.get(row.id)
        deleted = row.deleted or record is None
        record_type_of = types.get(row.id) if row.deleted else (record.record_type if record else None)
        _record_element(repo, db, el, prefix, row.id, row.stamp, deleted, record, record_type_of, paths,
                        with_metadata=verb == "ListRecords")
    token = ET.SubElement(el, f"{{{OAI}}}resumptionToken")
    if more:
        last = page[-1]
        token.text = _encode_token({**state, "a": last.stamp.isoformat(), "i": str(last.id)})


def _get_record(repo: Repository, db: Session, root: ET.Element, args: dict) -> None:
    from app.services.library_locations import location_paths

    prefix = args["metadataPrefix"]
    rid = _record_id(repo, args["identifier"])
    org_id = repo.org.organization_id
    record = _load(db, org_id, [rid]).get(rid)
    stone = None if record else db.query(BibRecordTombstone).filter(
        BibRecordTombstone.organization_id == org_id, BibRecordTombstone.bib_record_id == rid,
    ).first()
    if record is None and stone is None:
        raise OAIError("idDoesNotExist", f"No record has the identifier {args['identifier']}")
    if prefix not in FORMATS:
        raise OAIError("cannotDisseminateFormat", f"The format {prefix} is not available")
    el = ET.SubElement(root, f"{{{OAI}}}GetRecord")
    paths = location_paths(db, org_id) if record is not None and prefix == "marc21" else {}
    _record_element(
        repo, db, el, prefix, rid, record.updated_at if record else stone.removed_at, record is None, record,
        record.record_type if record else stone.record_type, paths, with_metadata=True,
    )


def respond(repo: Repository, db: Session, args: dict[str, list[str]]) -> bytes:
    """The OAI-PMH response document for a request's arguments."""
    root = ET.Element(f"{{{OAI}}}OAI-PMH", {
        f"{{{XSI}}}schemaLocation": f"{OAI} http://www.openarchives.org/OAI/2.0/OAI-PMH.xsd",
    })
    ET.SubElement(root, f"{{{OAI}}}responseDate").text = _stamp(datetime.now(timezone.utc))
    request = ET.SubElement(root, f"{{{OAI}}}request")
    request.text = repo.base_url
    try:
        repeated = [k for k, v in args.items() if len(v) > 1]
        flat = {k: v[0] for k, v in args.items()}
        verb = flat.get("verb")
        if verb not in VERBS:
            raise OAIError("badVerb", "Not an OAI-PMH verb" if verb else "No verb")
        if repeated:
            raise OAIError("badArgument", f"Repeated argument: {', '.join(repeated)}")
        _check_args(verb, flat)
        # The request element echoes the arguments only when they were valid.
        for key, value in flat.items():
            request.set(key, value)
        if verb == "Identify":
            _identify(repo, db, root)
        elif verb == "ListMetadataFormats":
            _list_formats(repo, db, root, flat)
        elif verb == "ListSets":
            _list_sets(repo, db, root, flat)
        elif verb == "GetRecord":
            _get_record(repo, db, root, flat)
        else:
            _list(repo, db, root, verb, flat)
    except OAIError as exc:
        for extra in [c for c in list(root) if c.tag not in (f"{{{OAI}}}responseDate", f"{{{OAI}}}request")]:
            root.remove(extra)
        if exc.code in ("badVerb", "badArgument"):
            for key in list(request.attrib):
                del request.attrib[key]
        ET.SubElement(root, f"{{{OAI}}}error", {"code": exc.code}).text = str(exc)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
