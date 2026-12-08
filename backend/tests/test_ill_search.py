"""Interlibrary loan: searching every library at once (services/ill_search.py,
routers/ill_search.py).

Invariants under test:
  * every lending library's catalog is asked at once; a library that has left,
    doesn't lend, has no connection or one that is off isn't;
  * a slow or broken library is named, with why, and loses nobody else's
    answer; hearing from each as it answers;
  * the same title, author and format is one title, whatever the edition,
    punctuation, accents or case; different formats are different titles;
    what is read on a screen is left out;
  * copies are the library's whose code they carry, or whose catalog it is;
    copies nobody in the directory owns are left out; a title a library has
    more than once counts once;
  * whether it is in: in if any copy is, out (and due when) if all that are
    lent are, and not known if that isn't said;
  * what was asked for by name comes first;
  * a system is asked only so many things at once, and not the same thing
    twice in two minutes, unless its settings change;
  * whoever stops listening stops the search.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid

import pytest

from app.connectors.core.library_system import CatalogSearch
from app.services import ill_search
from app.services.ill_search import Catalog, Lender
from tests.conftest import AuthenticatedClient
from tests.test_ill_libraries import add_library, call, ill, person  # noqa: F401
from tests.z3950_library import Library, koha, marc, serving


@pytest.fixture(autouse=True)
def _here(monkeypatch):
    monkeypatch.setenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES", "true")
    ill_search.forget()
    yield
    ill_search.forget()


def catalog(library, *lenders, name="Catalog", **config):
    """A catalog, its libraries given as a name or (name, codes)."""
    made = [Lender(x if isinstance(x, str) else x[0], x if isinstance(x, str) else x[0],
                   x if isinstance(x, str) else x[0], () if isinstance(x, str) else tuple(x[1])) for x in lenders]
    return Catalog(name, name, {"host": "127.0.0.1", "port": library.port, "database": "Default", "copies": "koha",
                                **config}, tuple(made))


def run(catalogs, count=25, **what):
    async def go():
        return [x async for x in ill_search.run(catalogs, CatalogSearch(**what), count)]

    return asyncio.run(go())


def titles(catalogs, **what):
    return run(catalogs, **what)[-1]["titles"]


def held(title):
    return [(h["library"], h["status"], h["available"], h["copies"]) for h in title["holdings"]]


class TestTogether:
    def test_the_same_title_is_one(self):
        one = Library([marc("Les misérables /", "Hugo, Victor, 1802-1885.", number="1", year="1998", isbn=["9780451525260"],
                            fields=[koha("X")])])
        two = Library([marc("Les Miserables", "Hugo, V.", number="9", year="2013", summary="Jean Valjean.",
                            subtitle="a novel", fields=[koha("X", q="2026-12-24")])])
        with serving(one, two):
            found = titles([catalog(one, "Maple", name="a"), catalog(two, "Oak", name="b")], title="les")
        assert len(found) == 1
        t = found[0]
        assert (t["title"], t["year"], t["first_year"], t["summary"], t["isbns"], t["libraries"], t["available_at"]) == (
            "Les Miserables", 2013, 1998, "Jean Valjean", ["9780451525260"], 2, 1)
        assert held(t) == [("Maple", "available", 1, 1), ("Oak", "out", 0, 1)]
        assert t["holdings"][1]["due"] == "2026-12-24"
        assert [h["record_id"] for h in t["holdings"]] == ["1", "9"]

    @pytest.mark.parametrize("a, b, same", [
        (("The Hobbit", "Tolkien, J. R. R."), ("Hobbit", "Tolkien, John Ronald Reuel, 1892-1973"), True),
        (("Pride & prejudice", "Austen, Jane"), ("Pride and prejudice :", "Austen, Jane, 1775-1817."), True),
        (("It's here", "A, B"), ("It’s here", "A, B"), True),
        (("Trees", "Smith, John"), ("Trees", "Jones, John"), False),
        (("Trees", "Smith, John"), ("Trees today", "Smith, John"), False),
        (("A", "B, C"), ("A", "B, C"), True),
    ])
    def test_which_are_the_same(self, a, b, same):
        keys = [ill_search.title_key(t, author, "book") for t, author in (a, b)]
        assert (keys[0] == keys[1]) is same

    def test_formats(self):
        dvd, bluray = "vd cvaizq", "vd csaizq"
        records = {
            "book": marc("Emma x"),
            "large_print": marc("Emma x", f008="990101s1999    xx      d     000 0 eng d"),
            "braille": marc("Emma x", f008="990101s1999    xx      f     000 0 eng d"),
            "ebook": marc("Emma x", f008="990101s1999    xx      o     000 0 eng d"),
            "audiobook": marc("Emma x", leader="     cim a22      a 4500"),
            "music": marc("Emma x", leader="     cjm a22      a 4500"),
            "eaudio": marc("Emma x", leader="     cim a22      a 4500", fields=[("338", {"a": "online resource", "b": "cr"})]),
            "dvd": marc("Emma x", leader="     cgm a22      a 4500", f007=dvd),
            "bluray": marc("Emma x", leader="     cgm a22      a 4500", f007=bluray),
            "video": marc("Emma x", leader="     cgm a22      a 4500"),
            "evideo": marc("Emma x", leader="     cgm a22      a 4500", f007="cr nna"),
            "periodical": marc("Emma x", leader="     cas a22      a 4500"),
            "score": marc("Emma x", leader="     ccm a22      a 4500"),
            "map": marc("Emma x", leader="     cem a22      a 4500"),
            "software": marc("Emma x", leader="     cmm a22      a 4500"),
            "kit": marc("Emma x", leader="     com a22      a 4500"),
            "object": marc("Emma x", leader="     crm a22      a 4500"),
        }
        assert {k: ill_search.format_of(r) for k, r in records.items()} == {k: k for k in records}
        assert set(records) <= set(ill_search.FORMATS)
        for r in records.values():
            r.add_field(*marc("x", fields=[koha("X")]).get_fields("952"))
        library = Library(records.values())
        with serving(library):
            found = titles([catalog(library, "Maple")], title="emma")
        # One title each, but for what is read on a screen.
        assert {t["format"] for t in found} == set(records) - ill_search.ONLINE_FORMATS
        assert len(found) == len(records) - 3

    def test_whose_copies(self):
        shared = Library([
            marc("Emma", number="1", fields=[koha("mpl", barcode="1"), koha("MPL", barcode="2", q="2026-12-24"),
                                             koha("OAK2", q="2026-12-30"), koha("OAK", q="2026-12-26"), koha("GONE")]),
            marc("Persuasion", number="2", fields=[koha("GONE")]),
            marc("Emma", number="3", fields=[koha("OAK", **{"7": "1"})]),
        ])
        with serving(shared):
            found = titles([catalog(shared, ("Maple", ["mpl"]), ("Oak", ["oak", "oak2"]))], anywhere="emma")
            assert [(t["title"], held(t)) for t in found] == [
                ("Emma", [("Maple", "available", 1, 2), ("Oak", "out", 0, 3)])]
            assert found[0]["holdings"][1]["due"] == "2026-12-26"
            # Its whole catalog, whatever its copies are marked.
            assert [t["title"] for t in titles([catalog(shared, "Maple")], anywhere="persuasion")] == ["Persuasion"]
            assert titles([catalog(shared, ("Maple", ["mpl"]))], anywhere="persuasion") == []

    def test_copies_not_said(self):
        library = Library([marc("Emma"), marc("Persuasion", fields=[("852", {"b": "X", "h": "813"})])])
        with serving(library):
            for title, call_number in (("emma", None), ("persuasion", "813")):
                t, = titles([catalog(library, "Maple", copies="marc")], title=title)
                assert held(t) == [("Maple", "unknown", 0, 1)] and t["holdings"][0]["call_number"] == call_number
            # Nobody can say which of them has it.
            assert titles([catalog(library, ("Maple", ["m"]), ("Oak", ["o"]), copies="marc")], title="emma") == []

    def test_not_lent(self):
        library = Library([marc("Emma", fields=[koha("X", **{"7": "1"})])])
        with serving(library):
            t, = titles([catalog(library, "Maple")], title="emma")
        assert held(t) == [("Maple", "not_lent", 0, 1)] and t["available_at"] == 0

    def test_editions_apart(self):
        a = Library([marc("Emma", "Austen, Jane", year="1999", fields=[koha("M")]),
                     marc("Emma", "Austen, Jane", number="2", year="2015", fields=[koha("M")])])
        b = Library([marc("Emma", "Austen, Jane", year="1999", fields=[koha("M")])])

        async def found(apart):
            *_, last = [x async for x in ill_search.run(
                [catalog(a, "Maple", name="A"), catalog(b, "Oak", name="B")], CatalogSearch(title="emma"), apart=apart)]
            return sorted((t["first_year"], t["year"], [h["library"] for h in t["holdings"]]) for t in last["titles"])

        with serving(a), serving(b):
            assert asyncio.run(found(False)) == [(1999, 2015, ["Maple", "Oak"])]
            # Though what they answered is kept.
            assert asyncio.run(found(True)) == [(1999, 1999, ["Maple", "Oak"]), (2015, 2015, ["Maple"])]
            assert asyncio.run(found(False)) == [(1999, 2015, ["Maple", "Oak"])]
        assert (a.sessions, b.sessions) == (1, 1)

    def test_what_was_asked_for_by_name_first(self):
        library = Library([marc(t, fields=[koha("X")], number=str(i)) for i, t in enumerate(
            ["Reading Emma", "Emma and Werther", "Emma"])])
        with serving(library):
            for what in ({"title": "Emma"}, {"anywhere": "emma"}):
                assert [t["title"] for t in titles([catalog(library, "Maple")], **what)] == [
                    "Emma", "Emma and Werther", "Reading Emma"]


class TestAsking:
    def test_a_library_at_a_time_as_they_answer(self):
        quick, slow, broken = (Library([marc("Emma", fields=[koha("X")])]),
                               Library([marc("Persuasion emma", fields=[koha("X")])], delay=0.2), Library([], refuse=True))
        with serving(quick, slow, broken):
            heard = run([catalog(quick, "Maple", name="quick"), catalog(slow, "Oak", name="slow"),
                         catalog(broken, "Elm", name="broken")], anywhere="emma")
        assert [(len(x["titles"]), x["done"]) for x in (heard[0], heard[-1])] == [(0, False), (2, True)]
        assert [x["searching"] for x in heard][0] == 3 and heard[-1]["searching"] == 0
        # Before the slow one answered, there was already something to read.
        assert any(len(x["titles"]) == 1 and not x["done"] for x in heard)
        states = {c["name"]: (c["state"], c["found"], bool(c["message"])) for c in heard[-1]["catalogs"]}
        assert states == {"quick": ("found", 1, False), "slow": ("found", 1, False), "broken": ("failed", 0, True)}

    def test_at_once_not_one_by_one(self):
        libraries = [Library([marc("Emma", fields=[koha("X")])], delay=0.15) for _ in range(12)]
        with serving(*libraries):
            started = time.monotonic()
            t, = titles([catalog(x, f"L{i}", name=f"c{i}") for i, x in enumerate(libraries)], title="emma")
            assert time.monotonic() - started < 2
        assert t["libraries"] == 12

    def test_too_slow(self):
        slow = Library([marc("Emma")], delay=5)
        with serving(slow):
            # Its time limit is at least two seconds; here, less.
            heard = run([catalog(slow, "Oak", seconds=0.3)], title="emma")
        assert heard[-1]["catalogs"][0]["state"] == "failed" and "took more than" in heard[-1]["catalogs"][0]["message"]

    def test_so_many_at_once(self):
        library = Library([marc("Emma", fields=[koha("X")])], delay=0.03)

        async def crowd():
            c = catalog(library, "Maple", at_once=2)
            await asyncio.gather(*(ill_search.ask(c, CatalogSearch(anywhere=f"emma {i}")) for i in range(10)))

        with serving(library):
            asyncio.run(crowd())
        assert library.sessions == 10 and library.most_connected <= 3  # One may still be hanging up.

    def test_not_the_same_twice(self):
        library = Library([marc("Emma", fields=[koha("X")])])
        with serving(library):
            c = catalog(library, "Maple")
            for _ in range(3):
                assert len(titles([c], title="emma")) == 1
            assert library.sessions == 1
            titles([c], title="emma", count=50)
            titles([catalog(library, "Maple", user="someone")], title="emma")
            titles([catalog(library, "Oak")], title="emma")
            assert library.sessions == 4

    def test_stops_when_nobody_listens(self):
        slow = Library([marc("Emma")], delay=30)

        async def go():
            heard = ill_search.run([catalog(slow, "Oak", seconds=60)], CatalogSearch(title="emma"))
            async for _ in heard:
                break
            await heard.aclose()
            await asyncio.sleep(0.05)
            return [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]

        with serving(slow):
            assert asyncio.run(go()) == []

    def test_nobody_to_ask(self):
        heard = run([], title="emma")
        assert len(heard) == 1 and heard[0]["done"] is True


@pytest.mark.usefixtures("ill")
class TestApi:
    def _connect(self, ill, library, name="Koha", **config):  # noqa: F811
        from app.models import ConnectorInstance

        made = ConnectorInstance(
            organization_id=ill.org.organization_id, connector_definition_id=ill.definition.connector_definition_id,
            name=name, config={"host": "127.0.0.1", "port": library.port, "database": "Default", "copies": "koha", **config})
        ill.db.add(made)
        ill.db.commit()
        return made

    def test_searches_the_directory(self, ill):  # noqa: F811
        library = Library([marc("Emma", "Austen, Jane", fields=[koha("M"), koha("O"), koha("Z")])])
        with serving(library):
            connection = str(self._connect(ill, library).connector_instance_id)
            maple = add_library(ill, connector_instance_id=connection, branch_codes=["M"])
            oak = add_library(ill, "Oak Library", "OAK", connector_instance_id=connection, branch_codes=["O"])
            add_library(ill, "Elm Library", "ELM")  # Not connected.

            def holders(query="title=emma"):
                ill_search.forget()
                body = call(ill.admin, "get", f"{ill.base}/search?{query}")
                return [[h["code"] for h in t["holdings"]] for t in body["titles"]]

            assert holders() == [["MAPLE", "OAK"]]
            assert holders("q=austen&title=emma&author=austen") == [["MAPLE", "OAK"]]
            # One library's catalog: its neighbours in it still have theirs.
            assert holders(f"title=emma&library={maple['library_id']}") == [["MAPLE", "OAK"]]
            assert holders(f"title=emma&library={uuid.uuid4()}") == []
            for change in ({"lends": False}, {"is_active": False}):
                call(ill.admin, "patch", f"{ill.base}/libraries/{oak['library_id']}", change)
                assert holders() == [["MAPLE"]]
                call(ill.admin, "patch", f"{ill.base}/libraries/{oak['library_id']}", {"lends": True, "is_active": True})
            r = ill.admin.patch(f"/api/connector-instances/{connection}", data=json.dumps({"status": "disabled"}),
                                content_type="application/json")
            assert r.status_code == 200 and holders() == []

    def test_streamed(self, ill):  # noqa: F811
        library = Library([marc("Emma", fields=[koha("M")])])
        with serving(library):
            add_library(ill, connector_instance_id=str(self._connect(ill, library).connector_instance_id))
            r = ill.admin.get(f"{ill.base}/search/stream?title=emma")
            assert r.status_code == 200
            lines = [json.loads(x) for x in r.text.splitlines()]
        assert [x["done"] for x in lines] == [False, True] and lines[-1]["titles"][0]["title"] == "Emma"

    def test_nothing_secret_is_said(self, ill):  # noqa: F811
        library = Library([], refuse=True)
        with serving(library):
            add_library(ill, connector_instance_id=str(
                self._connect(ill, library, user="madrona", password="s3cret").connector_instance_id))
            body = json.dumps(call(ill.admin, "get", f"{ill.base}/search?title=emma"))
        assert "s3cret" not in body and "127.0.0.1" not in body and "didn't accept" in body

    def test_who_may(self, ill):  # noqa: F811
        viewer, _ = person(ill, ["ill.view"])
        call(viewer, "get", f"{ill.base}/search?title=emma")
        other, _ = person(ill, ["connectors.view"])
        call(other, "get", f"{ill.base}/search?title=emma", status=403)
        call(other, "get", f"{ill.base}/search/stream?title=emma", status=403)
        r = AuthenticatedClient(ill.client, "nonsense").get(f"{ill.base}/search?title=emma")
        assert r.status_code == 401

    def test_something_to_look_for(self, ill):  # noqa: F811
        for path in ("search", "search/stream"):
            for query in ("", "?title=%20", "?count=0", "?count=1000", f"?q={'x' * 400}"):
                call(ill.admin, "get", f"{ill.base}/{path}{query}", status=422)
