"""MARC 21 bibliographic records to and from library records.

Reading accepts binary MARC 21 (ISO 2709, ``.mrc``), in UTF-8 or MARC-8, and
MARCXML. MARCXML is parsed with defusedxml (no external entities, no entity
expansion), and text is normalized to Unicode NFC, so a MARC-8 "é" (an "e"
and a combining acute) is stored and searched as one character.

``to_library`` maps a record onto the columns of a BibRecord, the names and
subjects it carries, and the holdings and items in its 852 and 876 fields.
The whole record is kept as MARC-in-JSON (``marc_json``), so nothing in it is
lost, including fields Madrona has no column for.

``to_marc`` builds the record back. Each mapped field is compared with what the
original record would map to: a value nobody changed is written out exactly as
it came in, subfields and all; a value changed in Madrona replaces the MARC
fields it came from. Fields Madrona does not model pass through untouched.
Holdings and items, and the notes about the library's own copy, are always
written from Madrona's own data, since that is where they are kept.

The field map (MARC tag -> column):
  245 $a $n $p -> title        245 $b -> subtitle     245 $c -> statement_of_responsibility
  250          -> edition      264/260 $a $b $c -> place, publisher, date_display
  008/06-14    -> date_earliest, date_latest (years; "19uu" spans 1900-1999)
  300          -> extent       490 (else 830) -> series_statement
  041 $a / 008/35-37 -> language
  020 $a -> isbn   022 $a -> issn   010 $a -> lccn   035 "(OCoLC)" -> oclc_number
  050 / 090 / 099 (else 082) -> call_number
  500 504 505 520 546 -> notes   538 -> format_notes
  leader/06-07, 008/23, 007/00 -> record_type
  100/110/111, 700/710/711 -> names (role from $e or $4; LC name id from $0)
  600-655 -> subjects (vocabulary from the second indicator or $2; id from $0)
  852 -> holdings (location by $b code, else $c name; call number $h $i)
  876 -> items ($p barcode, $t copy number, $3 volume)
  541 561 562 563 583 -> copy notes (privacy from the first indicator of 541,
      561 and 583; $3 -> materials specified; a 583 $x, which MARC defines as a
      nonpublic note, becomes a separate private note)
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pymarc
from pymarc import Field, Leader, MARCReader, Record, Subfield

MAX_BYTES = 30 * 1024 * 1024
MAX_RECORDS = 5000


class MARCError(ValueError):
    """The file as a whole cannot be read as MARC."""


# ============================================================================
# Reading
# ============================================================================

def _is_xml(data: bytes) -> bool:
    head = data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
    return head == b"<"


def read_records(data: bytes) -> tuple[list[tuple[int, Record]], list[str]]:
    """Every record in the file, numbered from 1, and an error per unreadable one."""
    if len(data) > MAX_BYTES:
        raise MARCError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    if not data.strip():
        raise MARCError("The file is empty.")

    records: list[tuple[int, Record]] = []
    errors: list[str] = []
    if _is_xml(data):
        import defusedxml.sax
        from pymarc.marcxml import XmlHandler
        from xml.sax.handler import feature_namespaces

        handler = XmlHandler(normalize_form="NFC")
        parser = defusedxml.sax.make_parser()
        parser.setContentHandler(handler)
        parser.setFeature(feature_namespaces, 1)
        try:
            parser.parse(io.BytesIO(data))
        except Exception as exc:  # noqa: BLE001 - any parse failure is a bad file
            raise MARCError(f"This is not valid MARCXML: {exc}") from None
        records = list(enumerate(handler.records, 1))
    else:
        reader = MARCReader(
            io.BytesIO(data), to_unicode=True, force_utf8=False, permissive=True, utf8_handling="replace",
        )
        for index, record in enumerate(reader, 1):
            if record is None:
                errors.append(f"Record {index} could not be read: {reader.current_exception}")
                continue
            records.append((index, _normalized(record)))
            if len(records) > MAX_RECORDS:
                break
    if len(records) > MAX_RECORDS:
        raise MARCError(f"The file has more than {MAX_RECORDS:,} records. Split it and import each part.")
    if not records and not errors:
        raise MARCError("No MARC records were found in the file.")
    return records, errors


def _normalized(record: Record) -> Record:
    for f in record.fields:
        if f.is_control_field():
            f.data = unicodedata.normalize("NFC", f.data)
        else:
            f.subfields = [Subfield(s.code, unicodedata.normalize("NFC", s.value)) for s in f.subfields]
    return record


# ============================================================================
# MARC -> library record
# ============================================================================

@dataclass
class NameHeading:
    heading: str
    name_type: str
    dates: str | None
    lcnaf_id: str | None
    role: str


@dataclass
class SubjectHeading:
    heading: str
    subject_type: str
    vocabulary: str
    authority_id: str | None


@dataclass
class ItemData:
    barcode: str | None
    copy_number: str | None
    enumeration: str | None
    # 876 $l: where the copy is for now, relative to its 852. A location's
    # code, else its name or path.
    temporary_location: str | None = None


@dataclass
class HoldingData:
    location_code: str | None
    location_name: str | None
    call_number: str | None
    public_note: str | None
    staff_note: str | None
    items: list[ItemData] = field(default_factory=list)


@dataclass
class CopyNoteData:
    note_type: str
    text: str
    materials_specified: str | None
    is_private: bool
    marc_subfields: list[list[str]] | None = None
    institution: str | None = None  # $5: the library whose copy it is about, if the field says


@dataclass
class LibraryData:
    columns: dict
    names: list[NameHeading]
    subjects: list[SubjectHeading]
    holdings: list[HoldingData]
    marc_json: dict
    warnings: list[str]
    copy_notes: list[CopyNoteData] = field(default_factory=list)


# Trailing ISBD punctuation that MARC carries for display: "Title /", "Place :".
_ISBD_TAIL = re.compile(r"[\s/:;,=]+$")
_LAST_WORD = re.compile(r"(\w+)\.$")
# Words whose closing point is part of the word, not punctuation: "2nd ed.",
# "312 p.", "Example Co.", "[et al.]". Single letters (initials, as in
# "Cormen, Thomas H.") keep theirs too. "cm" is a symbol, not an abbreviation,
# so the point in "20 cm." is punctuation.
_ABBREVIATIONS = frozenset({
    "abr", "al", "approx", "assn", "assoc", "aufl", "augm", "bd", "bros", "ca", "cent", "co", "col",
    "comp", "comps", "corp", "corr", "dept", "dr", "ed", "edn", "eds", "enl", "etc", "fig", "figs", "fl",
    "govt", "hon", "hrsg", "ill", "illus", "impr", "inc", "jr", "ltd", "misc", "mr", "mrs", "ms",
    "no", "nos", "pp", "prof", "pt", "pts", "repr", "rev", "rt", "sec", "ser", "sr", "st", "ste", "tr",
    "trans", "univ", "vol", "vols", "éd",
})


def _keeps_point(value: str) -> bool:
    match = _LAST_WORD.search(value)
    if not match:
        return False  # "[1999?]." or "(pbk.)." : the point after a bracket is punctuation
    word = match.group(1)
    return len(word) == 1 or word.lower() in _ABBREVIATIONS


def _clean(value: str | None) -> str | None:
    """A MARC value without the ISBD punctuation that closes it.

    "Title /" -> "Title"; "London :" -> "London"; "1999." -> "1999". A point
    that belongs to the last word stays: "2nd ed.", "Cormen, Thomas H.".
    """
    if value is None:
        return None
    value = value.strip()
    while True:
        cleaned = _ISBD_TAIL.sub("", value)
        if cleaned.endswith(".") and not _keeps_point(cleaned):
            cleaned = cleaned[:-1]
        if cleaned == value:
            return value or None
        value = cleaned


def _sub(f: Field, codes: str, sep: str = " ") -> str | None:
    parts = [s.value.strip() for s in f.subfields if s.code in codes and s.value.strip()]
    return _clean(sep.join(parts)) if parts else None


def _first(record: Record, *tags: str) -> Field | None:
    for tag in tags:
        found = record.get_fields(tag)
        if found:
            return found[0]
    return None


def _limit(value: str | None, size: int, label: str, warnings: list[str]) -> str | None:
    if value is not None and len(value) > size:
        warnings.append(f"{label} was longer than {size} characters and was cut.")
        return value[:size]
    return value


_LANGUAGES = {
    "eng": "English", "fre": "French", "ger": "German", "spa": "Spanish", "ita": "Italian",
    "por": "Portuguese", "dut": "Dutch", "lat": "Latin", "grc": "Ancient Greek", "gre": "Greek",
    "rus": "Russian", "pol": "Polish", "cze": "Czech", "swe": "Swedish", "dan": "Danish",
    "nor": "Norwegian", "fin": "Finnish", "ice": "Icelandic", "heb": "Hebrew", "ara": "Arabic",
    "per": "Persian", "tur": "Turkish", "hin": "Hindi", "chi": "Chinese", "jpn": "Japanese",
    "kor": "Korean", "vie": "Vietnamese", "yid": "Yiddish", "wel": "Welsh", "gle": "Irish",
    "sgn": "Sign languages", "ase": "American Sign Language", "zxx": "No linguistic content",
    "mul": "Multiple languages", "und": "Undetermined",
}


def language_name(code: str | None) -> str | None:
    if not code:
        return None
    code = code.strip().lower()
    # "|||" (no attempt to code) and blanks are not a language. Older records
    # run several codes together in one 041 $a ("engfre"); the first is the
    # language of the text.
    if not re.fullmatch(r"(?:[a-z]{3})+", code):
        return None
    return _LANGUAGES.get(code[:3], code[:3])


def _years(record: Record, date_display: str | None) -> tuple[int | None, int | None]:
    f008 = _first(record, "008")
    if f008 is not None and len(f008.data) >= 15:
        date_type, d1, d2 = f008.data[6], f008.data[7:11], f008.data[11:15]
        if re.fullmatch(r"[0-9u]{4}", d1) and d1 != "uuuu":
            early = int(d1.replace("u", "0"))
            late = int(d1.replace("u", "9"))
            if date_type in "mikqcdu" and re.fullmatch(r"[0-9u]{4}", d2) and d2 not in ("uuuu", "9999"):
                late = int(d2.replace("u", "9"))
            elif date_type in "mikqcdu" and d2 in ("9999", "uuuu"):
                late = None if date_type in "cdu" else late
            if late is not None and late < early:
                late = early
            return early, late
    # "c1999", "[1999?]", "1999-2001": the first four-digit year.
    match = re.search(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)", date_display or "")
    if match:
        year = int(match.group(1))
        return year, year
    return None, None


def record_type_of(record: Record) -> str:
    leader = str(record.leader)
    kind, level = (leader[6], leader[7]) if len(leader) > 7 else ("a", "m")
    f008 = _first(record, "008")
    form = f008.data[23] if f008 is not None and len(f008.data) > 23 else " "
    f007 = _first(record, "007")
    if level in "sb":
        return "serial"
    if kind in "ij":
        return "audio"
    if kind == "g":
        return "video"
    if kind in "tdf":
        return "manuscript"
    if kind == "a":
        if form == "f" or (f007 is not None and f007.data[:1] == "f"):
            return "braille"
        if form == "d":
            return "large_print"
        return "book"
    return "other"


_RELATOR_CODES = {
    "aut": "author", "edt": "editor", "trl": "translator", "ill": "illustrator", "nrt": "narrator",
    "trc": "transcriber", "com": "compiler", "ctb": "contributor", "pbl": "publisher",
    # Provenance of the library's copy.
    "fmo": "former_owner", "dnr": "donor", "bsl": "bookseller", "bnd": "binder", "ins": "inscriber",
    "ann": "annotator", "ato": "autographer", "dte": "dedicatee",
}
_RELATOR_TERMS = {
    "author": "author", "editor": "editor", "translator": "translator", "illustrator": "illustrator",
    "narrator": "narrator", "transcriber": "transcriber", "compiler": "compiler",
    "contributor": "contributor", "publisher": "publisher", "joint author": "author",
    "former owner": "former_owner", "donor": "donor", "bookseller": "bookseller", "binder": "binder",
    "inscriber": "inscriber", "annotator": "annotator", "autographer": "autographer", "dedicatee": "dedicatee",
}
_ROLE_CODES = {v: k for k, v in _RELATOR_CODES.items()}


def relator_term(role: str) -> str:
    """The MARC relator term for a role: "former_owner" -> "former owner"."""
    return role.replace("_", " ")


def _lc_id(f: Field, kind: str) -> str | None:
    """An LC authority id from $0 ("http://id.loc.gov/authorities/names/n79005614",
    "(DLC)n  79005614") or None."""
    for value in f.get_subfields("0"):
        value = value.strip()
        if "id.loc.gov/authorities/" in value:
            return value.rstrip("/").rsplit("/", 1)[-1] or None
        if value.startswith("(DLC)"):
            return value[5:].replace(" ", "") or None
        if kind == "fast" and value.startswith("(OCoLC)fst"):
            return value[7:]
    return None


def _role(f: Field, default: str) -> str:
    for code in f.get_subfields("4"):
        role = _RELATOR_CODES.get(code.strip().lower().rstrip("."))
        if role:
            return role
    for term in f.get_subfields("e"):
        role = _RELATOR_TERMS.get(_clean(term.lower()) or "")
        if role:
            return role
    return default


_NAME_PARTS = {"personal": "aqbcd", "corporate": "abcdn", "meeting": "andc", "family": "abcd"}


def _name(f: Field, default_role: str) -> NameHeading | None:
    tag = f.tag[1:]
    if tag == "00":
        name_type = "family" if f.indicator1 == "3" else "personal"
    elif tag == "10":
        name_type = "corporate"
    else:
        name_type = "meeting"
    codes = _NAME_PARTS[name_type]
    parts = [s.value.strip() for s in f.subfields if s.code in codes and s.value.strip()]
    heading = _clean(" ".join(parts).replace(" ,", ","))
    if not heading:
        return None
    dates = _clean(" ".join(f.get_subfields("d"))) if name_type in ("personal", "family") else None
    return NameHeading(
        heading=heading[:500], name_type=name_type, dates=(dates or None) and dates[:100],
        lcnaf_id=_lc_id(f, "names"), role=_role(f, default_role),
    )


_SUBJECT_TYPES = {
    "600": "name", "610": "name", "611": "name", "630": "title", "648": "chronological",
    "650": "topical", "651": "geographic", "655": "genre_form",
}
_SUBJECT_MAIN = {"600": "abcdqt", "610": "abt", "611": "andct", "630": "ap", "648": "a", "650": "a", "651": "a", "655": "a"}
_VOCAB_BY_IND2 = {"0": "lcsh", "1": "lcsh", "2": "mesh", "4": "local"}
_VOCAB_BY_SOURCE = {"lcsh": "lcsh", "lcgft": "lcgft", "fast": "fast", "mesh": "mesh", "local": "local"}


def _subject(f: Field) -> SubjectHeading | None:
    main = _sub(f, _SUBJECT_MAIN[f.tag])
    if not main:
        return None
    subdivisions = [s.value.strip() for s in f.subfields if s.code in "vxyz" and s.value.strip()]
    heading = " -- ".join([main] + [_clean(s) or s for s in subdivisions])
    if f.indicator2 == "7":
        vocabulary = _VOCAB_BY_SOURCE.get((f.get_subfields("2") or [""])[0].strip().lower(), "other")
    else:
        vocabulary = _VOCAB_BY_IND2.get(f.indicator2, "other")
    return SubjectHeading(
        heading=heading[:1000], subject_type=_SUBJECT_TYPES[f.tag], vocabulary=vocabulary,
        authority_id=_lc_id(f, vocabulary),
    )


def _call_number(record: Record) -> str | None:
    for tag in ("050", "090", "099"):
        f = _first(record, tag)
        if f is not None:
            value = _sub(f, "ab")
            if value:
                return value
    f082 = _first(record, "082")
    return _sub(f082, "a") if f082 is not None else None


def _notes(record: Record) -> str | None:
    lines = []
    for tag in ("500", "504", "505", "520", "546"):
        for f in record.get_fields(tag):
            text = " ".join(s.value.strip() for s in f.subfields if s.code not in "68" and s.value.strip())
            if text:
                lines.append(text)
    return "\n".join(lines) or None


def _isbn(value: str | None) -> str | None:
    if not value:
        return None
    token = value.strip().split()[0] if value.strip() else ""
    cleaned = re.sub(r"[^0-9Xx]", "", token).upper()
    return cleaned or None


def _oclc(record: Record) -> str | None:
    for f in record.get_fields("035"):
        for value in f.get_subfields("a"):
            if value.startswith("(OCoLC)"):
                number = re.sub(r"^(ocm|ocn|on)", "", value[7:].strip())
                if number:
                    return number
    return None


def _imprint(record: Record) -> Field | None:
    for f in record.get_fields("264"):
        if f.indicator2 == "1":
            return f
    return _first(record, "260", "264")


def mapped_columns(record: Record, warnings: list[str] | None = None) -> dict:
    """The BibRecord column values this MARC record maps to."""
    warnings = warnings if warnings is not None else []
    f245 = _first(record, "245")
    title = _sub(f245, "anp") if f245 is not None else None
    imprint = _imprint(record)
    date_display = _sub(imprint, "c") if imprint is not None else None
    early, late = _years(record, date_display)
    f041 = _first(record, "041")
    f008 = _first(record, "008")
    language_code = (f041.get_subfields("a") or [None])[0] if f041 is not None else None
    if not language_code and f008 is not None and len(f008.data) >= 38:
        language_code = f008.data[35:38].strip() or None
    series = _first(record, "490", "830")
    f538 = record.get_fields("538")
    values = {
        "record_type": record_type_of(record),
        "title": title,
        "subtitle": _sub(f245, "b") if f245 is not None else None,
        "statement_of_responsibility": _sub(f245, "c") if f245 is not None else None,
        "edition": _sub(_first(record, "250"), "ab") if _first(record, "250") is not None else None,
        "place": _sub(imprint, "a", "; ") if imprint is not None else None,
        "publisher": _sub(imprint, "b", "; ") if imprint is not None else None,
        "date_display": date_display,
        "date_earliest": early,
        "date_latest": late,
        "extent": _sub(_first(record, "300"), "abce") if _first(record, "300") is not None else None,
        "series_statement": _sub(series, "av", "; ") if series is not None else None,
        "language": language_name(language_code),
        "isbn": _isbn((_first(record, "020").get_subfields("a") or [None])[0]) if _first(record, "020") is not None else None,
        "issn": _clean((_first(record, "022").get_subfields("a") or [None])[0]) if _first(record, "022") is not None else None,
        "lccn": ((_first(record, "010").get_subfields("a") or [""])[0].strip() or None) if _first(record, "010") is not None else None,
        "oclc_number": _oclc(record),
        "call_number": _call_number(record),
        "format_notes": "\n".join(filter(None, (_sub(f, "a") for f in f538))) or None,
        "notes": _notes(record),
    }
    sizes = {
        "title": 1000, "subtitle": 1000, "edition": 255, "place": 255, "publisher": 255, "date_display": 100,
        "extent": 500, "series_statement": 500, "language": 100, "isbn": 50, "issn": 20, "lccn": 50,
        "oclc_number": 50, "call_number": 100,
    }
    for column, size in sizes.items():
        values[column] = _limit(values[column], size, column.replace("_", " ").capitalize(), warnings)
    return values


def mapped_names(record: Record) -> list[NameHeading]:
    names = []
    for f in record.get_fields("100", "110", "111"):
        name = _name(f, "author")
        if name:
            names.append(name)
    for f in record.get_fields("700", "710", "711"):
        name = _name(f, "contributor")
        if name:
            names.append(name)
    return names


def mapped_subjects(record: Record) -> list[SubjectHeading]:
    subjects = []
    for f in record.get_fields(*_SUBJECT_TYPES):
        subject = _subject(f)
        if subject:
            subjects.append(subject)
    return subjects


# Copy notes: one MARC field each. 541, 561 and 583 carry privacy in the first
# indicator (0 private, 1 not private, blank no information).
COPY_NOTE_TAGS = {
    "acquisition": "541", "provenance": "561", "copy_identification": "562", "binding": "563", "action": "583",
}
_NOTE_TYPE_BY_TAG = {tag: kind for kind, tag in COPY_NOTE_TAGS.items()}
_PRIVACY_TAGS = ("541", "561", "583")
# $3 is kept as materials specified. $5 names the library whose copy the note
# is about: import keeps only this library's (marc_import), and export writes
# the library's own code. $6 and $8 tie a field to other fields, which a note
# in Madrona does not need.
_NOTE_CONTROL_CODES = "3568"


def note_text(subfields: list[list[str]]) -> str:
    """A copy note's text from its MARC subfields, as staff and readers see it."""
    return " ".join(v.strip() for c, v in subfields if c != "x" and v.strip())


