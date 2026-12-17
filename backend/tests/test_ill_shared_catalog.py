"""Interlibrary loan: the shared catalog (services/catalog_source.py,
ill_harvest.py, ill_shared.py, routers/ill_catalogs.py).

Invariants under test:
  * catalogs are read over OAI-PMH, a page at a time, and from files of MARC
    records of any common kind; what can't be read is said, or left out;
    nothing is read from this server's own network, and a password goes only
    to the address it was given for;
  * the first time all of it is copied; then what has changed, and what has
    been deleted is taken out; all of it every time where deletions aren't
    said, once a month, or if it comes from somewhere else;
  * what isn't finished is carried on with; what can't be read to the end
    loses nothing, and is tried again; nor does a catalog that has lost half
    of itself;
  * each is copied at night, by its libraries' clocks;
  * one that is no longer to be copied is emptied out; one that is off isn't
    searched, and keeps what it has;
  * a title is found by words in its title, names, subjects and the rest,
    whatever their case, accents, endings or size; what is called just that
    comes first; copies are whose the directory says now;
  * what is found there is shown at once; whether it is in is asked of its own
    system, for what comes first or is looked at; a system that can't say
    loses nothing;
  * those who run interlibrary loan see how it is going and may start it;
  * one organization finds nothing of another's.
"""
from __future__ import annotations

import asyncio
import gzip
import io
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from pymarc.marcxml import record_to_xml

from app.connectors.core import library_system
from app.connectors.core.library_system import CatalogSearch
from app.models import ConnectorInstance, IllHarvest, IllHarvestFile, IllRecord
from app.services import catalog_source, ill_harvest, ill_search, ill_shared, library_time
from app.services.catalog_source import Repository, SourceError
from tests.oai_library import MARC, Catalog, listing
from tests.test_ill_libraries import add_library, call, ill, person  # noqa: F401
from tests.z3950_library import Library, koha, marc, serving

