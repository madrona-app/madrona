"""
Library seeder: a small public library, with a special collection, in use.

What it makes:
    - shelving locations under one building, material and loan types,
      patron categories;
    - fines (none for children's loans), loan policies, and the circulation
      rules that choose between them;
    - about forty public-domain titles, described from their first editions
      and imported as MARC 21 through the same importer staff use, so names
      and subjects become authorities and every copy gets a barcode;
    - patrons in each category, one of them blocked and one expired;
    - loans made at the desk on earlier days, so some are due soon and some
      are overdue; a late return with its fine; a queue of holds, and a copy
      waiting on the hold shelf.

Patrons are given no email addresses, so the notices the scheduled jobs make
for them are letters to print, and nothing is ever sent to anyone. No patron
has a PIN either: staff set one from the patron's page to show the public
catalog's account. The public catalog itself stays off, as it is for every
library until staff turn it on.

Idempotent: a library that already has records, patrons, loan policies or
circulation rules is left alone, and so is an organization without the
Library app.
Dates are counted back from today, so the same data looks current whenever
it is seeded.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from pymarc import Field, Leader, Record, Subfield
from sqlalchemy.orm import Session

from app.models import (
    BibHolding,
    BibItem,
    BibRecord,
    LibraryCirculationRule,
    LibraryFinePolicy,
    LibraryLoan,
    LibraryLoanPolicy,
    LibraryLoanType,
    LibraryMaterialType,
    LibraryPatron,
    LibraryPatronBlock,
    LibraryPatronCategory,
    LibrarySettings,
    ShelvingLocation,
)

logger = logging.getLogger(__name__)

# ============================================================================
# The collection
# ============================================================================

# (code, name, parent code)
_LOCATIONS = [
    ("MAIN", "Main Library", None),
    ("ADULT", "Adult fiction", "MAIN"),
    ("CHILD", "Children's room", "MAIN"),
    ("NONFIC", "Nonfiction", "MAIN"),
    ("REF", "Reference", "MAIN"),
    ("PER", "Periodicals", "MAIN"),
    ("SPEC", "Special collections", "MAIN"),
]

_MATERIAL_TYPES = [("BOOK", "Book"), ("PER", "Periodical")]

# Loan types say how a copy may circulate.
_LOAN_TYPES = [
    ("STD", "Standard"),
    ("SHORT", "Short loan"),
    ("NFL", "Not for loan"),
    ("RR", "Reading room only"),
]

# (code, name, registration months, most holds at once)
_CATEGORIES = [
    ("ADULT", "Adult", 36, 20),
    ("CHILD", "Child", 36, 10),
    ("RES", "Researcher", 12, 5),
    ("STAFF", "Staff", None, None),
]

# Where each kind of copy is shelved, how it circulates, and what it costs to
# replace: location code -> (material type, loan type, replacement cost).
_SHELVING = {
    "ADULT": ("BOOK", "STD", Decimal("25.00")),
    "CHILD": ("BOOK", "STD", Decimal("15.00")),
    "NONFIC": ("BOOK", "STD", Decimal("30.00")),
    "REF": ("BOOK", "NFL", Decimal("60.00")),
    "PER": ("PER", "SHORT", Decimal("8.00")),
    "SPEC": ("BOOK", "RR", None),
}


@dataclass
class _Title:
    """One title: its first edition, and the copies the library has of it."""

    author: list[tuple[str, str]]  # 100 subfields
    title: str
    place: str
    publisher: str
    year: str
    country: str  # MARC country code, for the 008
    shelves: list[tuple[str, str, int]]  # (location code, call number, copies)
    subtitle: str | None = None
    responsibility: str | None = None
    subjects: list[tuple[str, list[tuple[str, str]]]] = field(default_factory=list)
    added: list[list[tuple[str, str]]] = field(default_factory=list)  # 700s
    literary_form: str = "1"  # 008/33: 1 fiction, 0 not, p poetry, e essays
    juvenile: bool = False
    serial: bool = False
    provenance: str | None = None  # a 561 note about the special-collections copy
    anonymous: bool = False  # the title page names no author


def _statement(t: _Title) -> str | None:
    """245 $c: the title page's own words, or "by" and the author's name in
    direct order; nothing for a book published anonymously."""
    if t.responsibility or t.anonymous or not t.author:
        return t.responsibility
    surname, _, given = t.author[0][1].rstrip(",").partition(", ")
    return f"by {given} {surname}"


def _p(name: str, dates: str, fuller: str | None = None) -> list[tuple[str, str]]:
    """A personal name heading, as LC writes it."""
    subs = [("a", name + ("" if fuller else ","))]
    if fuller:
        subs.append(("q", f"({fuller}),"))
    subs += [("d", dates + ","), ("e", "author.")]
    return subs


def _s(tag: str, *parts: tuple[str, str]) -> tuple[str, list[tuple[str, str]]]:
    return (tag, list(parts))


def _fic(surname: str) -> tuple[str, str, int]:
    return ("ADULT", f"FIC {surname.upper()}", 1)


def _j(surname: str) -> tuple[str, str, int]:
    return ("CHILD", f"J FIC {surname.upper()}", 1)


_TITLES: list[_Title] = [
    # Adult fiction
    _Title(_p("Melville, Herman", "1819-1891"), "Moby-Dick, or, The whale", "New York", "Harper & Brothers", "1851",
           "nyu", [("ADULT", "FIC MELVILLE", 2)],
           subjects=[_s("650", ("a", "Whaling"), ("v", "Fiction.")),
                     _s("650", ("a", "Ship captains"), ("v", "Fiction.")),
                     _s("655", ("a", "Sea stories."))]),
    _Title(_p("Austen, Jane", "1775-1817"), "Pride and prejudice", "London", "T. Egerton", "1813", "enk",
           [("ADULT", "FIC AUSTEN", 2)], responsibility="by the author of “Sense and sensibility”",
           subjects=[_s("650", ("a", "Courtship"), ("v", "Fiction.")),
                     _s("650", ("a", "Sisters"), ("v", "Fiction.")),
                     _s("655", ("a", "Domestic fiction."))]),
    _Title(_p("Alcott, Louisa May", "1832-1888"), "Little women", "Boston", "Roberts Brothers", "1868", "mau",
           [_fic("Alcott")], responsibility="by Louisa M. Alcott",
           subjects=[_s("650", ("a", "Sisters"), ("v", "Fiction.")),
                     _s("650", ("a", "Families"), ("v", "Fiction."))]),
    _Title(_p("Twain, Mark", "1835-1910"), "Adventures of Huckleberry Finn", "New York", "Charles L. Webster",
           "1885", "nyu", [_fic("Twain")],
           subjects=[_s("651", ("a", "Mississippi River"), ("v", "Fiction.")),
                     _s("650", ("a", "Runaway children"), ("v", "Fiction."))]),
    _Title(_p("Shelley, Mary Wollstonecraft", "1797-1851"), "Frankenstein, or, The modern Prometheus", "London",
           "Lackington, Hughes, Harding, Mavor & Jones", "1818", "enk", [_fic("Shelley")], anonymous=True,
           subjects=[_s("650", ("a", "Scientists"), ("v", "Fiction.")),
                     _s("655", ("a", "Horror fiction."))]),
    _Title(_p("Dickens, Charles", "1812-1870"), "Great expectations", "London", "Chapman and Hall", "1861", "enk",
           [_fic("Dickens")],
           subjects=[_s("650", ("a", "Orphans"), ("v", "Fiction."))]),
    _Title(_p("Dickens, Charles", "1812-1870"), "A Christmas carol", "London", "Chapman & Hall", "1843", "enk",
           [_fic("Dickens")], subtitle="in prose : being a ghost story of Christmas",
           subjects=[_s("655", ("a", "Christmas stories."))]),
    _Title(_p("Brontë, Charlotte", "1816-1855"), "Jane Eyre", "London", "Smith, Elder", "1847", "enk",
           [_fic("Bronte")], subtitle="an autobiography", responsibility="edited by Currer Bell",
           subjects=[_s("650", ("a", "Governesses"), ("v", "Fiction."))]),
    _Title(_p("Brontë, Emily", "1818-1848"), "Wuthering Heights", "London", "Thomas Cautley Newby", "1847", "enk",
           [_fic("Bronte")], responsibility="by Ellis Bell",
           subjects=[_s("651", ("a", "Yorkshire (England)"), ("v", "Fiction."))]),
    _Title(_p("Hawthorne, Nathaniel", "1804-1864"), "The scarlet letter", "Boston", "Ticknor, Reed, and Fields",
           "1850", "mau", [_fic("Hawthorne")], subtitle="a romance",
           subjects=[_s("650", ("a", "Puritans"), ("v", "Fiction."))]),
    _Title(_p("Stoker, Bram", "1847-1912"), "Dracula", "Westminster", "Archibald Constable", "1897", "enk",
           [_fic("Stoker")],
           subjects=[_s("650", ("a", "Vampires"), ("v", "Fiction.")),
                     _s("655", ("a", "Horror fiction."))]),
    _Title(_p("Wells, H. G.", "1866-1946", "Herbert George"), "The time machine", "London", "William Heinemann",
           "1895", "enk", [_fic("Wells")], subtitle="an invention", responsibility="by H.G. Wells",
           subjects=[_s("650", ("a", "Time travel"), ("v", "Fiction.")),
                     _s("655", ("a", "Science fiction."))]),
    _Title(_p("Doyle, Arthur Conan", "1859-1930"), "The adventures of Sherlock Holmes", "London", "George Newnes",
           "1892", "enk", [_fic("Doyle")], responsibility="by A. Conan Doyle",
           subjects=[_s("650", ("a", "Private investigators"), ("z", "England"), ("v", "Fiction.")),
                     _s("655", ("a", "Detective and mystery stories."))]),
    _Title(_p("Wharton, Edith", "1862-1937"), "The house of mirth", "New York", "Charles Scribner's Sons", "1905",
           "nyu", [_fic("Wharton")],
           subjects=[_s("650", ("a", "Upper class"), ("v", "Fiction."))]),
    _Title(_p("Fitzgerald, F. Scott", "1896-1940", "Francis Scott"), "The great Gatsby", "New York",
           "Charles Scribner's Sons", "1925", "nyu", [("ADULT", "FIC FITZGERALD", 2)],
           responsibility="by F. Scott Fitzgerald",
           subjects=[_s("650", ("a", "Rich people"), ("v", "Fiction.")),
                     _s("651", ("a", "Long Island (N.Y.)"), ("v", "Fiction."))]),
    _Title(_p("Cather, Willa", "1873-1947"), "My Ántonia", "Boston", "Houghton Mifflin", "1918", "mau",
           [_fic("Cather")], responsibility="by Willa Sibert Cather",
           subjects=[_s("651", ("a", "Nebraska"), ("v", "Fiction.")),
                     _s("650", ("a", "Frontier and pioneer life"), ("v", "Fiction."))]),
    _Title(_p("Chopin, Kate", "1850-1904"), "The awakening", "Chicago", "Herbert S. Stone", "1899", "ilu",
           [_fic("Chopin")],
           subjects=[_s("651", ("a", "New Orleans (La.)"), ("v", "Fiction."))]),
    _Title(_p("Crane, Stephen", "1871-1900"), "The red badge of courage", "New York", "D. Appleton", "1895", "nyu",
           [_fic("Crane")], subtitle="an episode of the American Civil War",
           subjects=[_s("651", ("a", "United States"), ("x", "History"), ("y", "Civil War, 1861-1865"),
                        ("v", "Fiction."))]),
    _Title(_p("London, Jack", "1876-1916"), "The call of the wild", "New York", "Macmillan", "1903", "nyu",
           [_fic("London")],
           subjects=[_s("650", ("a", "Sled dogs"), ("v", "Fiction."))]),
    _Title(_p("Stowe, Harriet Beecher", "1811-1896"), "Uncle Tom's cabin", "Boston", "John P. Jewett", "1852",
           "mau", [_fic("Stowe")], subtitle="or, Life among the lowly",
           subjects=[_s("650", ("a", "Slavery"), ("v", "Fiction."))]),
    # Children's room
    _Title(_p("Carroll, Lewis", "1832-1898"), "Alice's adventures in wonderland", "London", "Macmillan", "1865",
           "enk", [_j("Carroll")], juvenile=True,
           subjects=[_s("655", ("a", "Fantasy fiction."))]),
    _Title(_p("Stevenson, Robert Louis", "1850-1894"), "Treasure Island", "London", "Cassell", "1883", "enk",
           [_j("Stevenson")], juvenile=True,
           subjects=[_s("650", ("a", "Pirates"), ("v", "Juvenile fiction.")),
                     _s("650", ("a", "Buried treasure"), ("v", "Juvenile fiction."))]),
    _Title(_p("Baum, L. Frank", "1856-1919", "Lyman Frank"), "The wonderful Wizard of Oz", "Chicago",
           "George M. Hill", "1900", "ilu", [_j("Baum")], juvenile=True, responsibility="by L. Frank Baum",
           subjects=[_s("651", ("a", "Oz (Imaginary place)"), ("v", "Juvenile fiction."))]),
    _Title(_p("Montgomery, L. M.", "1874-1942", "Lucy Maud"), "Anne of Green Gables", "Boston", "L.C. Page",
           "1908", "mau", [_j("Montgomery")], juvenile=True, responsibility="by L.M. Montgomery",
           subjects=[_s("650", ("a", "Orphans"), ("v", "Juvenile fiction.")),
                     _s("651", ("a", "Prince Edward Island"), ("v", "Juvenile fiction."))]),
    _Title(_p("Burnett, Frances Hodgson", "1849-1924"), "The secret garden", "New York", "Frederick A. Stokes",
           "1911", "nyu", [_j("Burnett")], juvenile=True,
           subjects=[_s("650", ("a", "Gardens"), ("v", "Juvenile fiction."))]),
    _Title(_p("Grahame, Kenneth", "1859-1932"), "The wind in the willows", "London", "Methuen", "1908", "enk",
           [_j("Grahame")], juvenile=True,
           subjects=[_s("650", ("a", "Animals"), ("v", "Juvenile fiction."))]),
    _Title(_p("Kipling, Rudyard", "1865-1936"), "The jungle book", "London", "Macmillan", "1894", "enk",
           [_j("Kipling")], juvenile=True,
           subjects=[_s("650", ("a", "Jungles"), ("v", "Juvenile fiction."))]),
    _Title(_p("Twain, Mark", "1835-1910"), "The adventures of Tom Sawyer", "Hartford", "American Publishing Company",
           "1876", "ctu", [_j("Twain")], juvenile=True,
           subjects=[_s("651", ("a", "Mississippi River"), ("v", "Juvenile fiction."))]),
    # Nonfiction
    _Title(_p("Thoreau, Henry David", "1817-1862"), "Walden, or, Life in the woods", "Boston", "Ticknor and Fields",
           "1854", "mau", [("NONFIC", "818.303 THO", 1)], literary_form="e", responsibility="by Henry D. Thoreau",
           subjects=[_s("650", ("a", "Natural history"), ("z", "Massachusetts.")),
                     _s("650", ("a", "Solitude.")),
                     _s("651", ("a", "Walden Woods (Mass.)"))]),
    _Title(_p("Douglass, Frederick", "1818-1895"),
           "Narrative of the life of Frederick Douglass, an American slave", "Boston", "Anti-Slavery Office", "1845",
           "mau", [("NONFIC", "326.092 DOU", 1)], responsibility="written by himself", literary_form="0",
           subjects=[_s("600", ("a", "Douglass, Frederick,"), ("d", "1818-1895.")),
                     _s("650", ("a", "Abolitionists"), ("z", "United States"), ("v", "Biography."))]),
    _Title(_p("Darwin, Charles", "1809-1882"), "On the origin of species by means of natural selection", "London",
           "John Murray", "1859", "enk", [("NONFIC", "576.82 DAR", 1), ("SPEC", "QH365 .O2 1859", 1)],
           subtitle="or, The preservation of favoured races in the struggle for life", literary_form="0",
           responsibility="by Charles Darwin",
           subjects=[_s("650", ("a", "Evolution (Biology)")), _s("650", ("a", "Natural selection."))],
           provenance="Gift of the Friends of the Library, 1962. Bookplate of a previous owner on the front "
                      "pastedown."),
    _Title(_p("Washington, Booker T.", "1856-1915"), "Up from slavery", "New York", "Doubleday, Page", "1901",
           "nyu", [("NONFIC", "370.92 WAS", 1)], subtitle="an autobiography", literary_form="0",
           responsibility="by Booker T. Washington",
           subjects=[_s("600", ("a", "Washington, Booker T.,"), ("d", "1856-1915.")),
                     _s("650", ("a", "African American educators"), ("v", "Biography."))]),
    _Title(_p("Du Bois, W. E. B.", "1868-1963", "William Edward Burghardt"), "The souls of black folk", "Chicago",
           "A.C. McClurg", "1903", "ilu", [("NONFIC", "305.896 DUB", 1)], subtitle="essays and sketches",
           literary_form="e", responsibility="by W.E. Burghardt Du Bois",
           subjects=[_s("650", ("a", "African Americans"), ("x", "Social conditions."))]),
    _Title(_p("Muir, John", "1838-1914"), "My first summer in the Sierra", "Boston", "Houghton Mifflin", "1911",
           "mau", [("NONFIC", "917.944 MUI", 1)], literary_form="0",
           subjects=[_s("651", ("a", "Sierra Nevada (Calif. and Nev.)"), ("x", "Description and travel."))]),
    _Title(_p("Emerson, Ralph Waldo", "1803-1882"), "Nature", "Boston", "James Munroe", "1836", "mau",
           [("NONFIC", "814.3 EME", 1)], literary_form="e", anonymous=True,
           subjects=[_s("650", ("a", "Nature."))]),
    _Title(_p("Whitman, Walt", "1819-1892"), "Leaves of grass", "Brooklyn, New York", "[publisher not identified]",
           "1855", "nyu", [("NONFIC", "811.3 WHI", 1)], literary_form="p", anonymous=True,
           subjects=[_s("655", ("a", "Poetry."))]),
    _Title(_p("Dickinson, Emily", "1830-1886"), "Poems", "Boston", "Roberts Brothers", "1890", "mau",
           [("NONFIC", "811.4 DIC", 1)], literary_form="p",
           responsibility="by Emily Dickinson ; edited by two of her friends, Mabel Loomis Todd and "
                          "T.W. Higginson",
           added=[[("a", "Todd, Mabel Loomis,"), ("d", "1856-1932,"), ("e", "editor.")],
                  [("a", "Higginson, Thomas Wentworth,"), ("d", "1823-1911,"), ("e", "editor.")]],
           subjects=[_s("655", ("a", "Poetry."))]),
    # Reference
    _Title(_p("Webster, Noah", "1758-1843"), "An American dictionary of the English language", "New York",
           "S. Converse", "1828", "nyu", [("REF", "423 WEB", 1)], literary_form="0",
           subjects=[_s("650", ("a", "English language"), ("v", "Dictionaries."))]),
    # Periodicals: a magazine, its issues lent for a week
    _Title([], "National geographic magazine", "Washington", "National Geographic Society", "1888", "dcu",
           [("PER", "910.5 NAT", 3)], serial=True, literary_form="0",
           subjects=[_s("650", ("a", "Geography"), ("v", "Periodicals."))]),
]

# (card, family name, given names, category code, phone, extras)
_PATRONS: list[tuple[str, str, str, str, dict[str, Any]]] = [
    ("Okafor", "Ada", "ADULT", "555-0101", {}),
    ("Lindqvist", "Ben", "ADULT", "555-0102", {}),
    ("Ramírez", "Carmen", "ADULT", "555-0103", {}),
    ("Nguyen", "Duc", "ADULT", "555-0104", {}),
    ("Haddad", "Elias", "ADULT", "555-0105", {}),
    ("Kowalski", "Frances", "ADULT", "555-0106", {"expired": True}),
    ("O'Brien", "Grace", "CHILD", "555-0107", {}),
    ("Tanaka", "Hiro", "CHILD", "555-0108", {}),
    ("Abernathy", "Iris", "RES", "555-0109", {
        "affiliation": "Independent researcher",
        "research_topic": "Nineteenth-century American whaling and its literature",
    }),
    ("Mensah", "Joseph", "RES", "555-0110", {
        "affiliation": "Riverside Historical Society",
        "research_topic": "Early editions of Darwin and their readers",
    }),
    ("Dubois", "Kate", "STAFF", "555-0111", {}),
    ("Patel", "Leela", "ADULT", "555-0112", {"blocked": True}),
]

_BARCODE_START = 39_000_000_001_001
_CARD_START = 29_000_000_001_001


# ============================================================================
# MARC
# ============================================================================


def _fixed_field(t: _Title) -> str:
    """The 008, 40 characters."""
    head = f"261201{'c' if t.serial else 's'}{t.year}{'9999' if t.serial else '    '}{t.country:<3}"
    if t.serial:
        # Monthly, regular, a periodical.
        body = "mr p" + " " * 7 + "0" + " " * 4 + "0"
    else:
        audience = "j" if t.juvenile else " "
        body = f"    {audience}      000 {t.literary_form} "
    return head + body + "eng d"


def _describe(t: _Title) -> Record:
    """A title's record, without copies."""
    record = Record(force_utf8=True)
    record.leader = Leader(f"00000na{'s' if t.serial else 'm'} a2200000 a 4500")
    record.add_field(Field(tag="008", data=_fixed_field(t)))
    # The record's own call number: where its main copies are shelved.
    record.add_field(Field(tag="099", indicators=[" ", "9"], subfields=[Subfield("a", t.shelves[0][1])]))
    if t.author:
        record.add_field(Field(tag="100", indicators=["1", " "], subfields=[Subfield(c, v) for c, v in t.author]))
    statement = _statement(t)
    title = [Subfield("a", t.title + (" :" if t.subtitle else (" /" if statement else ".")))]
    if t.subtitle:
        title.append(Subfield("b", t.subtitle + (" /" if statement else ".")))
    if statement:
        title.append(Subfield("c", statement + "."))
    record.add_field(Field(tag="245", indicators=["1" if t.author else "0", _nonfiling(t.title)], subfields=title))
    date = f"{t.year}-" if t.serial else f"{t.year}."
    record.add_field(Field(tag="264", indicators=[" ", "1"], subfields=[
        Subfield("a", f"{t.place} :"), Subfield("b", f"{t.publisher},"), Subfield("c", date),
    ]))
    for tag, parts in t.subjects:
        if tag == "655":
            record.add_field(Field(tag="655", indicators=[" ", "7"],
                                   subfields=[Subfield(c, v) for c, v in parts] + [Subfield("2", "lcgft")]))
        else:
            first = "1" if tag == "600" else " "
            record.add_field(Field(tag=tag, indicators=[first, "0"], subfields=[Subfield(c, v) for c, v in parts]))
    for added in t.added:
        record.add_field(Field(tag="700", indicators=["1", " "], subfields=[Subfield(c, v) for c, v in added]))
    if t.provenance:
        record.add_field(Field(tag="561", indicators=["1", " "], subfields=[
            Subfield("3", "Special collections copy"), Subfield("a", t.provenance),
        ]))
    return record