def _copy_notes(record: Record) -> list[CopyNoteData]:
    from app.models.library import BIB_COPY_NOTE_PRIVATE_BY_DEFAULT

    notes = []
    for f in record.get_fields(*_NOTE_TYPE_BY_TAG):
        kind = _NOTE_TYPE_BY_TAG[f.tag]
        subs = [[s.code, s.value] for s in f.subfields if s.code not in _NOTE_CONTROL_CODES]
        ind1 = getattr(f, "indicator1", " ")
        if f.tag in _PRIVACY_TAGS and ind1 in ("0", "1"):
            private = ind1 == "0"
        else:
            private = kind in BIB_COPY_NOTE_PRIVATE_BY_DEFAULT
        # "Copy 2:" -> "Copy 2". Only the punctuation that joins $3 to the note.
        materials = " ".join(v.strip() for v in f.get_subfields("3") if v.strip()).rstrip(" /:;,=")
        materials = materials[:500] or None
        institution = next((v.strip() for v in f.get_subfields("5") if v.strip()), None)
        public = [[c, v] for c, v in subs if c != "x"]
        text = note_text(public)
        if text:
            notes.append(CopyNoteData(kind, text, materials, private, public, institution))
        # 583 $x is a "nonpublic note": it never goes where the action note's
        # public part may.
        hidden = [[c, v] for c, v in subs if c == "x" and v.strip()]
        if hidden:
            notes.append(CopyNoteData(kind, " ".join(v.strip() for _, v in hidden), materials, True, hidden,
                                      institution))
    return notes


