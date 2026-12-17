"""
Interlibrary loan seeder: a group of libraries that lend to each other.

What it makes:
    - a directory of eight made-up libraries: three that share a library
      system, a school, a college, a museum, the demo library itself
      (library.py), and one outside the group; with their hours, terms,
      closures and whom they would rather ask;
    - their catalogs, about seventy titles in all, in the shared catalog. No
      library has a server to ask: each connection says it isn't asked, so
      searches find what was copied, in or out as it was then;
    - six months of finished loans, for the reports; and loans at every stage
      to and from the demo library, with something for its staff to do at
      each, and others going on between the rest.

Every request is placed and moved on by what staff themselves use
(services/ill_requests.py), on the days it says, so that each has its history.

No library or reader has an email address, so nothing is ever sent to anyone.
The pages where readers search and ask for things stay off, as they are for
every group until those who run it turn them on.

Idempotent: a group that has libraries or requests already is left alone, and
so is an organization without the Library app. Dates are counted back from
today, so the same data looks current whenever it is seeded.
"""
from __future__ import annotations

import logging
import random
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from pymarc import Field, Indicators, Record, Subfield
from sqlalchemy.orm import Session

from app.connectors.core import library_system
from app.models import (
    BibItem,
    ConnectorDefinition,
    ConnectorInstance,
    IllClosure,
    IllLibrary,
    IllLibraryStaff,
    IllRequest,
    LibraryLoan,
)
from app.services.sandbox_seeder import library as demo_library
from app.services.sandbox_seeder.library import _fic, _j, _p, _s, _Title

logger = logging.getLogger(__name__)

# ============================================================================
# The libraries
# ============================================================================

HOME = "RIV"

# The demo library's own catalog, the one three libraries share, and the rest.
_CATALOGS = {
    "home": ("Riverside Public Library", "madrona"),
    "shared": ("Three Towns shared catalog", "koha"),
    "school": ("Stonewick High School", "other"),
    "college": ("Wexcombe College", "other"),
    "museum": ("Quillhaven Museum", "other"),
}

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri")


def _open(hours: str, *days: str, **others: str) -> dict[str, str]:
    return {**dict.fromkeys(days or _WEEKDAYS, hours), **others}


# In the order they are made: (code, catalog, entry in the directory).
_LIBRARIES: list[tuple[str, str | None, dict[str, Any]]] = [
    (HOME, "home", dict(
        name="Riverside Public Library", kind="public", contact_name="Kate Dubois", phone="555-0111",
        street="1 Library Square", city="Riverside", courier_stop="C-01", hours=_open("10-6", sat="10-2"),
        lending_policy="Books and magazines. Special collections are used here.")),
    ("ALD", "shared", dict(
        name="Alderbrook Free Library", kind="public", contact_name="Moira Finch", phone="555-0121",
        street="14 Mill Road", city="Alderbrook", courier_stop="C-02", hours=_open("1-7", "tue", "thu", sat="9-1"),
        lend_at_once=3, lending_policy="One part-time librarian: allow a few extra days.",
        admin_note="Open two afternoons and Saturdays. Answers on Tuesdays.")),
    ("LARK", "shared", dict(
        name="Larkmere Public Library", kind="public", contact_name="Sam Whitlock", phone="555-0131",
        street="200 Harbor Street", city="Larkmere", courier_stop="C-03",
        hours=_open("9-8", sat="10-5", sun="12-4"), max_renewals=2,
        lending_policy="Everything but this year's books and films.")),
    ("OTT", "shared", dict(
        name="Otterford Town Library", kind="public", contact_name="June Albright", phone="555-0141",
        street="3 Church Lane", city="Otterford", courier_stop="C-04", hours=_open("12-6", "mon", "wed", "fri"),
        lending_policy="Books and recordings, for three weeks.", loan_days=21)),
    ("STONE", "school", dict(
        name="Stonewick High School Library", kind="school", contact_name="Priya Raman", phone="555-0151",
        street="75 Academy Drive", city="Stonewick", courier_stop="C-05", hours=_open("7:30-3:30"),
        formats_not_lent=["dvd", "periodical"], max_renewals=0,
        lending_policy="Not in the last month of school, when everything is called in.")),
    ("WEX", "college", dict(
        name="Wexcombe College Library", kind="academic", contact_name="Theo Marsh", phone="555-0161",
        street="College Green", city="Wexcombe", courier_stop="C-06", hours=_open("8-10", sat="10-6", sun="12-10"),
        lending_policy="The circulating collection. Reference and course reserves stay here.")),
    ("QUILL", "museum", dict(
        name="Quillhaven Natural History Museum Library", kind="special", contact_name="Edith Vance", phone="555-0171",
        street="40 Museum Way", city="Quillhaven", courier_stop="C-07", hours=_open("10-4"),
        max_renewals=0, lending_policy="Books printed since 1900. Pack them flat, please.")),
    ("EAST", None, dict(
        name="Eastmark University Library", kind="academic", outside=True, contact_name="Interlibrary loan desk",
        phone="555-0190", street="1 University Avenue", city="Eastmark",
        lending_policy="Outside the group: ask through its own web form. Mailed, not couriered.")),
]