NOW = datetime(2026, 12, 9, 17, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _here(monkeypatch):
    monkeypatch.setenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES", "true")
    monkeypatch.setattr(library_time, "now", lambda: NOW)
    ill_search.forget()
    yield
    ill_search.forget()


def book(title, author=None, number="1", branch="M", **more):
    return marc(title, author, number=number, fields=[koha(branch)], **more)


def mrc(*records) -> bytes:
    return b"".join(r.as_marc() for r in records)


# ---------------------------------------------------------------------------

class TestFiles:
    def _titles(self, data, skip=0):
        return [r and r["245"].value() for r in catalog_source.records_in(data, skip)]

    def test_kinds(self):
        two = mrc(book("Émile"), book("Emma"))
        xml = b"<collection>" + b"".join(record_to_xml(book(t), namespace=True) for t in ("Émile", "Emma")) + b"</collection>"
        box = io.BytesIO()
        with zipfile.ZipFile(box, "w") as z:
            z.writestr("__MACOSX/x", "junk")
            z.writestr("records.mrc", two)
        for data in (two, xml, gzip.compress(two), gzip.compress(xml), box.getvalue(), two.replace(b"\x1d", b"\x1d\r\n")):
            assert self._titles(data) == ["Émile", "Emma"]
            assert self._titles(data, 1) == ["Emma"]

    def test_what_cannot_be_read_is_left_out(self):
        assert self._titles(mrc(book("A b")) + b"00050junk\x1d" + mrc(book("C d"))) == ["A b", None, "C d"]
        # Control characters, which XML can't have.
        xml = record_to_xml(book("A\x0bb".replace("\x0b", "VT")), namespace=True).replace(b"VT", b"\x0b")
        assert self._titles(xml) == ["Ab"]

    @pytest.mark.parametrize("data, said", [
        (b"", "empty"), (b"hello", "isn't MARC"), (b"<html><p>x</p></html>", "no MARC records"), (b"<a>", "isn't MARCXML"),
        (b"\x1f\x8bnope", "unpacked"), (b"PK\x03\x04nope", "unpacked"),
        (b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>', "isn't MARCXML"),
    ])
    def test_what_is_not_one(self, data, said):
        with pytest.raises(SourceError, match=said):
            self._titles(data)

    def test_a_zip_of_several(self):
        box = io.BytesIO()
        with zipfile.ZipFile(box, "w") as z:
            z.writestr("a.mrc", "x")
            z.writestr("b.mrc", "x")
        with pytest.raises(SourceError, match="one file"):
            self._titles(box.getvalue())

    def test_one_that_is_much_larger_inside(self, monkeypatch):
        monkeypatch.setattr(catalog_source, "MOST_FILE_BYTES", 1024 * 1024)
        with pytest.raises(SourceError, match="more than 1 MB"):
            self._titles(gzip.compress(b"0" * (2 * 1024 * 1024)))


class TestOai:
    def test_a_page_at_a_time(self):
        catalog = Catalog({"a": book("A a"), "b": None, "c": book("C c"), "d": "<nothing/>", "e": book("E e")})
        with listing(catalog):
            source = Repository(catalog.url)
            who = source.identify()
            assert (who.name, who.deletes, who.by_second, who.now.isoformat()) == (
                "Test library", True, True, "2026-12-01T06:00:00+00:00")
            assert source.marc() == "marcxml"
            pages = [source.first("marcxml")]
            while pages[-1].token:
                pages.append(source.next(pages[-1].token))
        assert [[(r.identifier, r.record and r.record["245"].value()) for r in p.records] for p in pages] == [
            [("a", "A a"), ("b", None)], [("c", "C c")], [("e", "E e")]]
        assert [p.unread for p in pages] == [0, 1, 0] and pages[0].total == 5

    def test_what_changed(self):
        catalog = Catalog({"a": book("A a")}, seconds=False)
        when = datetime(2026, 12, 1, 20, tzinfo=timezone(timedelta(hours=-8)))
        with listing(catalog):
            source = Repository(catalog.url)
            assert not source.identify().by_second
            # Nothing has, which isn't a problem.
            assert source.first("marcxml", since=when, part="books").records == []
            assert catalog.asked[-1] == {"verb": "ListRecords", "metadataPrefix": "marcxml", "set": "books",
                                         "from": "2026-12-02T04:00:00Z"}
            source.first("marcxml", since=when, by_second=False)
            assert catalog.asked[-1]["from"] == "2026-12-02"

    @pytest.mark.parametrize("formats, found", [
        ([("marc21", MARC), ("oai_dc", "x")], "marc21"), ([("mods", "y"), ("marcxml", "")], "marcxml"),
        ([("marc21", MARC), ("marcxml", MARC)], "marcxml"), ([("theirs", MARC + "/")], "theirs"), ([("oai_dc", "x")], None),
    ])
    def test_what_it_calls_marc(self, formats, found):
        catalog = Catalog(formats=formats)
        with listing(catalog):
            if found is None:
                with pytest.raises(SourceError, match="doesn't send MARC"):
                    Repository(catalog.url).marc()
            else:
                assert Repository(catalog.url).marc() == found

    @pytest.mark.parametrize("answer, said", [
        ((200, {}, "<html/>"), "isn't an OAI-PMH"), ((200, {}, "hello"), "isn't an OAI-PMH"), ((404, {}, ""), "nothing at that"),
        ((403, {}, ""), "wouldn't let us in"), ((500, {}, ""), "said 500"), ((503, {"Retry-After": "9999"}, ""), "said 503"),
        ((200, {}, '<OAI-PMH><error code="badArgument">No such set</error></OAI-PMH>'), "It said: No such set"),
        ((200, {}, '<OAI-PMH><error code="cannotDisseminateFormat"/></OAI-PMH>'), "doesn't send MARC"),
        ((302, {"Location": "/oai"}, ""), "somewhere else"),
    ])
    def test_what_goes_wrong(self, answer, said):
        catalog = Catalog()
        catalog.answers = [answer] * 10
        with listing(catalog), pytest.raises(SourceError, match=said):
            Repository(catalog.url).identify()

    def test_waits_when_asked_to(self, monkeypatch):
        waited = []
        monkeypatch.setattr(catalog_source.time, "sleep", waited.append)
        catalog = Catalog()
        catalog.answers = [(503, {"Retry-After": "7"}, ""), (503, {}, "")]
        with listing(catalog):
            assert Repository(catalog.url).identify().name == "Test library"
        assert waited == [7, 10]

    def test_a_password_goes_nowhere_else(self):
        first, second = Catalog(password=True), Catalog()
        with listing(first, second):
            first.answers = [(302, {"Location": "/elsewhere?verb=Identify"}, ""), (302, {"Location": second.url + "?verb=Identify"}, "")]
            Repository(first.url, user="us", password="s3cret").identify()
        assert [bool(a) for a in first.auths] == [True, True] and second.auths == [None]

    @pytest.mark.parametrize("url", ["http://127.0.0.1:1/x", "http://169.254.169.254/latest", "file:///etc/passwd"])
    def test_public_addresses_only(self, monkeypatch, url):
        monkeypatch.delenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES")
        with pytest.raises(SourceError, match="isn't one on the internet"):
            Repository(url).identify()

    def test_nor_by_being_sent_there(self, monkeypatch):
        catalog = Catalog()
        catalog.answers = [(302, {"Location": "http://169.254.169.254/latest"}, "")]
        seen = []
        real = catalog_source.validate_public_url

        def guard(url):
            seen.append(url)
            if len(seen) > 1:
                real(url)

        monkeypatch.delenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES")
        monkeypatch.setattr(catalog_source, "validate_public_url", guard)
        with listing(catalog), pytest.raises(SourceError, match="isn't one on the internet"):
            Repository(catalog.url).identify()
        assert len(seen) == 2


# ---------------------------------------------------------------------------

@pytest.fixture
def group(ill):  # noqa: F811
    """A group of libraries, with one connection: ``group.connect`` sets how it is copied."""
    ill.connection.config = {"host": "127.0.0.1", "port": 1, "database": "Default", "copies": "koha", "seconds": 2}
    ill.db.commit()
    ill.maple = add_library(ill, connector_instance_id=str(ill.connection.connector_instance_id), branch_codes=["M"])
    ill.oak = add_library(ill, "Oak Library", "OAK", connector_instance_id=str(ill.connection.connector_instance_id),
                          branch_codes=["O"])
    ill.id = ill.connection.connector_instance_id

    def connect(**config):
        ill.connection.config = {**ill.connection.config, **config}
        ill.db.commit()

    def harvest() -> IllHarvest:
        return ill.db.query(IllHarvest).filter_by(connector_instance_id=ill.id).populate_existing().one()

    def copied() -> list[str]:
        return sorted(a["title"] for (a,) in ill.db.query(IllRecord.about).filter_by(connector_instance_id=ill.id))

    def find(most=300, **what):
        hits, more = ill_shared.find(ill.db, ill.org.organization_id, ill_search.catalogs(ill.db, ill.org.organization_id),
                                     CatalogSearch(**what), most)
        results = ill_search.Results(CatalogSearch(**what))
        results.add(hits)
        ill.more = more
        return [t["title"] for t in results.titles()]

    ill.connect, ill.harvest, ill.copied, ill.find = connect, harvest, copied, find
    # Trying connections is another matter.
    ill.db.add(IllHarvest(connector_instance_id=ill.id, organization_id=ill.org.organization_id, status="off", checked_at=NOW))
    ill.db.commit()
    return ill


def later(monkeypatch, **by):
    now = library_time.now() + timedelta(**by)
    monkeypatch.setattr(library_time, "now", lambda: now)


class TestHarvest:
    def test_all_of_it_and_then_what_changed(self, group, monkeypatch):
        catalog = Catalog({"a": book("Alpha"), "b": book("Beta"), "c": book("Gamma"), "d": None})
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            assert ill_harvest.run(group.db) == {"copied": 1, "failed": 0, "read": 4, "tried": 0}
            assert group.copied() == ["Alpha", "Beta", "Gamma"]
            h = group.harvest()
            assert (h.status, h.records, h.read, h.full, h.without_copies, h.busy_until) == ("done", 3, 4, True, 0, None)
            assert not any("from" in x for x in catalog.asked)
            # Nothing is due till night.
            asked = len(catalog.asked)
            assert ill_harvest.run(group.db)["copied"] == 0 and len(catalog.asked) == asked

            catalog.records |= {"a": book("Alpha two"), "b": None, "e": book("Epsilon")}
            catalog.changed = {k: "2026-12-05T00:00:00Z" for k in "abe"}
            later(monkeypatch, days=1)
            assert ill_harvest.run(group.db)["copied"] == 1
            assert group.copied() == ["Alpha two", "Epsilon", "Gamma"]
            h = group.harvest()
            assert (h.full, h.read, h.records) == (False, 3, 3)
            # From when it began last time, by its own clock.
            assert [x["from"] for x in catalog.asked if "from" in x] == ["2026-12-01T06:00:00Z"]
            # And all of it, after a month.
            later(monkeypatch, days=31)
            ill_harvest.run(group.db)
            assert group.harvest().full and group.copied() == ["Alpha two", "Epsilon", "Gamma"]

    def test_all_of_it_where_deletions_are_not_said(self, group, monkeypatch):
        catalog = Catalog({"a": book("Alpha"), "b": book("Beta")}, deletes="transient")
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest.run(group.db)
            del catalog.records["a"]
            later(monkeypatch, days=1)
            ill_harvest.run(group.db)
        assert group.copied() == ["Beta"] and group.harvest().full

    def test_carried_on_with(self, group):
        catalog = Catalog({str(i): book(f"Title {i}") for i in range(7)})
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest.run(group.db, seconds=0.0)  # No time to begin.
            assert catalog.asked == []
            h = group.harvest()
            ill_harvest._work(group.db, h, 0)
            assert (h.status, h.read, h.busy_until) == ("running", 2, None) and h.token
            # Until it has finished, it isn't searched.
            assert group.find(title="title") == [] and not ill_search.catalogs(group.db, group.org.organization_id)[0].shared
            ill_harvest._work(group.db, h, 0)
            assert h.read == 4 and sum(x["verb"] == "Identify" for x in catalog.asked) == 1
            ill_harvest.run(group.db)
        assert (h.status, h.read, len(group.copied())) == ("done", 7, 7)

    def test_one_at_a_time(self, group):
        catalog = Catalog({"a": book("Alpha")})
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest._settle(group.db)
            h = group.harvest()
            h.busy_until = NOW + timedelta(minutes=1)
            group.db.commit()
            assert ill_harvest.run(group.db)["copied"] == 0
            # It hasn't been heard from.
            h.busy_until = NOW - timedelta(minutes=1)
            group.db.commit()
            assert ill_harvest.run(group.db)["copied"] == 1

    def test_failing_loses_nothing(self, group, monkeypatch):
        catalog = Catalog({str(i): book(f"Title {i}") for i in range(5)}, deletes="no")
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest.run(group.db)
            del catalog.records["0"]
            catalog.lost = True
            later(monkeypatch, days=1)
            assert ill_harvest.run(group.db)["failed"] == 1
            h = group.harvest()
            assert (h.status, h.message, len(group.copied()), h.token) == ("failed", "It lost our place in its list", 5, None)
            assert len(group.find(title="title")) == 5
            # Again in a while, and then, if it goes on, at night.
            assert h.next_at - library_time.now() == ill_harvest.AGAIN
            for n in (2, 3):
                later(monkeypatch, hours=2)
                ill_harvest.run(group.db)
                assert group.harvest().failures == n
            assert h.next_at - library_time.now() > timedelta(hours=3)
            catalog.lost = False
            later(monkeypatch, days=1)
            ill_harvest.run(group.db)
        assert (h.status, h.message, h.failures, len(group.copied())) == ("done", None, 0, 4)

    def test_something_unexpected(self, group, monkeypatch):
        catalog = Catalog({"a": book("Alpha")})
        monkeypatch.setattr(ill_shared, "row_of", lambda *_: 1 / 0)
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            assert ill_harvest.run(group.db)["failed"] == 1
        assert group.harvest().message == "Something went wrong reading it"

    def test_half_of_it_gone(self, group, monkeypatch):
        monkeypatch.setattr(ill_harvest, "FEW", 3)
        catalog = Catalog({str(i): book(f"Title {i}") for i in range(8)}, deletes="no", size=50)
        other = Catalog({"x": book("Another")}, deletes="no")
        with listing(catalog, other):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest.run(group.db)
            catalog.records = {k: v for k, v in catalog.records.items() if k < "3"}
            later(monkeypatch, days=1)
            ill_harvest.run(group.db)
            h = group.harvest()
            assert h.status == "failed" and "sent 3 titles, and had 8 before" in h.message and len(group.copied()) == 8
            # Somewhere else may have less.
            group.connect(harvest_url=other.url)
            ill_harvest.run(group.db)
        assert group.copied() == ["Another"] and group.harvest().status == "done"

    def test_read_another_way(self, group):
        catalog = Catalog({"a": marc("Alpha", fields=[koha("M"), ("852", {"b": "O"})])})
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest.run(group.db)
            row = group.db.query(IllRecord).one()
            assert [c["library"] for c in row.copies] == ["M"]
            group.connect(copies="marc")
            ill_harvest.run(group.db)
            group.db.refresh(row)
            assert [c["library"] for c in row.copies] == ["O"]
            # What doesn't change what is copied changes nothing.
            asked = len(catalog.asked)
            group.connect(seconds=5)
            ill_harvest.run(group.db)
        assert len(catalog.asked) == asked

    def test_at_night(self, group):
        group.org.timezone = "America/Los_Angeles"
        group.db.commit()
        here = library_time.zone(group.db, group.org.organization_id)
        times = [ill_harvest.tonight(group.db, group.org.organization_id, uuid.uuid4()).astimezone(here) for _ in range(40)]
        assert all(1 <= t.hour < 5 and t > library_time.now() and t - library_time.now() < timedelta(days=1) for t in times)
        assert len({t.hour for t in times}) > 1

    def test_no_longer_to_be(self, group):
        catalog = Catalog({"a": book("Alpha")})
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest.run(group.db)
            # Off: not searched, but kept.
            group.connection.status = "disabled"
            group.db.commit()
            ill_harvest.run(group.db)
            assert group.find(title="alpha") == [] and group.copied() == ["Alpha"]
            group.connection.status = "active"
            group.db.commit()
            assert group.find(title="alpha") == ["Alpha"]
            group.connect(harvest="none")
            assert group.find(title="alpha") == []
            ill_harvest.run(group.db)
            h = group.harvest()
            assert (group.copied(), h.status, h.records, h.succeeded_at) == ([], "off", 0, None)
            group.connect(harvest="oai")
            ill_harvest.run(group.db)
        assert group.copied() == ["Alpha"]

    def test_what_is_not_to_lend(self, group):
        catalog = Catalog({
            "a": book("Alpha"), "online": book("Beta", f008="990101s1999    xx      o     000 0 eng d"),
            "hidden": marc("Gamma", fields=[koha("M"), ("942", {"n": "1"})]),
            "gone": marc("Delta", leader="     dam a22      a 4500", fields=[koha("M")]), "empty": marc(""),
        }, size=9)
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url)
            ill_harvest.run(group.db)
            assert group.copied() == ["Alpha"] and group.harvest().left_out == 3
            # Nor, once it isn't.
            group.harvest().next_at = NOW
            catalog.records["a"] = catalog.records["hidden"]
            catalog.changed = {"a": "2027"}
            ill_harvest.run(group.db)
        assert group.copied() == []

    def test_a_file_on_the_web(self, group, monkeypatch):
        catalog = Catalog()
        with listing(catalog):
            group.connect(harvest="url", harvest_url=catalog.url, harvest_user="us", harvest_password="s3cret")
            catalog.answers = [(200, {}, mrc(book("Alpha"), book("Beta", number="2")))]
            ill_harvest.run(group.db)
            assert group.copied() == ["Alpha", "Beta"] and catalog.auths[0].startswith("Basic ")
            catalog.answers = [(200, {}, mrc(book("Alpha"), book("Gamma", number="3")))]
            later(monkeypatch, days=1)
            ill_harvest.run(group.db)
            assert group.copied() == ["Alpha", "Gamma"]
            catalog.answers = [(200, {}, "oh dear")]
            later(monkeypatch, days=1)
            ill_harvest.run(group.db)
        assert group.harvest().message == "The file isn't MARC records" and group.copied() == ["Alpha", "Gamma"]
        assert group.db.query(IllHarvestFile).count() == 0

    def test_many_records(self, group, monkeypatch):
        """More than are saved at once, some of them twice."""
        monkeypatch.setattr(ill_harvest, "BATCH", 4)
        group.connect(harvest="upload")
        data = mrc(*[book(f"Title {i}", number=str(i % 9)) for i in range(11)])
        ill_harvest.add_file(group.db, group.connection, "all.mrc", data, whole=True)
        group.db.commit()
        ill_harvest._settle(group.db)
        h = group.harvest()
        # With no time, four at a time, from where it had got to.
        for read in (4, 8):
            ill_harvest._work(group.db, h, 0)
            assert (h.read, h.status) == (read, "running")
        ill_harvest._work(group.db, h, 0)
        assert (h.read, h.status, h.records) == (11, "done", 9) and "Title 9" in group.copied()

    def test_connections_are_tried_once_a_day(self, group, monkeypatch):
        works = Library([marc("A history", fields=[koha("M")])])
        with serving(works):
            group.connect(port=works.port)
            broken = ConnectorInstance(
                organization_id=group.org.organization_id, name="Broken",
                connector_definition_id=group.definition.connector_definition_id,
                config={"host": "127.0.0.1", "port": 1, "database": "x"})
            group.db.add(broken)
            group.db.commit()
            assert ill_harvest.run(group.db)["tried"] == 1
            later(monkeypatch, days=1)
            assert ill_harvest.run(group.db)["tried"] == 2
            assert ill_harvest.run(group.db)["tried"] == 0
        assert (group.harvest().works, group.harvest().check_message) == (True, None)
        h = group.db.get(IllHarvest, broken.connector_instance_id, populate_existing=True)
        assert h.works is False and "Nothing answered" in h.check_message


class TestFinding:
    @pytest.fixture(autouse=True)
    def _copied(self, group):
        self.group = group
        records = [
            book("The hobbit, or, There and back again", "Tolkien, J. R. R.", "1", isbn=["9780547928227 (pbk.)"],
                 subjects=["Dragons", "Fiction"], summary="Bilbo Baggins goes on a journey."),
            book("Les misérables", "Hugo, Victor", "2", "O"), book("It", "King, Stephen", "3"),
            book("Dragons and dogs", "Baker, Ann", "4"), book("Hobbit", "Smith, B.", "5", leader="     cgm a22      a 4500"),
            book("The who", None, "6"), book("Nobody's", None, "7", "Z"),
            marc("Emma", "Austen, Jane", number="8", fields=[koha("M"), koha("O"), koha("O", **{"7": "1"})]),
        ]
        group.connect(harvest="upload")
        ill_harvest.add_file(group.db, group.connection, "all", mrc(*records), whole=True)
        group.db.commit()
        ill_harvest.run(group.db)

    @pytest.mark.parametrize("what, found", [
        ({"anywhere": "hobbit"}, ["Hobbit", "The hobbit, or, There and back again"]),
        ({"anywhere": "HOBBIT tolkien"}, ["The hobbit, or, There and back again"]),
        ({"anywhere": "baggins"}, ["The hobbit, or, There and back again"]),
        ({"anywhere": "journeys"}, ["The hobbit, or, There and back again"]),
        ({"title": "miserables"}, ["Les misérables"]), ({"title": "Les Misérables:"}, ["Les misérables"]),
        ({"anywhere": "it"}, ["It"]), ({"title": "the who"}, ["The who"]), ({"title": "dog"}, ["Dragons and dogs"]),
        ({"anywhere": "dragon"}, ["Dragons and dogs", "The hobbit, or, There and back again"]),
        ({"subject": "dragons"}, ["The hobbit, or, There and back again"]), ({"title": "tolkien"}, []),
        ({"author": "tolkien"}, ["The hobbit, or, There and back again"]), ({"author": "hobbit"}, []),
        ({"isbn": "0-547-92822-X"}, ["The hobbit, or, There and back again"]), ({"isbn": "9780547928227"}, ["The hobbit, or, There and back again"]),
        ({"isbn": "9780000000000"}, []), ({"title": "hobbit", "author": "smith"}, ["Hobbit"]),
        ({"anywhere": "hobbit & | ! ' \\ : * <-> king"}, []), ({"anywhere": "!!!"}, []), ({"title": "nobody's"}, []),
    ])
    def test_found_by(self, what, found):
        assert self.group.find(**what) == found

    def test_so_many(self):
        assert len(self.group.find(most=1, anywhere="hobbit")) == 1 and self.group.more
        assert len(self.group.find(most=2, anywhere="hobbit")) == 2 and not self.group.more

    def test_whose_copies(self):
        def held():
            hits, _ = ill_shared.find(self.group.db, self.group.org.organization_id,
                                      ill_search.catalogs(self.group.db, self.group.org.organization_id), CatalogSearch(title="emma"))
            return [(h.library.code, h.status, h.copies, h.checked) for x in hits for h in x.holdings]

        assert held() == [("MAPLE", "unknown", 1, False), ("OAK", "unknown", 2, False)]
        # As the directory says now.
        call(self.group.admin, "patch", f"{self.group.base}/libraries/{self.group.oak['library_id']}", {"branch_codes": ["X"]})
        assert held() == [("MAPLE", "unknown", 1, False)]

    def test_only_this_organizations(self):
        db, other = self.group.db, uuid.uuid4()
        catalogs = ill_search.catalogs(db, self.group.org.organization_id)
        assert ill_shared.find(db, other, catalogs, CatalogSearch(title="emma")) == ([], False)
        assert ill_search.catalogs(db, other) == []


class TestSearching:
    @pytest.fixture(autouse=True)
    def _copied(self, group):
        self.group = group
        group.connect(harvest="upload")
        self.records = [marc("Emma", "Austen, Jane", number="1", isbn=["9780000000002"], fields=[koha("M"), koha("O")]),
                        marc("Emma's dog", "Baker, Ann", number="2", fields=[koha("M")]),
                        marc("Emma again", number="3", fields=[koha("M", **{"7": "1"})])]
        ill_harvest.add_file(group.db, group.connection, "all", mrc(*self.records), whole=True)
        group.db.commit()
        ill_harvest.run(group.db)

    def _search(self, query="title=emma"):
        import json

        ill_search.forget()
        r = self.group.admin.get(f"{self.group.base}/search/stream?{query}")
        assert r.status_code == 200
        titles, out = {}, []
        for said in map(json.loads, r.text.splitlines()):
            titles.update((t["key"], t) for t in said["titles"])
            out.append({**said, "new": [t["title"] for t in said["titles"]], "titles": [titles[k] for k in said["order"]]})
        return out

    @staticmethod
    def _held(body):
        return {t["title"]: [(h["code"], h["status"], h["checked"]) for h in t["holdings"]] for t in body["titles"]}

    def test_at_once_and_then_whether_it_is_in(self):
        now = Library([
            marc("Emma", "Austen, Jane", number="1", isbn=["9780000000002"], fields=[koha("M", q="2026-12-30")]),
            marc("Emma's dog", "Baker, Ann", number="2", fields=[koha("M")]), marc("Emma's new one", number="9", fields=[koha("M")])])
        with serving(now):
            self.group.connect(port=now.port)
            first, *_, last = self._search()
        assert not first["done"] and first["searching"] == 1 and last["done"]
        assert self._held(first) == {
            "Emma": [("MAPLE", "unknown", False), ("OAK", "unknown", False)], "Emma's dog": [("MAPLE", "unknown", False)],
            "Emma again": [("MAPLE", "not_lent", False)]}
        assert self._held(last) == {
            # Oak's copy isn't there now: it was last night, and may be in.
            "Emma": [("OAK", "unknown", False), ("MAPLE", "out", True)], "Emma's dog": [("MAPLE", "available", True)],
            "Emma again": [("MAPLE", "not_lent", False)]}
        assert [t["title"] for t in first["titles"]] == [t["title"] for t in last["titles"]]
        # What hasn't changed isn't said again.
        assert set(first["new"]) == {"Emma", "Emma's dog", "Emma again"} and set(last["new"]) == {"Emma", "Emma's dog"}
        state, = last["catalogs"]
        assert (state["shared"], state["state"], state["found"], state["shown"], last["more"]) == (True, "found", 3, 3, False)
        # Asked once, by ISBN or title.
        assert now.sessions == 1

    def test_a_system_that_cannot_say_loses_nothing(self):
        *_, last = self._search()
        assert len(last["titles"]) == 3 and not any(h["checked"] for t in last["titles"] for h in t["holdings"])
        state, = last["catalogs"]
        assert (state["state"], state["found"]) == ("failed", 3) and "Nothing answered" in state["message"]

    def test_only_what_comes_first(self, monkeypatch):
        monkeypatch.setattr(ill_search, "CHECKED", 1)
        monkeypatch.setattr(ill_search.Results.to_check, "__defaults__", (1,))
        now = Library(self.records)
        with serving(now):
            self.group.connect(port=now.port)
            last = self._search()[-1]
            held = self._held(last)
            assert held["Emma"] == [("MAPLE", "available", True), ("OAK", "available", True)]
            assert held["Emma's dog"] == [("MAPLE", "unknown", False)]
            # Until it is looked at.
            monkeypatch.setattr(ill_search.Results.to_check, "__defaults__", (50,))
            key = next(t["key"] for t in last["titles"] if t["title"] == "Emma's dog")
            body = call(self.group.admin, "get", f"{self.group.base}/search/title?key={key}")
        assert [(h["code"], h["status"], h["checked"]) for h in body["holdings"]] == [("MAPLE", "available", True)]

    def test_editions_apart(self, monkeypatch):
        call(self.group.admin, "patch", f"{self.group.base}/settings", {"editions_apart": True})
        self.records += [marc("Emma", "Austen, Jane", number="4", year="2015", isbn=["9780000000019"], fields=[koha("O")])]
        ill_harvest.add_file(self.group.db, self.group.connection, "all", mrc(*self.records), whole=True)
        self.group.db.commit()
        ill_harvest.run(self.group.db)
        now = Library(self.records)

        def emmas(body):
            return sorted((t["year"], [(h["code"], h["checked"]) for h in t["holdings"]], len(t["key"]))
                          for t in body["titles"] if t["title"] == "Emma")

        with serving(now):
            self.group.connect(port=now.port)
            first, *_, last = self._search()
            assert emmas(first) == [(1999, [("MAPLE", False), ("OAK", False)], 28), (2015, [("OAK", False)], 28)]
            assert emmas(last) == [(1999, [("MAPLE", True), ("OAK", True)], 28), (2015, [("OAK", True)], 28)]
            # Looked at, each is itself.
            for title in last["titles"]:
                body = call(self.group.admin, "get", f"{self.group.base}/search/title?key={title['key']}")
                assert [(h["code"], h["checked"]) for h in body["holdings"]] == [
                    (h["code"], h["checked"]) for h in title["holdings"]], title["title"]

    def test_nothing_there_asks_nobody(self):
        only, = self._search("title=zebra")
        assert only["done"] and only["titles"] == [] and only["catalogs"][0]["state"] == "found"

    def test_beside_one_that_is_not_copied(self):
        live = Library([marc("Emma", "Austen, J.", number="7", fields=[koha("X")])])
        with serving(live):
            made = ConnectorInstance(
                organization_id=self.group.org.organization_id, name="Live",
                connector_definition_id=self.group.definition.connector_definition_id,
                config={"host": "127.0.0.1", "port": live.port, "database": "Default", "copies": "koha"})
            self.group.db.add(made)
            self.group.db.commit()
            add_library(self.group, "Elm Library", "ELM", connector_instance_id=str(made.connector_instance_id))
            last = self._search()[-1]
        assert last["titles"][0]["title"] == "Emma"
        assert self._held(last)["Emma"] == [("ELM", "available", True), ("MAPLE", "unknown", False), ("OAK", "unknown", False)]

    def test_one_that_is_never_asked(self):
        """Its copies are in or out as they were when it was copied."""
        self.group.connect(asked=False)
        # What was copied before didn't say.
        only, = self._search()
        assert only["done"] and only["catalogs"][0]["state"] == "found"
        assert self._held(only)["Emma"] == [("MAPLE", "unknown", True), ("OAK", "unknown", True)]
        # Nor is it seen to again by itself: there is no file to read.
        ill_harvest.run(self.group.db)
        records = [marc("Emma", "Austen, Jane", number="1", fields=[
            koha("M", q="2026-12-30"), koha("M", q="2026-12-20"), koha("O"), koha("O", q="2026-12-30")])]
        ill_harvest.add_file(self.group.db, self.group.connection, "all", mrc(*records), whole=True)
        self.group.db.commit()
        ill_harvest.run(self.group.db)
        only, = self._search()
        assert only["searching"] == 0 and [t["title"] for t in only["titles"]] == ["Emma"]
        oak, maple = only["titles"][0]["holdings"]
        assert [(h["code"], h["status"], h["copies"], h["available"], h["due"], h["checked"]) for h in (oak, maple)] == [
            ("OAK", "available", 2, 1, None, True), ("MAPLE", "out", 2, 0, "2026-12-20", True)]
        assert {h["as_of"] for h in (oak, maple)} == {NOW.isoformat()}
        body = call(self.group.admin, "get", f"{self.group.base}/search/title?key={only['titles'][0]['key']}")
        assert body["holdings"][0]["status"] == "available" and body["holdings"][0]["as_of"]
        # Asked again, it says itself.
        self.group.connect(asked=True)
        *_, last = self._search()
        assert {(h["status"], h["as_of"]) for h in last["titles"][0]["holdings"]} == {("unknown", None)}

    def test_one_never_asked_nor_copied(self):
        self.group.db.query(IllHarvest).update({"succeeded_at": None})
        self.group.connect(asked=False)
        *_, last = self._search()
        state, = last["catalogs"]
        assert last["titles"] == [] and state["state"] == "failed" and "hasn't been copied yet" in state["message"]

    def test_what_title(self):
        for key in ("", "x", "z" * 24, "0" * 25, "0" * 24 + "201a", "0" * 24 + "2015 "):
            call(self.group.admin, "get", f"{self.group.base}/search/title?key={key}", status=422)
        assert call(self.group.admin, "get", f"{self.group.base}/search/title?key={'0' * 24}") == {"holdings": []}
        other, _ = person(self.group, ["connectors.view"])
        call(other, "get", f"{self.group.base}/search/title?key={'0' * 24}", status=403)


class TestApi:
    def _one(self, group):
        body = call(group.admin, "get", f"{group.base}/catalogs")
        return next(c for c in body["items"] if c["connector_instance_id"] == str(group.id))

    def _upload(self, group, data, status=200, who=None, **form):
        r = (who or group.admin).post(f"{group.base}/catalogs/{group.id}/file", data=form,
                                      files={"file": ("all.mrc", data, "application/marc")})
        assert r.status_code == status, r.text
        return r.get_json()

    def test_how_it_is_going(self, group):
        c = self._one(group)
        assert (c["harvest"], c["status"], c["shared"], c["divided"], c["libraries"], c["works"]) == (
            "none", "off", False, True, ["Maple Public Library", "Oak Library"], None)
        call(group.admin, "post", f"{group.base}/catalogs/{group.id}/copy", {}, 409)
        catalog = Catalog({"a": book("Alpha"), "b": marc("Beta")})
        with listing(catalog):
            group.connect(harvest="oai", harvest_url=catalog.url, harvest_password="s3cret")
            assert self._one(group)["status"] == "waiting"
            ill_harvest.run(group.db)
            c = self._one(group)
            assert (c["status"], c["records"], c["without_copies"], c["shared"]) == ("done", 2, 1, True)
            assert c["succeeded_at"] and c["next_at"] and "s3cret" not in str(c)
            assert call(group.admin, "post", f"{group.base}/catalogs/{group.id}/copy", {})["status"] == "waiting"
            assert ill_harvest.run(group.db)["copied"] == 1

    def test_files(self, group):
        self._upload(group, mrc(book("Alpha")), 409)
        group.connect(harvest="upload")
        call(group.admin, "post", f"{group.base}/catalogs/{group.id}/copy", {}, 409)
        for bad, said in ((b"hello", "isn't MARC"), (b"", "empty")):
            assert said in str(self._upload(group, bad, 422))
        c = self._upload(group, mrc(book("Alpha"), book("Beta", number="2")))
        assert (c["status"], c["files"]) == ("waiting", ["all.mrc"])
        # Another in its place, before it has been read.
        self._upload(group, mrc(book("Gamma", number="3"), book("Delta", number="4")))
        self._upload(group, mrc(book("Epsilon", number="5"), marc("Delta", number="4", leader="     dam a22      a 4500")), whole="false")
        assert ill_harvest.run(group.db)["copied"] == 1
        assert group.copied() == ["Epsilon", "Gamma"]
        assert (self._one(group)["files"], self._one(group)["status"], self._one(group)["next_at"]) == ([], "done", None)

    def test_too_large(self, group, monkeypatch):
        from app.fastapi_app.routers import ill_catalogs

        monkeypatch.setattr(ill_catalogs, "MOST_BYTES", 10)
        group.connect(harvest="upload")
        self._upload(group, mrc(book("Alpha")), 413)

    def test_who_may(self, group):
        group.connect(harvest="upload")
        for keys in (["ill.view", "ill.request"], ["connectors.edit"]):
            who, _ = person(group, keys)
            call(who, "get", f"{group.base}/catalogs", status=403)
            call(who, "post", f"{group.base}/catalogs/{group.id}/copy", {}, 403)
            self._upload(group, mrc(book("Alpha")), 403, who=who)
        who, _ = person(group, ["ill.manage"])
        call(who, "get", f"{group.base}/catalogs")
        call(group.admin, "post", f"{group.base}/catalogs/{uuid.uuid4()}/copy", {}, 404)

    @pytest.mark.parametrize("config, ok", [
        ({"harvest": "oai", "harvest_url": "https://x.example.org/oai"}, True), ({"harvest": "none", "harvest_url": "zzz"}, True),
        ({"harvest": "upload"}, True), ({"harvest": "oai"}, False), ({"harvest": "url", "harvest_url": "ftp://x.org/a"}, False),
        ({"harvest": "oai", "harvest_url": "https://a:b@x.org/"}, False), ({"harvest": "oai", "harvest_url": "https://[x"}, False),
        ({"harvest": "sometimes"}, False),
    ])
    def test_settings(self, config, ok):
        config = {"host": "x.example.org", "port": 210, "database": "d", **config}
        if ok:
            library_system.check_config(config)
        else:
            with pytest.raises(library_system.LibrarySystemError):
                library_system.check_config(config)

    def test_tried_before_it_is_saved(self):
        z = Library([marc("A history", fields=[koha("M")])])
        good, poor, bad = Catalog({"a": book("Alpha")}), Catalog({"a": marc("Alpha")}, deletes="no"), Catalog()

        def tried(catalog, how="oai"):
            return asyncio.run(library_system.try_connection({
                "host": "127.0.0.1", "port": z.port, "database": "Default", "copies": "koha", "harvest": how,
                "harvest_url": catalog.url}))

        with serving(z), listing(good, poor, bad):
            found = tried(good)
            assert found["ok"] and found["harvest"] == {"ok": True, "message": "Its catalog can be copied: 1 records."}
            assert "every night" in tried(poor)["harvest"]["message"] and "don't say what copies" in tried(poor)["harvest"]["message"]
            assert tried(bad)["harvest"]["ok"] is False and "harvest" not in tried(bad, "upload")
            good.answers = [(200, {}, mrc(book("Alpha")))]
            assert tried(good, "url")["harvest"]["ok"]
            good.answers = [(200, {}, "nope")]
            assert tried(good, "url")["harvest"] == {"ok": False, "message": "The file isn't MARC records"}