def control_number(record: Record) -> tuple[str | None, str | None]:
    """The record's control number (001) and whose it is (003)."""
    f001, f003 = _first(record, "001"), _first(record, "003")
    number = (f001.data or "").strip() if f001 is not None else ""
    org = (f003.data or "").strip() if f003 is not None else ""
    return number or None, org or None


def _holdings(record: Record, warnings: list[str]) -> list[HoldingData]:
    """852 locations with their copies (852 $p, 876).

    MARC has no link from an 876 to its 852: embedded holdings are written
    as clusters, each 852 followed by its own fields. So when the 876s come
    between 852s, each 876 belongs to the 852 before it, which is how this
    library writes them (services/library_holdings.marc_holdings). When every
    876 comes after every 852, as in records sorted by tag, nothing says
    which location an 876 is at, and they go on the first.
    """
    holdings: list[HoldingData] = []
    copies: list[tuple[int, ItemData]] = []  # each 876, with the 852 before it
    clustered = False
    for f in record.fields:
        if f.tag == "852":
            clustered = clustered or bool(copies)
            call = _sub(f, "hi")
            holding = HoldingData(
                location_code=(f.get_subfields("b") or [None])[0],
                location_name=_clean((f.get_subfields("c") or [None])[0]),
                call_number=call[:100] if call else None,
                public_note=_sub(f, "z", "\n"),
                staff_note=_sub(f, "x", "\n"),
            )
            for barcode in f.get_subfields("p"):
                holding.items.append(
                    ItemData(barcode=barcode.strip()[:100] or None, copy_number=None, enumeration=None)
                )
            holdings.append(holding)
        elif f.tag == "876":
            barcode = (f.get_subfields("p") or [None])[0]
            copies.append((max(len(holdings) - 1, 0), ItemData(
                barcode=barcode.strip()[:100] if barcode and barcode.strip() else None,
                copy_number=((f.get_subfields("t") or [None])[0] or None),
                enumeration=_clean((f.get_subfields("3") or [None])[0]),
                temporary_location=_clean((f.get_subfields("l") or [None])[0]),
            )))
    if copies and not holdings:
        holdings.append(HoldingData(None, None, None, None, None))
    for index, item in copies:
        holdings[index if clustered else 0].items.append(item)
    if len(holdings) > 1 and copies and not clustered:
        warnings.append("The record has several 852 holdings; its 876 items were all put on the first.")
    return holdings