# Whom each would rather ask first.
_PREFERRED = {HOME: ["LARK", "ALD"], "STONE": ["WEX"], "ALD": ["OTT", "LARK"]}


# ============================================================================
# What they have
# ============================================================================

# Who has what. A library named twice has two copies.
_ALSO_HELD = {
    "Moby-Dick, or, The whale": "ALD LARK STONE WEX",
    "Pride and prejudice": "ALD LARK LARK OTT STONE WEX",
    "Little women": "LARK OTT",
    "Adventures of Huckleberry Finn": "LARK STONE WEX",
    "Frankenstein, or, The modern Prometheus": "LARK OTT STONE WEX",
    "Great expectations": "LARK STONE WEX",
    "A Christmas carol": "ALD LARK OTT",
    "Jane Eyre": "LARK STONE WEX",
    "Wuthering Heights": "LARK WEX",
    "The scarlet letter": "LARK STONE WEX",
    "Dracula": "LARK OTT",
    "The time machine": "LARK STONE",
    "The adventures of Sherlock Holmes": "ALD LARK OTT",
    "The house of mirth": "WEX",
    "The great Gatsby": "ALD LARK LARK STONE WEX",
    "My Ántonia": "LARK WEX",
    "The red badge of courage": "STONE",
    "The call of the wild": "ALD OTT STONE",
    "Uncle Tom's cabin": "WEX",
    "Alice's adventures in wonderland": "ALD LARK OTT",
    "Treasure Island": "ALD LARK",
    "The wonderful Wizard of Oz": "LARK",
    "Anne of Green Gables": "ALD LARK OTT",
    "The secret garden": "LARK OTT",
    "The wind in the willows": "ALD LARK",
    "The jungle book": "LARK",
    "The adventures of Tom Sawyer": "LARK OTT STONE",
    "Walden, or, Life in the woods": "LARK QUILL WEX",
    "Narrative of the life of Frederick Douglass, an American slave": "STONE WEX",
    "On the origin of species by means of natural selection": "QUILL WEX",
    "Up from slavery": "WEX",
    "The souls of black folk": "WEX",
    "Leaves of grass": "LARK WEX",
    "Poems": "LARK WEX",
    "National geographic magazine": "LARK QUILL",
}


@dataclass
class _Held:
    """A title, and who has it."""

    title: _Title
    held: str
    format: str = "book"
    record: Record = field(init=False, repr=False)
    about: dict[str, Any] = field(init=False, repr=False)

    @property
    def holders(self) -> list[str]:
        return list(dict.fromkeys(self.held.split()))


def _non(number: str) -> tuple[str, str, int]:
    return ("NONFIC", number, 1)