def _marc(t: _Title, barcodes: list[str]) -> Record:
    record = _describe(t)
    # Each 852 followed by its own copies: the importer puts each 876 on the
    # 852 before it.
    taken = iter(barcodes)
    for location, call_number, copies in t.shelves:
        record.add_field(Field(tag="852", indicators=[" ", " "], subfields=[
            Subfield("b", location), Subfield("h", call_number),
        ]))
        for n in range(1, copies + 1):
            subs = [Subfield("p", next(taken))]
            if t.serial:
                subs.append(Subfield("3", f"no. {n}"))
            elif copies > 1:
                subs.append(Subfield("t", str(n)))
            record.add_field(Field(tag="876", indicators=[" ", " "], subfields=subs))
    return record


def _nonfiling(title: str) -> str:
    for article in ("The ", "An ", "A "):
        if title.startswith(article):
            return str(len(article))
    return "0"


def demo_marc() -> tuple[bytes, list[str]]:
    """The collection as one MARCXML file, and every barcode in it, in order."""
    from pymarc import record_to_xml

    barcodes: list[str] = []
    parts = [b'<?xml version="1.0" encoding="UTF-8"?>',
             b'<collection xmlns="http://www.loc.gov/MARC21/slim">']
    serial = _BARCODE_START
    for t in _TITLES:
        mine = []
        for _, _, copies in t.shelves:
            for _ in range(copies):
                mine.append(str(serial))
                serial += 1
        barcodes += mine
        parts.append(record_to_xml(_marc(t, mine)))
    parts.append(b"</collection>")
    return b"\n".join(parts), barcodes