def to_library(record: Record) -> LibraryData:
    warnings: list[str] = []
    columns = mapped_columns(record, warnings)
    if not columns["title"]:
        warnings.append("The record has no title (245 $a).")
    return LibraryData(
        columns=columns,
        names=mapped_names(record),
        subjects=mapped_subjects(record),
        holdings=_holdings(record, warnings),
        marc_json=record.as_dict(),
        warnings=warnings,
        copy_notes=_copy_notes(record),
    )


# ============================================================================
# Library record -> MARC
# ============================================================================

_HOLDING_TAGS = ("852", "876")
_LEADER_BY_TYPE = {
    "book": ("a", "m"), "pamphlet": ("a", "m"), "braille": ("a", "m"), "large_print": ("a", "m"),
    "serial": ("a", "s"), "audio": ("i", "m"), "video": ("g", "m"), "manuscript": ("t", "m"), "other": ("p", "m"),
}
_FORM_BY_TYPE = {"braille": "f", "large_print": "d"}
_CODE_BY_LANGUAGE = {v.lower(): k for k, v in _LANGUAGES.items()}


def _record_from_json(marc_json: dict | None) -> Record | None:
    if not marc_json:
        return None
    import json

    try:
        return next(iter(pymarc.JSONReader(json.dumps(marc_json))))
    except Exception:  # noqa: BLE001 - a damaged copy is rebuilt from the columns
        return None