# Titles the demo library doesn't have.
_OTHERS: list[_Held] = [
    _Held(_Title(_p("Eliot, George", "1819-1880"), "Middlemarch", "Edinburgh", "William Blackwood and Sons", "1871",
                 "stk", [_fic("Eliot")], subtitle="a study of provincial life",
                 subjects=[_s("650", ("a", "City and town life"), ("v", "Fiction.")),
                           _s("651", ("a", "England"), ("v", "Fiction."))]), "LARK WEX"),
    _Held(_Title(_p("Eliot, George", "1819-1880"), "Silas Marner", "Edinburgh", "William Blackwood and Sons", "1861",
                 "stk", [_fic("Eliot")], subtitle="the weaver of Raveloe",
                 subjects=[_s("650", ("a", "Weavers"), ("v", "Fiction."))]), "STONE WEX"),
    _Held(_Title(_p("Wells, H. G.", "1866-1946", "Herbert George"), "The war of the worlds", "London",
                 "William Heinemann", "1898", "enk", [_fic("Wells")], responsibility="by H.G. Wells",
                 subjects=[_s("650", ("a", "Imaginary wars and battles"), ("v", "Fiction.")),
                           _s("655", ("a", "Science fiction."))]), "LARK OTT STONE"),
    _Held(_Title(_p("Doyle, Arthur Conan", "1859-1930"), "The hound of the Baskervilles", "London", "George Newnes",
                 "1902", "enk", [_fic("Doyle")], subtitle="another adventure of Sherlock Holmes",
                 responsibility="by A. Conan Doyle",
                 subjects=[_s("650", ("a", "Private investigators"), ("z", "England"), ("v", "Fiction.")),
                           _s("655", ("a", "Detective and mystery stories."))]), "ALD LARK OTT STONE"),
    _Held(_Title(_p("Wharton, Edith", "1862-1937"), "The age of innocence", "New York", "D. Appleton", "1920", "nyu",
                 [_fic("Wharton")], subjects=[_s("650", ("a", "Upper class"), ("v", "Fiction."))]), "LARK WEX"),
    _Held(_Title(_p("Wharton, Edith", "1862-1937"), "Ethan Frome", "New York", "Charles Scribner's Sons", "1911",
                 "nyu", [_fic("Wharton")], subjects=[_s("650", ("a", "Farm life"), ("v", "Fiction."))]),
          "ALD STONE WEX"),
    _Held(_Title(_p("Cather, Willa", "1873-1947"), "O pioneers!", "Boston", "Houghton Mifflin", "1913", "mau",
                 [_fic("Cather")], responsibility="by Willa Sibert Cather",
                 subjects=[_s("651", ("a", "Nebraska"), ("v", "Fiction.")),
                           _s("650", ("a", "Women farmers"), ("v", "Fiction."))]), "OTT WEX"),
    _Held(_Title(_p("Austen, Jane", "1775-1817"), "Sense and sensibility", "London", "T. Egerton", "1811", "enk",
                 [_fic("Austen")], responsibility="by a lady",
                 subjects=[_s("650", ("a", "Sisters"), ("v", "Fiction."))]), "LARK WEX"),
    _Held(_Title(_p("Austen, Jane", "1775-1817"), "Emma", "London", "John Murray", "1816", "enk", [_fic("Austen")],
                 responsibility="by the author of “Pride and prejudice”",
                 subjects=[_s("650", ("a", "Mate selection"), ("v", "Fiction."))]), "ALD LARK"),
    _Held(_Title(_p("Collins, Wilkie", "1824-1889"), "The moonstone", "London", "Tinsley Brothers", "1868", "enk",
                 [_fic("Collins")], subtitle="a romance",
                 subjects=[_s("655", ("a", "Detective and mystery stories."))]), "LARK WEX"),
    _Held(_Title(_p("Sinclair, Upton", "1878-1968"), "The jungle", "New York", "Doubleday, Page", "1906", "nyu",
                 [_fic("Sinclair")],
                 subjects=[_s("650", ("a", "Working class"), ("z", "Illinois"), ("v", "Fiction."))]), "STONE WEX"),
    _Held(_Title(_p("Lewis, Sinclair", "1885-1951"), "Main Street", "New York", "Harcourt, Brace and Howe", "1920",
                 "nyu", [_fic("Lewis")], subtitle="the story of Carol Kennicott",
                 subjects=[_s("651", ("a", "Minnesota"), ("v", "Fiction."))]), "LARK WEX"),
    _Held(_Title(_p("Sewell, Anna", "1820-1878"), "Black Beauty", "London", "Jarrold and Sons", "1877", "enk",
                 [_j("Sewell")], subtitle="his grooms and companions", juvenile=True,
                 subjects=[_s("650", ("a", "Horses"), ("v", "Juvenile fiction."))]), "ALD LARK"),
    _Held(_Title(_p("Nesbit, E.", "1858-1924", "Edith"), "The railway children", "London",
                 "Wells Gardner, Darton", "1906", "enk", [_j("Nesbit")], juvenile=True, responsibility="by E. Nesbit",
                 subjects=[_s("650", ("a", "Railroads"), ("v", "Juvenile fiction."))]), "LARK OTT"),
    _Held(_Title(_p("Barrie, J. M.", "1860-1937", "James Matthew"), "Peter and Wendy", "London",
                 "Hodder & Stoughton", "1911", "enk", [_j("Barrie")], juvenile=True, responsibility="by J.M. Barrie",
                 subjects=[_s("655", ("a", "Fantasy fiction."))]), "LARK"),
    _Held(_Title(_p("Jacobs, Harriet A.", "1813-1897", "Harriet Ann"), "Incidents in the life of a slave girl",
                 "Boston", "Published for the author", "1861", "mau", [_non("326.092 JAC")], literary_form="0",
                 responsibility="written by herself",
                 subjects=[_s("650", ("a", "Enslaved women"), ("z", "United States"), ("v", "Biography."))]), "WEX"),
    _Held(_Title(_p("Darwin, Charles", "1809-1882"), "The descent of man, and selection in relation to sex", "London",
                 "John Murray", "1871", "enk", [_non("599.938 DAR")], literary_form="0",
                 responsibility="by Charles Darwin",
                 subjects=[_s("650", ("a", "Human evolution.")), _s("650", ("a", "Sexual selection in animals."))]),
          "QUILL WEX"),
    _Held(_Title(_p("Muir, John", "1838-1914"), "The mountains of California", "New York", "Century", "1894", "nyu",
                 [_non("917.94 MUI")], literary_form="0",
                 subjects=[_s("651", ("a", "Sierra Nevada (Calif. and Nev.)"), ("x", "Description and travel.")),
                           _s("650", ("a", "Natural history"), ("z", "California."))]), "WEX"),
    _Held(_Title(_p("Thoreau, Henry David", "1817-1862"), "Cape Cod", "Boston", "Ticknor and Fields", "1865", "mau",
                 [_non("917.449 THO")], literary_form="0", responsibility="by Henry D. Thoreau",
                 subjects=[_s("651", ("a", "Cape Cod (Mass.)"), ("x", "Description and travel."))]), "OTT"),
    _Held(_Title(_p("Thoreau, Henry David", "1817-1862"), "The Maine woods", "Boston", "Ticknor and Fields", "1864",
                 "mau", [_non("917.41 THO")], literary_form="0", responsibility="by Henry D. Thoreau",
                 subjects=[_s("651", ("a", "Maine"), ("x", "Description and travel."))]), "QUILL WEX"),
    _Held(_Title(_p("Addams, Jane", "1860-1935"), "Twenty years at Hull-House", "New York", "Macmillan", "1910",
                 "nyu", [_non("361.922 ADD")], subtitle="with autobiographical notes", literary_form="0",
                 subjects=[_s("650", ("a", "Social settlements"), ("z", "Illinois"), ("z", "Chicago."))]), "WEX"),
    _Held(_Title(_p("Riis, Jacob A.", "1849-1914", "Jacob August"), "How the other half lives", "New York",
                 "Charles Scribner's Sons", "1890", "nyu", [_non("305.569 RII")], literary_form="0",
                 subtitle="studies among the tenements of New York", responsibility="by Jacob A. Riis",
                 subjects=[_s("650", ("a", "Poor"), ("z", "New York (State)"), ("z", "New York."))]), "STONE WEX"),
    _Held(_Title(_p("Keller, Helen", "1880-1968"), "The story of my life", "New York", "Doubleday, Page", "1903",
                 "nyu", [_non("362.41 KEL")], literary_form="0",
                 subjects=[_s("650", ("a", "Deafblind women"), ("z", "United States"), ("v", "Biography."))]),
          "ALD LARK STONE"),
    # Other formats
    _Held(_Title(_p("Austen, Jane", "1775-1817"), "Pride and prejudice", "", "", "1813", "xx ", [("ADULT", "LP AUSTEN", 1)],
                 responsibility="Jane Austen",
                 subjects=[_s("655", ("a", "Large print books."))]), "LARK OTT", "large_print"),
    _Held(_Title(_p("Stevenson, Robert Louis", "1850-1894"), "Treasure Island", "", "", "1883", "xx ",
                 [("CHILD", "LP STEVENSON", 1)], responsibility="Robert Louis Stevenson", juvenile=True,
                 subjects=[_s("655", ("a", "Large print books."))]), "ALD", "large_print"),
    _Held(_Title(_p("Doyle, Arthur Conan", "1859-1930"), "The adventures of Sherlock Holmes", "", "", "1892", "xx ",
                 [("ADULT", "CD DOYLE", 1)], responsibility="Arthur Conan Doyle",
                 subjects=[_s("655", ("a", "Audiobooks."))]), "LARK", "audiobook"),
    _Held(_Title(_p("Alcott, Louisa May", "1832-1888"), "Little women", "", "", "1868", "xx ",
                 [("ADULT", "CD ALCOTT", 1)], responsibility="Louisa May Alcott",
                 subjects=[_s("655", ("a", "Audiobooks."))]), "LARK OTT", "audiobook"),
    _Held(_Title([], "The general", "", "", "1926", "xx ", [("ADULT", "DVD GENERAL", 1)],
                 responsibility="directed by Buster Keaton and Clyde Bruckman",
                 added=[[("a", "Keaton, Buster,"), ("d", "1895-1966,"), ("e", "film director.")]],
                 subjects=[_s("655", ("a", "Silent films.")), _s("655", ("a", "Comedy films."))]), "LARK OTT", "dvd"),
    _Held(_Title([], "Nosferatu", "", "", "1922", "xx ", [("ADULT", "DVD NOSFERATU", 1)],
                 responsibility="directed by F.W. Murnau",
                 added=[[("a", "Murnau, F. W."), ("q", "(Friedrich Wilhelm),"), ("d", "1888-1931,"),
                         ("e", "film director.")]],
                 subjects=[_s("655", ("a", "Silent films.")), _s("655", ("a", "Horror films."))]), "LARK WEX", "dvd"),
    _Held(_Title([], "Metropolis", "", "", "1927", "xx ", [("ADULT", "DVD METROPOLIS", 1)],
                 responsibility="directed by Fritz Lang",
                 added=[[("a", "Lang, Fritz,"), ("d", "1890-1976,"), ("e", "film director.")]],
                 subjects=[_s("655", ("a", "Silent films.")), _s("655", ("a", "Science fiction films."))]),
          "LARK WEX", "dvd"),
]