# ============================================================================
# Seeding
# ============================================================================


def _already_seeded(session: Session, org_id: UUID) -> bool:
    """Whether the library is in use or set up: records, patrons, or loan
    policies of its own, which the demo's rules would sit on top of."""
    return any(
        session.query(column).filter(model.organization_id == org_id).first() is not None
        for model, column in (
            (BibRecord, BibRecord.bib_record_id),
            (LibraryPatron, LibraryPatron.patron_id),
            (LibraryLoanPolicy, LibraryLoanPolicy.loan_policy_id),
            (LibraryCirculationRule, LibraryCirculationRule.rule_id),
        )
    )


def _by_code(session: Session, model, org_id: UUID, rows, actor: UUID | None, **extra) -> dict[str, Any]:
    """Get or create rows by their code, so a library that has some of these
    types already keeps them."""
    existing = {
        (r.code or "").upper(): r
        for r in session.query(model).filter(model.organization_id == org_id)
    }
    named = {r.name.lower(): r for r in existing.values()}
    out = {}
    for order, row in enumerate(rows):
        code, name = row[0], row[1]
        found = existing.get(code) or named.get(name.lower())
        if found is None:
            found = model(organization_id=org_id, code=code, name=name, sort_order=order,
                          created_by_id=actor, updated_by_id=actor, **extra.get(code, {}))
            session.add(found)
        out[code] = found
    session.flush()
    return out