def _new_record(bib) -> Record:
    kind, level = _LEADER_BY_TYPE.get(bib.record_type or "book", ("a", "m"))
    record = Record(force_utf8=True)
    record.leader = Leader(f"00000n{kind}{level} a2200000 i 4500")
    return record


def _date_positions(bib) -> str:
    """008/06-14: date type and the two dates."""
    early, late = bib.date_earliest, bib.date_latest
    if early is not None and late is not None and late != early:
        return f"m{early:04d}{late:04d}"
    if early is not None:
        return f"s{early:04d}    "
    return "n        "


def _patch_008(record: Record, bib, *, dates: bool, form: bool, language: bool) -> None:
    """Rewrite only the 008 positions whose column changed; keep every other code."""
    f008 = _first(record, "008")
    data = list(f008.data.ljust(40))
    if dates:
        data[6:15] = list(_date_positions(bib))
    if form:
        data[23] = _FORM_BY_TYPE.get(bib.record_type or "", " ")
    if language:
        data[35:38] = list(_CODE_BY_LANGUAGE.get((bib.language or "").strip().lower(), "   "))
    f008.data = "".join(data)


def _field_008(bib, created: datetime | None) -> Field:
    when = (created or datetime.now(timezone.utc)).strftime("%y%m%d")
    dates = _date_positions(bib)
    form = _FORM_BY_TYPE.get(bib.record_type or "", " ")
    language = _CODE_BY_LANGUAGE.get((bib.language or "").strip().lower(), "   ")
    data = (when + dates + "xx " + "|" * 5 + form + "|" * 11 + language + " d")[:40]
    return Field(tag="008", data=data.ljust(40))


def _sf(*pairs) -> list[Subfield]:
    return [Subfield(code, value) for code, value in pairs if value]