# Where the other libraries keep what the demo library keeps in each place.
_SHELVES = {"ADULT": "Fiction", "CHILD": "Children's", "NONFIC": "Nonfiction", "REF": "Reference", "PER": "Magazines"}

# Copies that are out to the libraries' own readers, and for how many days
# more: (title, library, days).
_LENT_HERE = [
    ("Frankenstein, or, The modern Prometheus", "LARK", 12),
    ("Pride and prejudice", "ALD", 5),
    ("The great Gatsby", "STONE", 9),
    ("Moby-Dick, or, The whale", "WEX", 16),
    ("The time machine", "LARK", 3),
    ("Anne of Green Gables", "OTT", 8),
    ("Emma", "LARK", 11),
    ("The wind in the willows", "ALD", 6),
    ("Main Street", "LARK", 14),
    ("The jungle", "STONE", 4),
]


def _as_format(record: Record, format_: str) -> Record:
    """A record of a book, as one of something else."""
    f008 = record["008"]
    if format_ == "large_print":
        f008.data = f008.data[:23] + "d" + f008.data[24:]
        record.add_ordered_field(Field(tag="250", indicators=Indicators(" ", " "), subfields=[Subfield("a", "Large print edition.")]))
    elif format_ == "audiobook":
        record.leader[6] = "i"
        record.add_ordered_field(Field(tag="007", data="sd fsngnnmmned"))
    elif format_ == "dvd":
        record.leader[6] = "g"
        record.add_ordered_field(Field(tag="007", data="vd cvaizq"))
    if not record["264"].get("b", "").strip(" ,"):
        # Who put out the recording isn't said.
        record.remove_fields("264")
        record.add_ordered_field(Field(tag="264", indicators=Indicators(" ", "1"), subfields=[
            Subfield("c", f008.data[7:11] + ".")]))
    return record