def _locations(session: Session, org_id: UUID, actor: UUID | None) -> dict[str, ShelvingLocation]:
    existing = {
        (loc.code or "").upper(): loc
        for loc in session.query(ShelvingLocation).filter(ShelvingLocation.organization_id == org_id)
    }
    out: dict[str, ShelvingLocation] = {}
    for order, (code, name, parent) in enumerate(_LOCATIONS):
        loc = existing.get(code)
        if loc is None:
            loc = ShelvingLocation(
                organization_id=org_id, code=code, name=name, sort_order=order,
                parent_id=out[parent].location_id if parent else None,
                created_by_id=actor, updated_by_id=actor,
            )
            session.add(loc)
            session.flush()
        out[code] = loc
    return out


def _circulation(session: Session, org_id: UUID, actor: UUID | None, loan_types, categories) -> int:
    """Fines, loan policies and the rules choosing between them. Returns how
    many rules were made."""
    standard_fines = LibraryFinePolicy(
        organization_id=org_id, name="Standard fines",
        description="A quarter a day overdue, up to $5; a lost copy is billed at its replacement cost.",
        overdue_fine=Decimal("0.25"), overdue_fine_unit="day", grace_period=1, max_overdue_fine=Decimal("5.00"),
        charge_replacement_cost=True, lost_processing_fee=Decimal("5.00"), lost_after_days=60,
        created_by_id=actor, updated_by_id=actor,
    )
    session.add(standard_fines)
    session.flush()

    def policy(name, description, **kw):
        p = LibraryLoanPolicy(organization_id=org_id, name=name, description=description,
                              created_by_id=actor, updated_by_id=actor, **kw)
        session.add(p)
        return p

    standard = policy("Standard loan", "Three weeks, renewable twice.", loan_period=3, loan_period_unit="weeks",
                      max_renewals=2, max_loans=30, fine_policy_id=standard_fines.fine_policy_id)
    children = policy("Children's loan", "Three weeks, renewable twice, never fined.", loan_period=3,
                      loan_period_unit="weeks", max_renewals=2, max_loans=20)
    short = policy("Short loan", "One week, not renewable.", loan_period=7, loan_period_unit="days",
                   max_renewals=0, max_loans=5, fine_policy_id=standard_fines.fine_policy_id)
    not_lent = policy("Library use only", "Used in the library; not lent.", loanable=False, holds_allowed=False)
    session.flush()

    rules = [
        (standard, {}, "Everything not covered by a rule below."),
        (children, {"patron_category_id": categories["CHILD"].patron_category_id}, "Children are never fined."),
        (short, {"loan_type_id": loan_types["SHORT"].loan_type_id}, None),
        (not_lent, {"loan_type_id": loan_types["NFL"].loan_type_id}, None),
        (not_lent, {"loan_type_id": loan_types["RR"].loan_type_id}, "Requested and used in the reading room."),
    ]
    for p, match, notes in rules:
        session.add(LibraryCirculationRule(organization_id=org_id, loan_policy_id=p.loan_policy_id, notes=notes,
                                           created_by_id=actor, updated_by_id=actor, **match))
    session.flush()
    return len(rules)