def _with_tail(value: str, tail: str) -> str:
    return value if value.endswith((".", "?", "!", "-", ")", "]")) else value + tail


def _regenerated(bib, column: str) -> list[Field]:
    """MARC fields for one column, written from Madrona's value."""
    v = getattr(bib, column, None)
    if column == "title":
        if not v:
            return []
        subs = [("a", v + (" :" if bib.subtitle else (" /" if bib.statement_of_responsibility else "")))]
        if bib.subtitle:
            subs.append(("b", bib.subtitle + (" /" if bib.statement_of_responsibility else "")))
        if bib.statement_of_responsibility:
            subs.append(("c", _with_tail(bib.statement_of_responsibility, ".")))
        return [Field(tag="245", indicators=["0", "0"], subfields=_sf(*subs))]
    if not v:
        return []
    simple = {
        "edition": ("250", "a"), "extent": ("300", "a"), "series_statement": ("490", "a"),
        "issn": ("022", "a"), "lccn": ("010", "a"), "isbn": ("020", "a"), "call_number": ("090", "a"),
    }
    if column in simple:
        tag, code = simple[column]
        ind = ["0", " "] if tag == "490" else [" ", " "]
        return [Field(tag=tag, indicators=ind, subfields=[Subfield(code, str(v))])]
    if column == "oclc_number":
        return [Field(tag="035", indicators=[" ", " "], subfields=[Subfield("a", f"(OCoLC){v}")])]
    if column == "notes":
        return [Field(tag="500", indicators=[" ", " "], subfields=[Subfield("a", line)]) for line in str(v).splitlines() if line.strip()]
    if column == "format_notes":
        return [Field(tag="538", indicators=[" ", " "], subfields=[Subfield("a", line)]) for line in str(v).splitlines() if line.strip()]
    return []


# Which MARC tags each column is read from, so a changed value replaces them.
_COLUMN_TAGS = {
    "title": ("245",), "edition": ("250",), "extent": ("300",), "series_statement": ("490", "830"),
    "isbn": ("020",), "issn": ("022",), "lccn": ("010",), "call_number": ("050", "090", "099", "082"),
    "notes": ("500", "504", "505", "520", "546"), "format_notes": ("538",),
}
# Every column read from the description. A change to any of them is a change
# to the record (040 $d).
_BIBLIOGRAPHIC_COLUMNS = (
    "record_type", "title", "subtitle", "statement_of_responsibility", "edition", "place", "publisher",
    "date_display", "date_earliest", "date_latest", "extent", "series_statement", "language", "isbn", "issn",
    "lccn", "oclc_number", "call_number", "format_notes", "notes",
)
# Columns read from shared fields: 245 carries title, subtitle and responsibility;
# 264/260 carries place, publisher and date.
_GROUPS = {
    "title": ("title", "subtitle", "statement_of_responsibility"),
    "imprint": ("place", "publisher", "date_display"),
}


def _replace(record: Record, tags: tuple[str, ...], fields: list[Field], only=None) -> None:
    for f in list(record.get_fields(*tags)):
        if only is None or only(f):
            record.remove_field(f)
    for f in fields:
        record.add_ordered_field(f)


def _replace_clusters(record: Record, tags: tuple[str, ...], fields: list[Field]) -> None:
    """Like _replace, but the fields stay in the order given, together, where
    the first belongs: each 852 followed by its own 876s, the clusters MARC
    has for holdings in a bibliographic record. Sorting them by tag would put
    every 876 after every 852, and lose which location each copy is at.
    MARC 21 orders the directory only by a tag's first character, so 852,
    876, 852 is a valid order."""
    for f in list(record.get_fields(*tags)):
        record.remove_field(f)
    if fields:
        at = next((i for i, f in enumerate(record.fields) if f.tag > fields[0].tag), len(record.fields))
        record.fields[at:at] = fields


def _imprint_fields(bib) -> list[Field]:
    if not (bib.place or bib.publisher or bib.date_display):
        return []
    subs = []
    if bib.place:
        subs.append(("a", bib.place + (" :" if bib.publisher else ",")))
    if bib.publisher:
        subs.append(("b", bib.publisher + ("," if bib.date_display else "")))
    if bib.date_display:
        subs.append(("c", _with_tail(bib.date_display, ".")))
    return [Field(tag="264", indicators=[" ", "1"], subfields=_sf(*subs))]


def _name_field(name, role: str, main: bool) -> Field:
    base = {"personal": "00", "family": "00", "corporate": "10", "meeting": "11"}[name.name_type]
    tag = ("1" if main else "7") + base
    ind1 = "3" if name.name_type == "family" else ("1" if name.name_type == "personal" else "2")
    heading = name.heading
    subs = [Subfield("a", heading + ("," if role else ""))]
    if role:
        subs.append(Subfield("e", relator_term(role) + "."))
        code = _ROLE_CODES.get(role)
        if code:
            subs.append(Subfield("4", code))
    if name.lcnaf_id:
        subs.append(Subfield("0", f"http://id.loc.gov/authorities/names/{name.lcnaf_id}"))
    return Field(tag=tag, indicators=[ind1, " "], subfields=subs)


_TAG_BY_SUBJECT_TYPE = {"topical": "650", "geographic": "651", "genre_form": "655", "chronological": "648", "name": "600", "title": "630"}
_IND2_BY_VOCAB = {"lcsh": "0", "mesh": "2", "local": "4"}