def _titles() -> dict[tuple[str, str], _Held]:
    """Everything the group has, by title and format."""
    from app.services import ill_search

    home = [_Held(t, " ".join([HOME, _ALSO_HELD.get(t.title, "")]).strip()) for t in demo_library._TITLES]
    out = {}
    for n, held in enumerate([*home, *_OTHERS], 1):
        held.record = _as_format(demo_library._describe(held.title), held.format)
        held.record.add_ordered_field(Field(tag="001", data=f"demo{n:04d}"))
        held.about = ill_search.about(held.record)
        held.format = held.about["format"]
        out[(held.title.title, held.format)] = held
    return out


def _records(titles: Iterable[_Held], codes: list[str], away: dict[tuple[str, str, str], list[date | None]]) -> list[Record]:
    """The catalog of the libraries ``codes``, as their system would write it
    out: a 952 for each copy, with the day it is due back if it is out."""
    out = []
    for held in titles:
        mine = [code for code in held.held.split() if code in codes]
        if not mine:
            continue
        record = Record(data=held.record.as_marc(), to_unicode=True, force_utf8=True)
        shelves = held.title.shelves if mine == [HOME] else held.title.shelves[:1]
        for code in mine:
            for location, call_number, copies in shelves:
                for _ in range(copies if code == HOME else 1):
                    subs = [Subfield("a", code), Subfield("b", code), Subfield("c", _place(code, location)),
                            Subfield("o", call_number)]
                    out_until = away.get((held.title.title, held.format, code))
                    if location in ("REF", "SPEC"):
                        subs.append(Subfield("7", "1"))
                    elif out_until:
                        due = out_until.pop(0)
                        # Waiting for someone: not due back, nor to be had.
                        subs.append(Subfield("q", due.isoformat()) if due else Subfield("7", "-1"))
                    record.add_field(Field(tag="952", indicators=Indicators(" ", " "), subfields=subs))
        out.append(record)
    return out


def _place(code: str, location: str) -> str:
    if code == HOME:
        return next(name for c, name, _ in demo_library._LOCATIONS if c == location)
    return _SHELVES[location]


# ============================================================================
# The loans
# ============================================================================


class _Desk:
    """Requests placed and moved on, on days gone by."""

    def __init__(self, session: Session, org_id: UUID, actor: UUID | None, libraries: dict[str, IllLibrary],
                 titles: dict[tuple[str, str], _Held], patrons: dict[str, dict[str, str]]):
        from app.services import library_time
        from app.services.ill_libraries import Access

        self.session, self.org_id, self.actor = session, org_id, actor
        self.libraries, self.titles, self.patrons = libraries, titles, patrons
        self.zone, self.now = library_time.zone(session, org_id), library_time.now()
        self.today = library_time.today(session, org_id)
        # Whoever runs interlibrary loan may act for every library.
        self.access = Access(everything=True)
        self.made = 0

    def _work(self, days_ago: float, after: datetime | None = None, *, as_reader: bool = False):
        """Someone at work so many days ago: on a weekday, in the daytime,
        after whatever they did last, and before now."""
        from app.services.ill_requests import Work

        day = self.today - timedelta(days=int(days_ago))
        if days_ago >= 1:
            day -= timedelta(days=max(day.weekday() - 4, 0))
        self.made += 1
        at = datetime.combine(day, time(9 + self.made % 8, self.made * 7 % 60), self.zone)
        at = min(at, self.now - timedelta(minutes=5))
        if after is not None and at <= after:
            at = after + timedelta(minutes=1)
        work = Work(self.session, self.org_id, None if as_reader else self.actor, as_reader=as_reader)
        work.now, work.today = at, at.astimezone(self.zone).date()
        return work

    def ask(self, borrower: str, title: str, lenders: str, days_ago: float, *, format: str = "book",
            reader: str | None = None, by_reader: bool = False, **fields) -> IllRequest:
        """A library asks others for something, in the order given."""
        from app.services.ill_routing import Holding

        held = self.titles.get((title, format))
        about = held.about if held is not None else {"title": title, "format": format}
        fields = {**{k: about.get(k) for k in ("title", "author", "format", "publisher", "year", "edition")}, **fields}
        if reader is not None:
            fields |= self.patrons[reader]
        if by_reader:
            fields["placed_by"] = "patron"
        shelf = held.title.shelves[0] if held is not None else None
        work = self._work(days_ago, as_reader=by_reader)
        request = work.place(
            self.libraries[borrower], fields,
            [Holding(self.libraries[code].library_id, call_number=shelf and shelf[1],
                     location=shelf and _place(code, shelf[0])) for code in lenders.split()],
            keep_order=True, review=by_reader)
        request.created_at = min(work.now, request.updated_at)
        return request

    def do(self, request: IllRequest, *steps: tuple) -> IllRequest:
        """Move a request on: each step is (what, days ago) or (what, days
        ago, what is said)."""
        for what, days_ago, *said in steps:
            work = self._work(days_ago, request.updated_at)
            if what == "expired":
                # Nobody answered: what the hourly task does (ill_requests.expire).
                lender_id = request.lender_id
                work._answer(request, "expired")
                work._log(request, "expired", library_id=lender_id)
                work.ask_next(request)
            else:
                work.do(request, what, self.access, said[0] if said else {})
            self.session.flush()
            self.session.refresh(request)
        return request