def _settings(session: Session, org_id: UUID, actor: UUID | None) -> None:
    if session.query(LibrarySettings).filter(LibrarySettings.organization_id == org_id).first() is not None:
        return
    session.add(LibrarySettings(
        organization_id=org_id, closed_weekdays=[7], hold_pickup_days=7, notices_due_soon_days=2,
        notices_overdue_days=[1, 7, 14], currency="USD", fines_limit=Decimal("10.00"), updated_by=actor,
    ))
    session.flush()


def _import(session: Session, org_id: UUID, actor: UUID | None) -> dict:
    from app.services import marc_import

    data, _ = demo_marc()
    result = marc_import.import_records(session, org_id, data, actor, duplicates="create")
    if result["errors"]:
        raise RuntimeError(f"The demo records did not import: {result['errors'][:3]}")
    return result


def _shelve(session: Session, org_id: UUID, locations, material_types, loan_types) -> None:
    """Give each copy the types and replacement cost of where it is shelved."""
    by_location = {loc.location_id: code for code, loc in locations.items()}
    items = (
        session.query(BibItem, BibHolding)
        .join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .filter(BibItem.organization_id == org_id)
    )
    for item, holding in items:
        code = by_location.get(holding.location_id)
        if code not in _SHELVING:
            continue
        material, loan, cost = _SHELVING[code]
        item.material_type_id = material_types[material].material_type_id
        item.loan_type_id = loan_types[loan].loan_type_id
        item.replacement_cost = cost
    session.flush()


