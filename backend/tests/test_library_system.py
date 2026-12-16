"""The Library system type of connection (connectors/core/library_system.py) and the
Z39.50 client it searches with (z3950/client.py).

Invariants under test:
  * the client finds and reads records, as many as are asked for however few
    the server sends at once, in MARC 21, MARCXML and OPAC; from a server
    that sends indefinite lengths; signing in where that is wanted; falling
    back to MARC 21 where a format isn't to be had;
  * what goes wrong says what, in words for staff: no such server, nothing
    there, not Z39.50, turned away, hung up, too slow, an unknown database;
  * it connects to public addresses only, unless the server is set to allow
    others;
  * a search is every word of everything given; an ISBN in either form; one
    "anywhere" of a system that can't is asked of title, author and subject;
  * copies are read as each system marks them: Koha's 952, Alma's AVA, MARC
    852 and 876, OPAC holdings, a field of the library's choosing;
  * a connection's settings are checked when it is made and changed, and can
    be tried out; its password stays secret, and isn't sent to a server it
    wasn't given for;
  * the migration registers the type as the code defines it.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import pathlib
import time

import pytest

from app.connectors.core import library_system as ls
from app.connectors.core.library_system import CatalogSearch
from app.z3950 import ber, client, protocol
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions
from tests.sip2_library import Cards
from tests.z3950_library import Library, indefinitely, koha, marc, serving


@pytest.fixture(autouse=True)
def _here(monkeypatch):
    """The libraries these tests connect to are on this machine."""
    monkeypatch.setenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES", "true")


def _config(library, **more):
    return {"host": "127.0.0.1", "port": library.port, "database": "Default", "copies": "koha", **more}


def _search(config, **what):
    return asyncio.run(ls.search_catalog(config, CatalogSearch(**what), count=what.pop("count", 25)))


def _titles(found):
    return [r.record["245"]["a"] for r in found.records]


WALDEN = marc("Walden", "Thoreau, Henry David", number="1", isbn=["9780691096124"], subjects=["Nature"],
              fields=[koha("MAIN")])
POND = marc("The pond", "Thoreau, Henry David", number="2", fields=[koha("MAIN")])
CHANGES = marc("Changes in the land", "Cronon, William", number="3", subjects=["Nature"], fields=[koha("MAIN")])


class TestClient:
    def _find(self, library, query=None, *, syntax="usmarc", seconds=5, count=25, start=1, **target):
        return asyncio.run(client.find(
            client.Target("127.0.0.1", library.port, "Default", syntax, **target),
            query or client.words(client.ANY, "thoreau"), seconds=seconds, count=count, start=start))

    @pytest.mark.parametrize("syntax", ["usmarc", "marcxml", "opac"])
    def test_finds_and_reads(self, syntax):
        library = Library([WALDEN, POND, CHANGES])
        with serving(library):
            found = self._find(library, syntax=syntax)
        assert found.count == 2
        assert [ls.read(r, {}).record["245"]["a"] for r in found.records] == ["Walden", "The pond"]

    def test_as_many_as_asked_however_few_come_at_once(self):
        library = Library([marc(f"Thoreau {i}", "Thoreau, Henry", number=str(i)) for i in range(60)], batch=7)
        with serving(library):
            found = self._find(library, count=40)
            assert found.count == 60 and len(found.records) == 40
            assert len(self._find(library, count=40, start=41).records) == 20
            assert self._find(library, count=40, start=61).records == []
            assert self._find(library, count=0).records == []

    def test_indefinite_lengths(self):
        library = Library([WALDEN, POND], indefinite=True)
        with serving(library):
            assert len(self._find(library).records) == 2
            assert len(self._find(library, syntax="opac").records) == 2

    def test_indefinite_lengths_only_where_asked_for(self):
        data = indefinitely(ber.constructed(ber.CONTEXT, 20, ber.ctx_int(5, 1), ber.constructed(ber.CONTEXT, 6, ber.ctx_int(1, 2))))
        with pytest.raises(ber.BerError):
            ber.decode_all(data)
        node = ber.decode_all(data, indefinite=True)
        assert node.ctx(5).int() == 1 and node.ctx(6).ctx(1).int() == 2
        for cut in range(len(data)):
            assert ber.answer_size(data[:cut]) is None
        assert ber.answer_size(data + b"more") == len(data)

    def test_falls_back_to_marc(self):
        library = Library([WALDEN], no_syntax=[protocol.MARCXML, client.OPAC])
        with serving(library):
            for syntax in ("marcxml", "opac"):
                assert [r.syntax for r in self._find(library, syntax=syntax).records] == [protocol.USMARC]

    def test_signing_in(self):
        library = Library([WALDEN], password="s3cret")
        with serving(library):
            assert self._find(library, user="madrona", password="s3cret").count == 1
            for wrong in ({}, {"user": "madrona", "password": "other"}):
                with pytest.raises(client.Z3950Error) as error:
                    self._find(library, **wrong)
                assert error.value.kind == "refused" and "user name and password" in error.value.message

    @pytest.mark.parametrize("how, kind, said", [
        ({"refuse": True}, "refused", "didn't accept the connection"),
        ({"hang_up": True}, "protocol", "closed the connection"),
        ({"garbage": True}, "protocol", "isn't a Z39.50 server"),
        ({"delay": 3}, "timeout", "took more than 0.5 seconds"),
        ({"database": "other"}, "diagnostic", "There is no catalog of that name there"),
    ])
    def test_what_goes_wrong_says_what(self, how, kind, said):
        library = Library([WALDEN], **how)
        with serving(library), pytest.raises(client.Z3950Error) as error:
            self._find(library, seconds=0.5)
        assert error.value.kind == kind and said in error.value.message

    def test_nothing_there(self):
        library = Library([])
        with serving(library):
            port = library.port
        with pytest.raises(client.Z3950Error) as error:
            asyncio.run(client.find(client.Target("127.0.0.1", port), client.Term(4, "x")))
        assert error.value.kind == "unreachable" and "Nothing answered" in error.value.message
        with pytest.raises(client.Z3950Error) as error:
            asyncio.run(client.find(client.Target("no-such-library.invalid"), client.Term(4, "x")))
        assert error.value.kind == "address" and "There is no server called" in error.value.message

    @pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "10.1.2.3", "192.168.0.1", "169.254.169.254", "::1"])
    def test_public_addresses_only(self, monkeypatch, host):
        monkeypatch.delenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES")
        library = Library([WALDEN])
        with serving(library), pytest.raises(client.Z3950Error) as error:
            asyncio.run(client.find(client.Target(host, library.port), client.Term(4, "x")))
        assert error.value.kind == "address" and "isn't a public address" in error.value.message
        assert library.sessions == 0


class TestSearching:
    def test_everything_given_must_be_found(self):
        library = Library([WALDEN, POND, CHANGES])
        with serving(library):
            config = _config(library)
            assert _titles(_search(config, anywhere="nature")) == ["Walden", "Changes in the land"]
            assert _titles(_search(config, anywhere="nature thoreau")) == ["Walden"]
            assert _titles(_search(config, subject="nature", author="Cronon, William;")) == ["Changes in the land"]
            assert _titles(_search(config, title="“The pond”")) == ["The pond"]
            assert _titles(_search(config, isbn="978-0-691-09613-1")) == []
            assert _titles(_search(config, isbn="978-0-691-09612-4")) == ["Walden"]
            assert _search(config, anywhere=" ; ").count == 0

    def test_isbns_in_either_form(self):
        ten, thirteen = "0306406152", "9780306406157"
        assert ls.isbn_forms("0-306-40615-2") == [ten, thirteen]
        assert ls.isbn_forms("978-0-306-40615-7") == [thirteen, ten]
        assert ls.isbn_forms("080442957X") == ["080442957X", "9780804429573"]
        assert ls.isbn_forms("9791234567896") == ["9791234567896"]
        assert ls.isbn_forms("") == []
        library = Library([marc("A", isbn=[ten]), marc("B", isbn=[thirteen])])
        with serving(library):
            assert _titles(_search(_config(library), isbn=ten)) == ["A", "B"]

    def test_a_system_that_cannot_search_anywhere(self):
        library = Library([WALDEN, POND, CHANGES], no_use=[client.ANY])
        with serving(library):
            assert sorted(_titles(_search(_config(library), anywhere="nature"))) == ["Changes in the land", "Walden"]
            assert _titles(_search(_config(library), anywhere="cronon", title="land")) == ["Changes in the land"]
        refuses = Library([WALDEN], no_use=[client.SUBJECT])
        with serving(refuses), pytest.raises(client.Z3950Error) as error:
            _search(_config(refuses), subject="nature")
        assert "can't search by that" in error.value.message

    @pytest.mark.parametrize("style, terms", [("each_word", ["changes", "land"]), ("word_list", ["changes land"]),
                                              ("phrase", ["changes land"])])
    def test_asked_as_the_system_likes(self, style, terms):
        library = Library([CHANGES])
        with serving(library):
            assert _titles(_search(_config(library, search_style=style), title="changes land")) == ["Changes in the land"]
        asked: list = []

        def walk(node):
            apt = node.ctx(102) if node.tag == 0 else None
            if apt is not None:
                asked.append((apt.ctx(45).text(), [e.ctx(121).int() for e in apt.ctx(44).children if e.ctx(120).int() == 4]))
            else:
                for c in node.children[:2]:
                    walk(c)

        walk(library.searches[0])
        assert [t for t, _ in asked] == terms
        assert asked[0][1] == {"each_word": [], "word_list": [6], "phrase": [1]}[style]


class TestCopies:
    def _copies(self, record, kind, **config):
        raw = client.RawRecord(protocol.USMARC, record.as_marc(), config.pop("holdings", []))
        return ls.read(raw, {"copies": kind, **config}).copies

    def test_koha(self):
        record = marc("W", fields=[
            koha("MAIN", "813 A", "1"),
            koha("MAIN", "813 A", "2", q="2026-12-24"),
            koha("EAST", "813 B", "3", **{"1": "2"}),
            koha("EAST", "813 B", "4", **{"7": "1"}),
            koha("EAST", "813 B", "5", **{"7": "-1"}),
            koha("EAST", "813 B", "6", **{"0": "0", "1": "0", "4": "0", "7": "0"}),
            ("952", {"b": "WEST", "o": "813 C"}),
        ])
        copies = self._copies(record, "koha")
        assert [(c.library, c.status, c.due, c.note) for c in copies] == [
            ("MAIN", "available", None, None), ("MAIN", "out", "2026-12-24", None), ("EAST", "not_lent", None, "Lost"),
            ("EAST", "not_lent", None, "Not for loan"), ("EAST", "out", None, "On order"),
            ("EAST", "available", None, None), ("WEST", "available", None, None),
        ]
        assert (copies[0].call_number, copies[0].barcode) == ("813 A", "1")

    def test_alma(self):
        copies = self._copies(marc("W", fields=[
            ("AVA", {"b": "main", "c": "Stacks", "d": "PS3048", "e": "available", "f": "3", "g": "1"}),
            ("AVA", {"b": "law", "e": "unavailable", "f": "2", "g": "2"}),
            ("AVA", {"b": "art", "e": "check_holdings"}),
        ]), "alma")
        assert [(c.library, c.status, c.count) for c in copies] == [
            ("main", "available", 2), ("main", "out", 1), ("law", "out", 2), ("art", "unknown", 1)]

    def test_marc(self):
        copies = self._copies(marc("W", fields=[("852", {"b": "MAIN", "c": "Adult", "h": "813", "i": "W", "p": "11"})]),
                              "marc")
        assert [(c.library, c.location, c.call_number, c.barcode, c.status) for c in copies] == [
            ("MAIN", "Adult", "813 W", "11", "unknown")]
        copies = self._copies(marc("W", fields=[("852", {"b": "MAIN"}), ("876", {"p": "1"}), ("876", {"p": "2"})]), "marc")
        assert [c.barcode for c in copies] == ["1", "2"]
        assert len(self._copies(marc("W", fields=[("852", {"b": "A"}), ("852", {"b": "B"}), ("876", {"p": "1"})]), "marc")) == 2
        assert self._copies(marc("W"), "marc") == []

    def test_opac(self):
        holdings = [{"location": "Main", "call": "813", "copies": [
            {"available": True, "barcode": "1"}, {"available": False, "due": "20261224", "barcode": "2"},
            {"available": True, "on_hold": True, "barcode": "3"}]}, {"location": "East"}]
        library = Library([WALDEN], opac={"1": holdings})
        with serving(library):
            found = _search(_config(library, copies="opac", record_syntax="opac"), anywhere="walden")
        assert [(c.library, c.status, c.due, c.barcode) for c in found.records[0].copies] == [
            ("Main", "available", None, "1"), ("Main", "out", "2026-12-24", "2"), ("Main", "out", None, "3"),
            ("East", "unknown", None, None)]

    def test_a_field_of_the_librarys_choosing(self):
        record = marc("W", fields=[("949", {"l": "MAIN", "b": "1", "s": "In"}), ("949", {"l": "MAIN", "b": "2", "s": "Mending"}),
                                   ("949", {"l": "MAIN", "b": "3", "d": "12/24/2026", "s": "In"}), ("949", {"l": "MAIN"})])
        fields = {"tag": "949", "library": "l", "barcode": "b", "status": "s", "due": "d", "available_when": ["in"]}
        assert [(c.status, c.due) for c in self._copies(record, "custom", copy_fields=fields)] == [
            ("available", None), ("out", None), ("out", "2026-12-24"), ("unknown", None)]
        only_due = {"tag": "949", "library": "l", "due": "d"}
        assert [c.status for c in self._copies(record, "custom", copy_fields=only_due)] == [
            "available", "available", "out", "available"]

    def test_nowhere(self):
        assert self._copies(WALDEN, "none") == []

    def test_a_record_that_cannot_be_read(self):
        assert ls.read(client.RawRecord(protocol.USMARC, b"nonsense"), {}) is None
        assert ls.read(client.RawRecord(protocol.MARCXML, b"<nonsense"), {}) is None


class TestSettings:
    OK = {"host": "catalog.example.org", "port": 210, "database": "biblios"}

    def test_good(self):
        ls.check_config(self.OK)
        ls.check_config({**self.OK, "system": "koha", "copies": "koha", "password": "x", "user": None})
        ls.check_config({**self.OK, "sip_host": "sip.example.org", "sip_port": None, "sip_user": None, "sip_tls": True})

    @pytest.mark.parametrize("change, said", [
        ({"host": None}, "address"), ({"host": " "}, "address alone"), ({"host": "http://x.org/z"}, "address alone"),
        ({"port": 0}, "port"), ({"port": "210"}, "port"), ({"database": ""}, "database name"),
        ({"database": "  "}, "database name"), ({"seconds": 600}, "time limit"),
        ({"copies": "opac"}, "OPAC format"), ({"copies": "custom"}, "field"),
        ({"copies": "custom", "copy_fields": {"tag": "94"}}, "field"), ({"system": "nope"}, "aren't right"),
        ({"surprise": 1}, "aren't right"), ({"sip_host": "http://x.org"}, "address alone"), ({"sip_port": 0}, "SIP2 server"),
        ({"sip_user": "a|b"}, "can't have a |"),
    ])
    def test_bad(self, change, said):
        with pytest.raises(ls.LibrarySystemError, match=said):
            ls.check_config({**self.OK, **change})

    @pytest.mark.parametrize("missing, said", [("host", "address"), ("port", "port"), ("database", "database name")])
    def test_missing(self, missing, said):
        with pytest.raises(ls.LibrarySystemError, match=said):
            ls.check_config({k: v for k, v in self.OK.items() if k != missing})

    def test_one_that_is_not_asked(self):
        # It needs no address, but has to be copied.
        ls.check_config({"asked": False, "harvest": "upload", "copies": "koha"})
        for harvest in ({}, {"harvest": "none"}):
            with pytest.raises(ls.LibrarySystemError, match="has to be copied"):
                ls.check_config({"asked": False, **harvest})
        with pytest.raises(ls.LibrarySystemError, match="address"):
            ls.check_config({"asked": True, "harvest": "upload"})
        tried = asyncio.run(ls.try_connection({"asked": False, "harvest": "upload"}))
        assert tried == {"ok": True, "message": "Its system isn't asked. What was last copied is searched."}

    def test_migrations_match(self):
        def migration(revision):
            path = next((pathlib.Path(__file__).parent.parent / "migrations/versions").glob(f"*{revision}*.py"))
            spec = importlib.util.spec_from_file_location("migration", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        made, *changes = migration("a41c7e90b2d5").DEFINITION, *(
            migration(r) for r in ("c94be1d7305f", "e26f9b71d4c8", "b7e4c1f09a63"))
        for change in changes:
            schema = made["config_schema"]
            made = {**made, "version": change.VERSION, "capabilities": {**made["capabilities"], **change.CAPABILITIES},
                    "config_schema": {**schema, "properties": {**schema["properties"], **change.PROPERTIES},
                                      "required": getattr(change, "REQUIRED", schema["required"])}}
        assert ls.DEFINITION == made


class TestTrying:
    def _try(self, config):
        return asyncio.run(ls.try_connection(config))

    def test_works(self):
        library = Library([marc("A history", fields=[koha("MAIN")]), marc("History of B", fields=[koha("EAST", q="2026-01-01")])])
        with serving(library):
            tried = self._try(_config(library))
        assert tried == {"ok": True, "message": "It works, and says which copies are in.", "found": 2, "read": 2, "copies": 2,
                         "knows_availability": True, "library_codes": ["EAST", "MAIN"], "sample": ["A history", "History of B"]}

    def test_what_is_not_quite_right(self):
        with serving(empty := Library([]), no_copies := Library([marc("History")]),
                     marks := Library([marc("History", fields=[("852", {"b": "MAIN"})])])):
            assert "found nothing" in self._try(_config(empty))["message"]
            assert "no copies were found" in self._try(_config(no_copies))["message"]
            assert "don't say which copies are in" in self._try(_config(marks, copies="marc"))["message"]
            assert self._try(_config(no_copies, copies="none"))["ok"] is True

    def test_fails(self):
        library = Library([], refuse=True)
        with serving(library):
            tried = self._try(_config(library))
        assert tried["ok"] is False and "didn't accept" in tried["message"]
        assert self._try({"host": "x"})["ok"] is False

    def test_and_where_cards_are_checked(self):
        library, cards = Library([marc("History", fields=[koha("MAIN")])]), Cards(login=("ill", "s3cret"))
        with serving(library, cards):
            at = {"sip_host": "127.0.0.1", "sip_port": cards.port, "sip_user": "ill"}
            tried = self._try(_config(library, **at, sip_password="s3cret"))
            assert tried["ok"] is True and tried["cards"] == {"ok": True, "message": "Readers' cards can be checked with it."}
            tried = self._try(_config(library, **at, sip_password="no"))
            assert tried["ok"] is True and tried["cards"]["ok"] is False and "password" in tried["cards"]["message"]
            # One may work though the other doesn't.
            tried = self._try({**_config(library), "port": 1, **at, "sip_password": "s3cret"})
            assert (tried["ok"], tried["cards"]["ok"]) == (False, True)
            assert "cards" not in self._try(_config(library))


class TestApi:
    """routers/ill_connections.py, and trying one out (routers/ill_libraries.py)."""

    @pytest.fixture
    def library_app(self, auth_setup, client, db_session):
        from app.models import ConnectorDefinition

        staff, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library")
        if db_session.query(ConnectorDefinition).filter_by(key=ls.LIBRARY_SYSTEM_KEY).first() is None:
            db_session.add(ConnectorDefinition(**ls.DEFINITION))
        db_session.commit()
        self.client, self.db, self.staff, self.org = client, db_session, staff, org
        self.url = f"/api/organizations/{org.organization_id}/ill/connections"
        return self

    def _call(self, method, url, body=None, status=200, who=None):
        sent = {} if body is None else {"data": json.dumps(body), "content_type": "application/json"}
        r = getattr(who or self.staff, method)(url, **sent)
        assert r.status_code == status, r.get_json()
        return r.get_json()

    def _create(self, config, status=201, **more):
        return self._call("post", self.url, {"type": "library-system", "name": "Main Library", "config": config, **more}, status)

    def _change(self, made, body, status=200):
        return self._call("patch", f"{self.url}/{made['connector_instance_id']}", body, status)

    def _try(self, config, connection=None, who=None, status=200):
        return self._call("post", f"{self.url}/try", {"config": config, "connector_instance_id": connection}, status, who)

    def _bridges_connector(self):
        from app.models import ConnectorDefinition, ConnectorInstance

        other = ConnectorDefinition(key="x-test", display_name="X", direction="source", implementation_key="x:Y",
                                    version="1", capabilities={}, config_schema={}, default_config={})
        self.db.add(other)
        self.db.flush()
        instance = ConnectorInstance(organization_id=self.org.organization_id, name="X", config={"password": "p"},
                                     connector_definition_id=other.connector_definition_id)
        self.db.add(instance)
        self.db.commit()
        return str(instance.connector_instance_id)

    def test_settings_are_checked(self, library_app):
        assert "Give the port" in json.dumps(self._create({"host": "x.example.org", "database": "y"}, 422))
        self._create(TestSettings.OK, 422, name="  ")
        self._create(TestSettings.OK, 422, type="db-postgres")
        made = self._create(TestSettings.OK)
        assert "Give the port" in json.dumps(self._change(made, {"config": {"port": 0}}, 422))
        self._change(made, {"name": ""}, 422)

    def test_read_renamed_and_turned_off_and_on(self, library_app):
        made = self._create(TestSettings.OK)
        assert (made["type"], made["name"], made["is_active"]) == ("library-system", "Main Library", True)
        assert self._call("get", f"{self.url}/{made['connector_instance_id']}") == made
        for on in (False, True):
            assert self._change(made, {"is_active": on}) == {**made, "is_active": on}
        assert self._change(made, {"name": " Maple "})["name"] == "Maple"

    def test_removed(self, library_app):
        from app.models import IllLibrary

        made = self._create(TestSettings.OK)
        self.db.add(IllLibrary(organization_id=self.org.organization_id, name="Maple", code="MAPLE",
                               connector_instance_id=made["connector_instance_id"]))
        self.db.commit()
        url = f"{self.url}/{made['connector_instance_id']}"
        self._call("delete", url)
        self._call("get", url, status=404)
        # The library stays, and isn't searched.
        self.db.expire_all()
        assert self.db.query(IllLibrary).one().connector_instance_id is None

    def test_tried_before_and_after_it_is_saved(self, library_app):
        library = Library([marc("History", fields=[koha("MAIN")])], password="s3cret")
        with serving(library):
            config = _config(library, user="madrona", password="s3cret")
            assert self._try(config)["ok"] is True
            made = self._create(config)
            assert made["config"]["password"] == "***REDACTED***"
            # The saved password is used when the form sends none.
            tried = self._try(made["config"], made["connector_instance_id"])
            assert tried["ok"] is True and tried["message"] == "It works, and says which copies are in."

    def test_a_password_goes_only_to_the_server_it_was_given_for(self, library_app):
        theirs, elsewhere = Library([], password="s3cret"), Library([], password="s3cret")
        with serving(theirs, elsewhere):
            made = self._create(_config(theirs, user="madrona", password="s3cret"))
            moved = {**made["config"], "port": elsewhere.port}
            assert self._try(moved, made["connector_instance_id"])["ok"] is False
        # Nor is it moved there by saving.
        for config, status in ((moved, 422), ({"port": elsewhere.port}, 422), ({**moved, "password": None}, 200)):
            self._change(made, {"config": config}, status)

    def test_nor_does_the_one_cards_are_checked_with(self, library_app):
        theirs, elsewhere = Cards(login=("ill", "s3cret")), Cards(login=("ill", "s3cret"))
        with serving(library := Library([]), theirs, elsewhere):
            made = self._create(_config(library, sip_host="127.0.0.1", sip_port=theirs.port, sip_user="ill", sip_password="s3cret"))
            assert made["config"]["sip_password"] == "***REDACTED***"
            connection = made["connector_instance_id"]
            assert self._try(made["config"], connection)["cards"]["ok"] is True
            moved = {**made["config"], "sip_port": elsewhere.port}
            assert self._try(moved, connection)["cards"]["ok"] is False
            assert elsewhere.told("93")[0]["CO"] != "s3cret"
        for config, status in ((moved, 422), ({**moved, "sip_password": "new"}, 200), ({"seconds": 9}, 200)):
            self._change(made, {"config": config}, status)

    def test_only_those_who_run_interlibrary_loan(self, library_app):
        made = self._create(TestSettings.OK)
        url = f"{self.url}/{made['connector_instance_id']}"

        def asks(keys):
            token, _ = _Permissions()._member(self.db, self.org, keys)
            return AuthenticatedClient(self.client, token)

        who = asks(["ill.view", "ill.request", "library.manage", "connectors.edit"])
        body = {"type": "library-system", "name": "X", "config": TestSettings.OK}
        self._try(TestSettings.OK, who=who, status=403)
        for method, at, sent in (("post", self.url, body), ("get", url, None), ("patch", url, {"name": "X"}), ("delete", url, None)):
            self._call(method, at, sent, 403, who)
        assert self._call("get", url, who=asks(["ill.view", "ill.manage"])) == made
        enable_app(self.db, self.org.organization_id, "library", enabled=False)
        self.db.commit()
        self._call("get", url, status=403)

    def test_bridges_connectors_are_not_among_them(self, library_app):
        bridges = self._bridges_connector()
        self._try(TestSettings.OK, bridges, status=404)
        for method, body in (("get", None), ("patch", {"name": "X"}), ("delete", None)):
            self._call(method, f"{self.url}/{bridges}", body, 404)

    def test_nor_are_they_among_bridges(self, library_app):
        from app.models import ConnectorDefinition

        made, bridges = self._create(TestSettings.OK)["connector_instance_id"], self._bridges_connector()
        at = f"?organization_id={self.org.organization_id}"
        assert [c["connector_instance_id"] for c in self._call("get", "/api/connector-instances" + at)] == [bridges]
        keys = {d["key"] for d in self._call("get", "/api/connector-definitions")}
        assert "x-test" in keys and not keys & {"library-system", "ill-system"}
        url = f"/api/connector-instances/{made}"
        for method, body in (("get", None), ("patch", {"name": "X"}), ("delete", None)):
            self._call(method, url + at, body, 404)
        self._call("post", f"{url}/test{at}", status=404)
        definition = self.db.query(ConnectorDefinition).filter_by(key=ls.LIBRARY_SYSTEM_KEY).one()
        self._call("post", "/api/connector-instances", {
            "organization_id": str(self.org.organization_id), "name": "X", "config": TestSettings.OK,
            "connector_definition_id": str(definition.connector_definition_id)}, 404)


def test_slow_reading_does_not_block_others():
    """Reading one library's records leaves the loop free."""
    library = Library([marc(f"History {i}", fields=[koha("MAIN")] * 20, number=str(i)) for i in range(100)])

    async def both():
        ticks, done = 0, asyncio.Event()

        async def tick():
            nonlocal ticks
            while not done.is_set():
                ticks += 1
                await asyncio.sleep(0.001)

        ticking = asyncio.create_task(tick())
        await ls.search_catalog(_config(library), CatalogSearch(anywhere="history"), count=100)
        done.set()
        await ticking
        return ticks

    with serving(library):
        started = time.monotonic()
        assert asyncio.run(both()) > 3
        assert time.monotonic() - started < 10