def _days(day: date) -> dict[str, date]:
    return {"due_on": day}


def _history(desk: _Desk) -> None:
    """Six months of loans that are over, for the reports to be of something."""
    pick = random.Random(1897)  # noqa: S311 - the same loans every time
    borrowers = [HOME, "ALD", "STONE", "LARK", HOME, "OTT", "WEX", HOME, "QUILL", "ALD"]
    refusals = ["in_use", "not_on_shelf", "in_use", "not_lent", "poor_condition", "not_on_shelf"]
    # Titles more than one library has are asked for most.
    lendable = [h for h in desk.titles.values() if h.title.shelves[0][0] != "REF" and h.format != "periodical"]
    count, newest, oldest = 72, 36, 185
    for n in range(count):
        ago = oldest - (oldest - newest) * n / (count - 1)
        borrower = borrowers[n % len(borrowers)]
        held = pick.choice([h for h in lendable if borrower not in h.holders])
        others = held.holders
        pick.shuffle(others)
        if n == 31:
            # One that will be lost, of two its lender has.
            borrower, held, others = "OTT", desk.titles[("The great Gatsby", "book")], ["LARK"]
        request = desk.ask(borrower, held.title.title, " ".join(others), ago, format=held.format)
        if n % 17 == 5:
            # Nobody could.
            for _ in others:
                ago -= 1
                desk.do(request, ("cannot", ago, {"reason": pick.choice(refusals)}))
            desk.do(request, ("cancel", ago - 1))
            continue
        if len(others) > 1 and n % 4 == 1:
            ago -= 1
            desk.do(request, ("cannot", ago, {"reason": pick.choice(refusals)}))
        elif len(others) > 1 and n % 23 == 7:
            ago -= 4
            desk.do(request, ("expired", ago))
        ago -= pick.choice([0, 1, 1, 2])
        desk.do(request, ("ship", ago))
        ago -= pick.choice([1, 2, 2, 3])
        desk.do(request, ("receive", ago), ("collect", ago - 1))
        if n == 31:
            desk.do(request, ("lost", ago - 20, {"side": "borrower", "note": "The reader has moved away with it."}))
            continue
        if n % 9 == 2 and n < 60 and request.lender.max_renewals != 0:
            desk.do(request, ("ask_renewal", ago - 10), ("renew", ago - 11))
            ago -= 12
        ago -= pick.choice([9, 12, 14, 17, 20])
        desk.do(request, ("return", ago))
        desk.do(request, ("complete", ago - pick.choice([1, 2, 3])))