def _patrons(session: Session, org_id: UUID, actor: UUID | None, categories, today: date) -> dict[str, LibraryPatron]:
    from app.services import library_patrons

    out = {}
    for n, (family, given, category, phone, extra) in enumerate(_PATRONS):
        cat = categories[category]
        registered = today - timedelta(days=30 * (n + 2))
        expires = (
            library_patrons.add_months(registered, cat.registration_months) if cat.registration_months else None
        )
        if extra.get("expired"):
            registered = today - timedelta(days=3 * 365 + 20)
            expires = today - timedelta(days=20)
        patron = LibraryPatron(
            organization_id=org_id, card_number=str(_CARD_START + n), family_name=family, given_names=given,
            phone=phone, category_id=cat.patron_category_id, registered_on=registered, expires_on=expires,
            identity_checked_on=registered, rules_accepted_on=registered,
            affiliation=extra.get("affiliation"), research_topic=extra.get("research_topic"),
            created_by_id=actor, updated_by_id=actor,
        )
        session.add(patron)
        out[given] = patron
    session.flush()
    leela = out["Leela"]
    session.add(LibraryPatronBlock(
        organization_id=org_id, patron_id=leela.patron_id,
        reason="Three items returned damaged this year.", message="Please speak to the library manager.",
        starts_on=today - timedelta(days=3), created_by_id=actor,
    ))
    session.flush()
    return out