def _subject_field(subject) -> Field:
    tag = _TAG_BY_SUBJECT_TYPE.get(subject.subject_type, "650")
    parts = [p.strip() for p in subject.heading.split("--") if p.strip()]
    subs = [Subfield("a", parts[0])]
    # A heading stored as text no longer says which subdivision was a form ($v),
    # period ($y) or place ($z), so each is written as a general subdivision.
    for part in parts[1:]:
        subs.append(Subfield("x", part))
    ind2 = _IND2_BY_VOCAB.get(subject.vocabulary, "7")
    if ind2 == "7":
        subs.append(Subfield("2", subject.vocabulary))
    if subject.authority_id and subject.vocabulary in ("lcsh", "lcgft"):
        scheme = "subjects" if subject.vocabulary == "lcsh" else "genreForms"
        subs.append(Subfield("0", f"http://id.loc.gov/authorities/{scheme}/{subject.authority_id}"))
    ind1 = "1" if tag == "600" else ("2" if tag == "610" else ("0" if tag == "630" else " "))
    return Field(tag=tag, indicators=[ind1, ind2], subfields=subs)


def _holding_fields(holdings, org_code: str | None) -> list[Field]:
    fields = []
    for h in holdings:
        # $a: the library that holds it. Without a code there is nothing to
        # put there that a union catalog could use.
        subs = [Subfield("a", org_code)] if org_code else []
        if h.location_code:
            subs.append(Subfield("b", h.location_code))
        if h.location_name:
            subs.append(Subfield("c", h.location_name))
        if h.call_number:
            subs.append(Subfield("h", h.call_number))
        if h.public_note:
            subs.append(Subfield("z", h.public_note))
        if h.staff_note:
            subs.append(Subfield("x", h.staff_note))
        if not subs:
            subs.append(Subfield("b", "unknown"))
        fields.append(Field(tag="852", indicators=[" ", " "], subfields=subs))
        for item in h.items:
            item_subs = _sf(
                ("p", item.barcode), ("t", item.copy_number), ("3", item.enumeration), ("l", item.temporary_location),
            )
            if item_subs:
                fields.append(Field(tag="876", indicators=[" ", " "], subfields=item_subs))
    return fields


def _copy_note_field(note, org_code: str | None) -> Field | None:
    tag = COPY_NOTE_TAGS.get(note.note_type)
    if tag is None or not (note.text or "").strip():
        return None
    ind1 = ("0" if note.is_private else "1") if tag in _PRIVACY_TAGS else " "
    stored = [list(p) for p in (note.marc_subfields or []) if isinstance(p, (list, tuple)) and len(p) == 2]
    # Unedited since import: written exactly as it came in. Edited: as $a.
    if stored and (note_text(stored) or " ".join(v.strip() for _, v in stored)) == note.text.strip():
        subs = [Subfield(c, v) for c, v in stored]
    else:
        subs = [Subfield("a", note.text.strip())]
    if note.materials_specified:
        subs.insert(0, Subfield("3", note.materials_specified))
    if org_code:
        # $5: whose copy the note is about, so a union catalog that merges
        # records from several libraries keeps it with this one's.
        subs.append(Subfield("5", org_code))
    return Field(tag=tag, indicators=[ind1, " "], subfields=subs)


def same_code(a: str | None, b: str | None) -> bool:
    """Whether two MARC organization codes name the same organization. The
    MARC Code List ignores case and hyphens in telling codes apart."""
    def key(code: str | None) -> str:
        return (code or "").strip().casefold().replace("-", "")
    return bool(key(a)) and key(a) == key(b)


# Systems whose control number Madrona keeps in a column of its own: OCLC's
# goes out in 035 (oclc_number), the Library of Congress's in 010 (lccn).
_CONTROL_NUMBER_COLUMNS = {"OCoLC": "oclc_number", "DLC": "lccn"}


def _control_number_fields(record: Record, bib, org_code: str, hidden) -> None:
    """001 and 003 name this library's record; the number the record had
    before, from another system, moves to 035 as "(code)number".

    A number with no 003 cannot say whose it is, so it is not carried: a
    bare number in 035 would let a union catalog merge it with any other
    system's record that has the same number. A number with this library's
    own code was given out for a record here, so it does not move either:
    it is this record's (or a record's that no longer exists). An OCLC or
    Library of Congress number moves only when the record's own column for
    it is empty: what staff keep there is what goes out (and a hidden column
    stays hidden)."""
    own = str(bib.bib_record_id)
    old, old_org = control_number(record)
    old, old_org = old or "", old_org or ""
    for system, column in _CONTROL_NUMBER_COLUMNS.items():
        if same_code(old_org, system) and (getattr(bib, column, None) or column in hidden):
            old = ""
    if old and old_org and not same_code(old_org, org_code):
        value = f"({old_org}){old}"
        if value not in (v for f in record.get_fields("035") for v in f.get_subfields("a")):
            record.add_ordered_field(Field(tag="035", indicators=[" ", " "], subfields=[Subfield("a", value)]))
    _replace(record, ("001",), [Field(tag="001", data=own)])
    _replace(record, ("003",), [Field(tag="003", data=org_code)])


def _cataloging_source(record: Record, org_code: str, *, created_here: bool, edited: bool) -> None:
    """040: a record made here was created and transcribed by this library
    ($a, $c); one that came from elsewhere and was changed here gains this
    library as a modifying agency ($d), unless it is already the last agency
    named. A record that came with no 040 is left without one: who created
    it is not known, and $a and $c would have to say."""
    if created_here:
        _replace(record, ("040",), [Field(tag="040", indicators=[" ", " "],
                                          subfields=[Subfield("a", org_code), Subfield("c", org_code)])])
        return
    f040 = _first(record, "040")
    if not edited or f040 is None:
        return
    agencies = [s.value for s in f040.subfields if s.code in "acd"]
    if not agencies or not same_code(agencies[-1], org_code):
        f040.add_subfield("d", org_code)