def _borrowing(desk: _Desk) -> None:
    """What the demo library is borrowing: something at every stage."""
    today, ask, do = desk.today, desk.ask, desk.do
    # A reader asked: staff are to pass it on.
    ask(HOME, "Middlemarch", "LARK WEX", 0, reader="Ada", by_reader=True,
        staff_note="For my reading group, which meets in three weeks.", needed_by=today + timedelta(days=21))
    # The first library couldn't; the next is being asked.
    do(ask(HOME, "The moonstone", "LARK WEX", 3, reader="Elias"),
       ("cannot", 1, {"reason": "in_use", "note": "Due back next month."}))
    # Nobody in the group could: staff decide what next.
    do(ask(HOME, "Peter and Wendy", "LARK", 4, reader="Hiro"),
       ("cannot", 2, {"reason": "not_on_shelf", "note": "We looked twice. It may have been misshelved."}))
    # Asked for outside the group, through that library's own form.
    do(ask(HOME, "The principles of psychology", "EAST", 5, reader="Joseph", author="James, William",
           publisher="Henry Holt", year=1890, note="Both volumes, please."),
       ("pass_on", 5, {"outside_id": "EU-20418"}))
    # About to be sent, and the lender has a question.
    do(ask(HOME, "The descent of man, and selection in relation to sex", "QUILL", 2, reader="Joseph"),
       ("will_send", 1),
       ("message", 1, {"side": "lender", "note": "Ours is in two volumes. Do you need both, or only the second?"}))
    # On its way.
    do(ask(HOME, "The Maine woods", "WEX QUILL", 4, reader="Ada"), ("ship", 1, {"item_barcode": "36000000004417"}))
    # Here, and waiting for its reader.
    do(ask(HOME, "The age of innocence", "LARK", 6, reader="Carmen"), ("ship", 4), ("receive", 1))
    # With its reader, and due back the day after tomorrow.
    do(ask(HOME, "O pioneers!", "WEX", 31, reader="Iris"),
       ("ship", 29, _days(today + timedelta(days=2))), ("receive", 26), ("collect", 25))
    # Its reader would like longer.
    do(ask(HOME, "How the other half lives", "WEX", 25, reader="Duc"),
       ("ship", 24, _days(today + timedelta(days=6))), ("receive", 21), ("collect", 20),
       ("ask_renewal", 1, {"note": "Two more weeks, if nobody is waiting for it."}))
    # Overdue.
    do(ask(HOME, "Black Beauty", "ALD", 38, reader="Grace"),
       ("ship", 35, _days(today - timedelta(days=6))), ("receive", 33), ("collect", 33))
    # On its way back.
    do(ask(HOME, "The general", "LARK", 24, format="dvd", reader="Ben"),
       ("ship", 23), ("receive", 21), ("collect", 19), ("return", 1))


def _lending(desk: _Desk) -> None:
    """What the others want of the demo library, or have of its."""
    today, ask, do = desk.today, desk.ask, desk.do
    ask("ALD", "My first summer in the Sierra", HOME, 0, note="For a talk here on the 12th. Any edition will do.")
    ask("STONE", "The souls of black folk", f"{HOME} WEX", 2, note="One copy for a student's project.")
    do(ask("WEX", "The secret garden", f"{HOME} LARK", 2), ("will_send", 1))
    do(ask("LARK", "The awakening", HOME, 4), ("ship", 1),
       ("message", 1, {"side": "borrower", "note": "Please send it to stop C-03B: our loading dock is closed this week."}))
    do(ask("STONE", "Wuthering Heights", HOME, 23),
       ("ship", 22, _days(today + timedelta(days=7))), ("receive", 20),
       ("ask_renewal", 0, {"note": "The class is two chapters from the end."}))
    do(ask("QUILL", "Nature", HOME, 20), ("ship", 18, _days(today + timedelta(days=10))), ("receive", 16))
    do(ask("OTT", "The jungle book", HOME, 28),
       ("ship", 26, _days(today + timedelta(days=2))), ("receive", 24), ("return", 2))


def _between(desk: _Desk) -> None:
    """What is going on between the others, for those who run it all to see."""
    ask, do = desk.ask, desk.do
    # Its only library is closed for now: it is asked when it opens.
    ask("WEX", "Cape Cod", "OTT", 1)
    ask("OTT", "Twenty years at Hull-House", "WEX", 1)
    do(ask("ALD", "The railway children", "LARK", 3), ("will_send", 1))
    do(ask("STONE", "Incidents in the life of a slave girl", "WEX", 5), ("ship", 2))
    do(ask("QUILL", "The mountains of California", "WEX", 16), ("ship", 15), ("receive", 13))
    do(ask("LARK", "Silas Marner", "WEX STONE", 12), ("ship", 10), ("receive", 8))
    do(ask("ALD", "Nosferatu", "LARK", 19, format="dvd"), ("ship", 18), ("receive", 16), ("return", 1))


# ============================================================================
# Seeding
# ============================================================================


def _already_in_use(session: Session, org_id: UUID) -> bool:
    return any(
        session.query(column).filter(model.organization_id == org_id).first() is not None
        for model, column in ((IllLibrary, IllLibrary.library_id), (IllRequest, IllRequest.request_id))
    )


def _connections(session: Session, org_id: UUID) -> dict[str, ConnectorInstance]:
    """A connection for each catalog. None has a server: what is loaded here
    is what is searched."""
    definition = session.query(ConnectorDefinition).filter(
        ConnectorDefinition.key == library_system.LIBRARY_SYSTEM_KEY).one()
    out = {}
    for key, (name, system) in _CATALOGS.items():
        config = {"system": system, "asked": False, "copies": "koha", "harvest": "upload"}
        library_system.check_config(config)
        out[key] = ConnectorInstance(organization_id=org_id, name=name, config=config,
                                     connector_definition_id=definition.connector_definition_id)
    session.add_all(out.values())
    session.flush()
    return out