@dataclass
class _Desk:
    session: Session
    org_id: UUID
    actor: UUID | None
    now: datetime
    copies: dict[str, list[BibItem]]  # by title

    def copy(self, title: str, n: int = 0) -> BibItem:
        return self.copies[title][n]

    def lend(self, patron: LibraryPatron, title: str, days_ago: float, n: int = 0) -> LibraryLoan:
        from app.services import library_desk

        return library_desk.lend(self.session, self.org_id, patron, self.copy(title, n), user_id=self.actor,
                                 now=self.now - timedelta(days=days_ago)).loan

    def take_back(self, loan: LibraryLoan, days_ago: float):
        from app.services import library_desk

        return library_desk.take_back(self.session, self.org_id, loan, user_id=self.actor,
                                      now=self.now - timedelta(days=days_ago))

    def hold(self, patron: LibraryPatron, title: str, days_ago: float):
        from app.services import library_holds, library_time

        hold = library_holds.place(
            self.session, self.org_id, patron, self.copy(title).holding.record, user_id=self.actor,
            now=self.now - timedelta(days=days_ago), today=library_time.today(self.session, self.org_id),
        )
        self.session.add(hold)
        self.session.flush()
        return hold


def _copies(session: Session, org_id: UUID) -> dict[str, list[BibItem]]:
    out: dict[str, list[BibItem]] = {}
    rows = (
        session.query(BibItem, BibRecord.title)
        .join(BibHolding, BibHolding.holding_id == BibItem.holding_id)
        .join(BibRecord, BibRecord.bib_record_id == BibHolding.bib_record_id)
        .filter(BibItem.organization_id == org_id)
        .order_by(BibItem.barcode)
    )
    for item, title in rows:
        out.setdefault(title, []).append(item)
    return out