def to_marc(bib, names: list, subjects: list, holdings: list, *, copy_notes: list, org_code: str | None,
            hidden: set[str] | frozenset = frozenset()) -> Record:
    """A MARC record for a library record.

    ``names`` are (name, role) pairs in record order; ``subjects`` are subject
    headings; ``holdings`` are HoldingData with their items; ``copy_notes``
    are the notes about the library's copy to write (the caller leaves out
    the ones its reader may not see). ``org_code`` is the library's MARC
    organization code, or None: with one, the record names the library as
    the holder of its copies (852 $a, $5), the owner of its number (001,
    003) and an agency that made or changed it (040). ``hidden`` names the
    columns the caller may not read: those are left out, and so are the MARC
    fields they came from, so an exported file never carries a value the
    staff screen would hide.
    """
    original = _record_from_json(bib.marc_json)
    record = original or _new_record(bib)
    derived = mapped_columns(original) if original is not None else {}

    def edited(column: str) -> bool:
        return original is None or (getattr(bib, column, None) or None) != (derived.get(column) or None)

    def changed(column: str) -> bool:
        return column in hidden or edited(column)

    # Leader type and 008 follow the record type when it changed, or there was no record.
    if original is None or changed("record_type"):
        kind, level = _LEADER_BY_TYPE.get(bib.record_type or "book", ("a", "m"))
        leader = str(record.leader)
        record.leader = Leader(leader[:6] + kind + level + leader[8:])
    if original is None or _first(record, "008") is None:
        _replace(record, ("008",), [_field_008(bib, getattr(bib, "created_at", None))])
    else:
        _patch_008(
            record, bib,
            dates=changed("date_earliest") or changed("date_latest"),
            form=changed("record_type"),
            language=changed("language"),
        )
    if original is not None and changed("language"):
        _replace(record, ("041",), [])

    if any(changed(c) for c in _GROUPS["title"]):
        _replace(record, ("245",), [] if "title" in hidden else _regenerated(bib, "title"))
    if any(changed(c) for c in _GROUPS["imprint"]):
        _replace(record, ("264", "260"), [] if hidden & set(_GROUPS["imprint"]) else _imprint_fields(bib))

    for column, tags in _COLUMN_TAGS.items():
        if column == "title":
            continue
        if changed(column):
            _replace(record, tags, [] if column in hidden else _regenerated(bib, column))
    if changed("oclc_number"):
        _replace(record, ("035",), [] if "oclc_number" in hidden else _regenerated(bib, "oclc_number"),
                 only=lambda f: any(v.startswith("(OCoLC)") for v in f.get_subfields("a")))

    # Names and subjects: written out as they came in unless the record's list changed.
    current_names = [(n.heading, r) for n, r in names]
    original_names = [(n.heading, n.role) for n in mapped_names(original)] if original is not None else None
    names_edited = current_names != original_names
    if names_edited:
        _replace(record, ("100", "110", "111", "700", "710", "711"), [
            _name_field(n, r, main=(i == 0 and r == "author")) for i, (n, r) in enumerate(names)
        ])
    current_subjects = [s.heading for s in subjects]
    original_subjects = [s.heading for s in mapped_subjects(original)] if original is not None else None
    subjects_edited = current_subjects != original_subjects
    if subjects_edited:
        _replace(record, tuple(_SUBJECT_TYPES), [_subject_field(s) for s in subjects])

    # Holdings and copy notes live in Madrona: always written from its data.
    _replace_clusters(record, _HOLDING_TAGS, _holding_fields(holdings, org_code))
    _replace(record, tuple(_NOTE_TYPE_BY_TAG),
             [f for f in (_copy_note_field(n, org_code) for n in copy_notes) if f is not None])

    if org_code:
        _control_number_fields(record, bib, org_code, hidden)
        # A change to the description counts; holdings and notes about the
        # library's copies do not (MARC: adding holdings is not modifying).
        _cataloging_source(
            record, org_code, created_here=original is None,
            edited=names_edited or subjects_edited or any(edited(c) for c in _BIBLIOGRAPHIC_COLUMNS),
        )
    elif _first(record, "001") is None:
        record.add_ordered_field(Field(tag="001", data=str(bib.bib_record_id)))
    updated = getattr(bib, "updated_at", None) or datetime.now(timezone.utc)
    _replace(record, ("005",), [Field(tag="005", data=updated.strftime("%Y%m%d%H%M%S.0"))])
    leader = str(record.leader)
    record.leader = Leader(leader[:9] + "a" + leader[10:])  # written as UTF-8
    return record


def write_marc(records: list[Record]) -> bytes:
    """Binary MARC 21. A record over the format's 99,999-byte limit, or with a
    field over its 9,999-byte limit, is refused: pymarc would write either
    one with a broken directory, silently."""
    out = io.BytesIO()
    for record in records:
        title = (record["245"]["a"] if record["245"] else "") or "a record"
        for f in record.fields:
            if not f.is_control_field() and len(f.as_marc(encoding="utf-8")) > 9999:
                raise MARCError(
                    f"{title} has a {f.tag} field longer than binary MARC allows. Export it as MARCXML."
                )
        data = record.as_marc()
        if len(data) > 99999:
            raise MARCError(f"{title} is longer than binary MARC allows. Export it as MARCXML.")
        out.write(data)
    return out.getvalue()


def write_marcxml(records: list[Record]) -> bytes:
    from xml.etree import ElementTree as ET

    from pymarc.marcxml import record_to_xml_node

    collection = ET.Element("collection", {"xmlns": "http://www.loc.gov/MARC21/slim"})
    for record in records:
        collection.append(record_to_xml_node(record, namespace=False))
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(collection, encoding="utf-8")