def _directory(session: Session, org_id: UUID, actor: UUID | None, connections, today: date) -> dict[str, IllLibrary]:
    from app.services import ill_routing

    out = {}
    for code, catalog, entry in _LIBRARIES:
        out[code] = IllLibrary(
            organization_id=org_id, code=code, created_by_id=actor, updated_by_id=actor,
            connector_instance_id=connections[catalog].connector_instance_id if catalog else None,
            branch_codes=[code] if catalog == "shared" else [], **entry)
    session.add_all(out.values())
    session.flush()
    if actor is not None:
        # The demo's administrator works at the demo library, so sees who its
        # requests are for.
        session.add(IllLibraryStaff(organization_id=org_id, library_id=out[HOME].library_id, user_id=actor,
                                    is_manager=True))
    for code, preferred in _PREFERRED.items():
        ill_routing.set_preferences(session, org_id, out[code].library_id, [out[c].library_id for c in preferred], [])
    new_year = date(today.year + 1, 1, 1)
    for library, starts, ends, reason in (
        (out["OTT"], today - timedelta(days=4), today + timedelta(days=9), "Repairs to the roof"),
        (out["STONE"], today + timedelta(days=24), today + timedelta(days=33), "School vacation"),
        (None, new_year, new_year, "New Year's Day"),
    ):
        session.add(IllClosure(organization_id=org_id, library_id=library and library.library_id, starts_on=starts,
                               ends_on=ends, reason=reason, created_by_id=actor))
    session.flush()
    return out


def _readers() -> dict[str, dict[str, str]]:
    """The demo library's patrons, by given name."""
    return {
        given: {"patron_name": f"{given} {family}", "patron_barcode": str(demo_library._CARD_START + n),
                "patron_phone": phone}
        for n, (family, given, _, phone, _) in enumerate(demo_library._PATRONS)
    }


def _away(session: Session, org_id: UUID, today: date, codes: dict[UUID, str]) -> dict[tuple[str, str, str], list[date | None]]:
    """The copies that are out, with when each is due: to the libraries' own
    readers, and to each other."""
    out: dict[tuple[str, str, str], list[date | None]] = {}
    for title, lender, days in _LENT_HERE:
        out.setdefault((title, "book", lender), []).append(today + timedelta(days=days))
    # What the demo library's own desk has done with its copies (library.py).
    barcodes = iter(demo_library.demo_marc()[1])
    copies = {next(barcodes): t for t in demo_library._TITLES for _, _, n in t.shelves for _ in range(n)}
    due = dict(session.query(BibItem.barcode, LibraryLoan.due_at).join(LibraryLoan, LibraryLoan.item_id == BibItem.item_id)
               .filter(BibItem.organization_id == org_id, LibraryLoan.returned_at.is_(None)))
    for (barcode,) in session.query(BibItem.barcode).filter(
            BibItem.organization_id == org_id, BibItem.status != "available").order_by(BibItem.barcode):
        if barcode in copies:
            of = copies[barcode]
            out.setdefault((of.title, "periodical" if of.serial else "book", HOME), []).append(
                due[barcode].date() if barcode in due else None)
    for title, format_, lender_id, back in session.query(
        IllRequest.title, IllRequest.format, IllRequest.lender_id, IllRequest.due_on,
    ).filter(IllRequest.organization_id == org_id,
             IllRequest.status.in_(("sending", "shipped", "received", "returned", "lost"))):
        out.setdefault((title, format_, codes[lender_id]), []).append(back if back and back >= today else None)
    return out


def seed_interlibrary_loan(session: Session, *, org_id: UUID, admin_user_id: UUID | None) -> dict:
    """Seed a group of libraries that lend to each other into ``org_id``. The
    caller commits."""
    from app.fastapi_app.routers.organizations import app_enabled_for_org
    from app.services import ill_harvest, library_time

    if not app_enabled_for_org(session, org_id, "library"):
        logger.info("Interlibrary loan demo data skipped for org %s: the Library app is off", org_id)
        return {"skipped": True, "reason": "the Library app is off"}
    if _already_in_use(session, org_id):
        logger.info("Interlibrary loan demo data skipped for org %s: it is in use", org_id)
        return {"skipped": True, "reason": "interlibrary loan has libraries or requests already"}

    today = library_time.today(session, org_id)
    connections = _connections(session, org_id)
    libraries = _directory(session, org_id, admin_user_id, connections, today)
    titles = _titles()

    desk = _Desk(session, org_id, admin_user_id, libraries, titles, _readers())
    for some in (_history, _borrowing, _lending, _between):
        some(desk)

    away = _away(session, org_id, today, {library.library_id: code for code, library in libraries.items()})
    records = 0
    for key, connection in connections.items():
        codes = [code for code, catalog, _ in _LIBRARIES if catalog == key]
        records += ill_harvest.load(session, connection, _records(titles.values(), codes, away)).records
    session.flush()
    requests = session.query(IllRequest.status).filter(IllRequest.organization_id == org_id).all()
    over = sum(status in ("done", "cancelled", "lost") for (status,) in requests)
    result = {
        "skipped": False,
        "libraries": len(libraries),
        "records": records,
        "requests_open": len(requests) - over,
        "requests_over": over,
    }
    logger.info("Interlibrary loan demo data seeded for org %s: %s", org_id, result)
    return result