def _circulate(session: Session, org_id: UUID, actor: UUID | None, patrons) -> dict[str, int]:
    """A month of the desk, in the order it happened."""
    from app.services import library_time

    desk = _Desk(session, org_id, actor, library_time.now(), _copies(session, org_id))
    p = patrons
    # Returned late, and fined for it.
    dracula = desk.lend(p["Ben"], "Dracula", 26)
    fined = desk.take_back(dracula, 2).charge
    # Returned with someone waiting: the copy goes to the hold shelf.
    little_women = desk.lend(p["Ben"], "Little women", 20)
    desk.hold(p["Iris"], "Little women", 9)
    desk.take_back(little_women, 1)
    # Still out.
    desk.lend(p["Ada"], "Moby-Dick, or, The whale", 10)
    desk.lend(p["Ada"], "Walden, or, Life in the woods", 25)  # overdue
    desk.lend(p["Ben"], "The great Gatsby", 40)  # overdue, fines growing
    desk.lend(p["Carmen"], "Jane Eyre", 2)
    desk.lend(p["Carmen"], "Pride and prejudice", 2)
    desk.lend(p["Duc"], "The time machine", 19)  # due in two days
    desk.lend(p["Duc"], "The great Gatsby", 6, n=1)
    desk.lend(p["Elias"], "National geographic magazine", 9)  # a short loan, overdue
    desk.lend(p["Grace"], "Alice's adventures in wonderland", 5)
    desk.lend(p["Grace"], "Treasure Island", 30)  # overdue, but children are never fined
    desk.lend(p["Hiro"], "The wonderful Wizard of Oz", 12)
    desk.lend(p["Kate"], "The souls of black folk", 15)
    # Waiting for copies that are out.
    desk.hold(p["Carmen"], "Moby-Dick, or, The whale", 4)  # the other copy is on the shelf: Carmen may take it
    desk.hold(p["Duc"], "Walden, or, Life in the woods", 8)
    desk.hold(p["Elias"], "Walden, or, Life in the woods", 3)
    session.flush()
    loans = session.query(LibraryLoan).filter(LibraryLoan.organization_id == org_id)
    return {
        "loans_open": loans.filter(LibraryLoan.returned_at.is_(None)).count(),
        "loans_returned": loans.filter(LibraryLoan.returned_at.isnot(None)).count(),
        "fines": 1 if fined is not None else 0,
    }


def seed_library(session: Session, *, org_id: UUID, admin_user_id: UUID | None) -> dict:
    """Seed the demo library into ``org_id``. The caller commits."""
    from app.fastapi_app.routers.organizations import app_enabled_for_org

    if not app_enabled_for_org(session, org_id, "library"):
        logger.info("Library demo data skipped for org %s: the Library app is off", org_id)
        return {"skipped": True, "reason": "the Library app is off"}
    if _already_seeded(session, org_id):
        logger.info("Library demo data skipped for org %s: it is in use or set up already", org_id)
        return {"skipped": True, "reason": "the library has records, patrons or loan rules already"}

    from app.services import library_time

    actor = admin_user_id
    today = library_time.today(session, org_id)
    _settings(session, org_id, actor)
    locations = _locations(session, org_id, actor)
    material_types = _by_code(session, LibraryMaterialType, org_id, _MATERIAL_TYPES, actor)
    loan_types = _by_code(session, LibraryLoanType, org_id, _LOAN_TYPES, actor)
    categories = _by_code(
        session, LibraryPatronCategory, org_id, _CATEGORIES, actor,
        **{code: {"registration_months": months, "max_holds": holds} for code, _, months, holds in _CATEGORIES},
    )
    rules = _circulation(session, org_id, actor, loan_types, categories)
    imported = _import(session, org_id, actor)
    _shelve(session, org_id, locations, material_types, loan_types)
    patrons = _patrons(session, org_id, actor, categories, today)
    circulation = _circulate(session, org_id, actor, patrons)
    result = {
        "skipped": False,
        "records": imported["created"],
        "copies": imported["items"],
        "names": imported["names_added"],
        "subjects": imported["subjects_added"],
        "locations": len(locations),
        "rules": rules,
        "patrons": len(patrons),
        **circulation,
    }
    logger.info("Library demo data seeded for org %s: %s", org_id, result)
    return result
