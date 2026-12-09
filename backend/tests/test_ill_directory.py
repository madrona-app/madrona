"""Interlibrary loan's directory as a spreadsheet (routers/ill_directory.py,
services/ill_directory.py).

Invariants under test:
  * a file written and read back changes nothing;
  * a row is the library with its code, whatever its case; a new code is a
    new library; a library left out stays; only the file's columns change; an
    empty cell empties what can be empty;
  * whom a library asks, among libraries here or in the same file; and who
    works for it, of people in the organization: others are named;
  * what is wrong is said line by line, and then nothing is changed;
  * checking a file changes nothing;
  * no cell of it is a formula to a spreadsheet;
  * only those who run interlibrary loan, and only their organization's.
"""
from __future__ import annotations

import csv
import io

import pytest

from app.models import ConnectorInstance, IllLenderPreference, IllLibrary, User
from app.services import ill_directory
from tests.test_ill_libraries import add_library, call, ill, person  # noqa: F401 - ill is a fixture


def export(ill, who=None, status=200):  # noqa: F811
    r = (who or ill.admin).get(f"{ill.base}/directory/export")
    assert r.status_code == status, r.text
    return r.text


def rows(text):
    return list(csv.DictReader(io.StringIO(text.removeprefix("﻿"))))


def load(ill, text, status=200, *, who=None, check=False):  # noqa: F811
    r = (who or ill.admin).post(f"{ill.base}/directory/load", data={"dry_run": "true" if check else "false"},
                                files={"file": ("libraries.csv", text if isinstance(text, bytes) else text.encode(), "text/csv")})
    assert r.status_code == status, r.text
    ill.db.expire_all()
    return r.get_json()


def check(ill, text):  # noqa: F811
    return load(ill, text, check=True)


def wrong(body):
    return [(p["line"], p["code"], p["message"]) for p in body["problems"]]


def look(ill, library):  # noqa: F811
    return call(ill.admin, "get", f"{ill.base}/libraries/{library['library_id']}")


def named(ill, code):  # noqa: F811
    return ill.db.query(IllLibrary).filter_by(organization_id=ill.org.organization_id, code=code).one_or_none()


@pytest.fixture
def two(ill):  # noqa: F811
    ill.maple = add_library(
        ill, kind="school", email="loans@maple.example.org", phone="+1 555 0100", hours={"mon": "9-5", "sat": "10-1"},
        branch_codes=["MPL", "MPL2"], formats_not_lent=["dvd", "large_print"], loan_days=21, max_renewals=0, email_readers=False,
        connector_instance_id=str(ill.connection.connector_instance_id), lending_policy="One, two\n\"three\"", symbol="ISIL:US-MAPLE",
        admin_note="=1+1")
    ill.oak = add_library(ill, "Öak Library", "OAK", lends=False)
    ill.worker, worker_id = person(ill, ["ill.view"])
    ill.manager, manager_id = person(ill, ["ill.view"])
    call(ill.admin, "put", f"{ill.base}/libraries/{ill.maple['library_id']}/staff", {"staff": [
        {"user_id": str(worker_id)}, {"user_id": str(manager_id), "is_manager": True}]})
    call(ill.admin, "put", f"{ill.base}/libraries/{ill.maple['library_id']}/lenders",
         {"preferred": [ill.oak["library_id"]], "blocked": []})
    ill.emails = {who: ill.db.get(User, i).email for who, i in (("worker", worker_id), ("manager", manager_id))}
    return ill


class TestThereAndBack:
    def test_what_it_says(self, two):
        text = export(two)
        assert text.startswith("﻿Code,Name,")
        maple, oak = rows(text)
        assert list(maple) == list(ill_directory.LABELS.values())
        assert {k: v for k, v in maple.items() if v} == {
            "Code": "MAPLE", "Name": "Maple Public Library", "Kind": "school", "In the group": "Yes", "Outside the group": "No",
            "Lends": "Yes", "Borrows": "Yes", "Email": "loans@maple.example.org", "Phone": "'+1 555 0100", "Monday": "9-5",
            "Saturday": "10-1", "Lending policy": "One, two\n\"three\"", "Loan days": "21", "Renewals": "0",
            "Not lent": "DVD; Large print", "Asks first": "OAK", "Emailed": "each", "Readers emailed": "No",
            "Catalog": "Shared Koha", "Codes on copies": "MPL; MPL2", "Symbol": "ISIL:US-MAPLE", "Note": "'=1+1",
            "Staff": two.emails["worker"].lower(), "Managers": two.emails["manager"].lower()}
        assert (oak["Name"], oak["Lends"], oak["Readers emailed"]) == ("Öak Library", "No", "")

    @pytest.mark.parametrize("like", [lambda t: t, lambda t: t.replace("\n", "\r\n").replace("\r\r", "\r"),
                                      lambda t: t.removeprefix("﻿")])
    def test_changes_nothing(self, two, like):
        before = [look(two, x) for x in (two.maple, two.oak)]
        for how in (check, load):
            body = how(two, like(export(two)))
            assert (body["add"], body["change"], body["same"], body["rows"], body["problems"], body["ignored"]) == (0, 0, 2, [], [], [])
        assert [look(two, x) for x in (two.maple, two.oak)] == before

    def test_none_yet(self, ill):  # noqa: F811
        text = export(ill)
        assert rows(text) == [] and load(ill, text)["same"] == 0

    def test_two_connections_called_the_same(self, two):
        two.db.add(ConnectorInstance(
            organization_id=two.org.organization_id, connector_definition_id=two.definition.connector_definition_id,
            name="Shared koha", config={}))
        two.db.commit()
        assert load(two, export(two))["same"] == 2
        assert "more than one connection" in str(wrong(check(two, "Code,Catalog\nOAK,SHARED KOHA\n")))


class TestLoading:
    def test_added_and_changed(self, two):
        text = ("Code;Name;Kind;Lends;E-mail;Monday;Not lent;Zip;Catalog\n"
                "maple;Maple Free Library;;no;;10-4;;00001;\n"
                "ELM;Elm Library;Academic;Y;loans@elm.example.org;;dvd, Music score;00002;shared koha\n")
        body = check(two, text)
        assert (body["dry_run"], body["add"], body["change"], body["same"]) == (True, 1, 1, 0)
        change, add = body["rows"]
        assert (change["line"], change["code"], change["what"]) == (2, "MAPLE", "change")
        assert [(c["column"], c["before"], c["after"]) for c in change["changes"]] == [
            ("Name", "Maple Public Library", "Maple Free Library"), ("Lends", "Yes", "No"),
            ("Email", "loans@maple.example.org", ""), ("Postal code", "", "00001"), ("Monday", "9-5", "10-4"),
            ("Not lent", "DVD; Large print", ""), ("Catalog", "Shared Koha", "")]
        assert (add["line"], add["code"], add["name"], add["what"], add["changes"]) == (3, "ELM", "Elm Library", "add", [])
        # Only checked.
        assert named(two, "ELM") is None and look(two, two.maple)["name"] == "Maple Public Library"
        body = load(two, text)
        assert (body["dry_run"], body["add"], body["change"]) == (False, 1, 1)
        maple = look(two, two.maple)
        # What it doesn't have columns for, and what can't be empty, are as they were.
        assert (maple["name"], maple["code"], maple["kind"], maple["lends"], maple["email"], maple["hours"], maple["formats_not_lent"],
                maple["connector_instance_id"], maple["phone"], maple["loan_days"], len(maple["staff"])) == (
            "Maple Free Library", "MAPLE", "school", False, None, {"mon": "10-4", "sat": "10-1"}, [], None, "+1 555 0100", 21, 2)
        elm = named(two, "ELM")
        assert (elm.kind, elm.lends, elm.borrows, elm.is_active, elm.formats_not_lent, elm.postal_code, elm.connector_instance_id) == (
            "academic", True, True, True, ["dvd", "score"], "00002", two.connection.connector_instance_id)
        assert look(two, two.oak)["name"] == "Öak Library"

    def test_whom_it_asks(self, two):
        body = load(two, "Code,Name,Preferred lenders,Blocked\nMAPLE,,\"ELM; Öak library\",\nELM,Elm Library,,oak\n")
        assert [(c["column"], c["before"], c["after"]) for c in body["rows"][0]["changes"]] == [("Asks first", "OAK", "ELM; OAK")]
        maple = call(two.admin, "get", f"{two.base}/libraries/{two.maple['library_id']}/lenders")
        assert [x["code"] for x in maple["preferred"]] == ["ELM", "OAK"] and maple["blocked"] == []
        assert [(x["Code"], x["Asks first"], x["Never asks"]) for x in rows(export(two))] == [("ELM", "", "OAK"), ("MAPLE", "ELM; OAK", ""), ("OAK", "", "")]
        load(two, "Code,Preferred,Blocked\nELM,,\nMAPLE,,\n")
        assert two.db.query(IllLenderPreference).count() == 0

    def test_who_works_for_it(self, two):
        worker, manager = two.emails["worker"], two.emails["manager"]

        def staff(library):
            return {m["email"]: m["is_manager"] for m in look(two, library)["staff"]}

        body = load(two, f"Code,Managers\nMAPLE,\nOAK,\"{worker.upper()}; {manager} nobody@example.org\"\n")
        assert (body["change"], body["strangers"], staff(two.maple), staff(two.oak)) == (
            2, ["nobody@example.org"], {worker: False}, {worker: True, manager: True})
        # Someone in both columns manages it; one column leaves the other.
        load(two, f"Code,Staff,Managers\nMAPLE,{worker}; {manager},{manager}\n")
        assert staff(two.maple) == {worker: False, manager: True}
        load(two, "Code,Staff\nMAPLE,\n")
        assert staff(two.maple) == {manager: True}

    def test_one_outside_the_group(self, two):
        load(two, "Code,Outside the group\nMAPLE,yes\n")
        maple = look(two, two.maple)
        assert (maple["outside"], maple["connector_instance_id"], maple["branch_codes"]) == (True, None, [])

    @pytest.mark.parametrize("text, problems", [
        ("Code,Name\n,Elm\n", [(2, None, "no code")]),
        ("Code,Name\nELM,\n", [(2, "ELM", "give its name")]),
        ("Code,Name\nELM,Elm\nOAK,\nelm,Elm two\n", [(4, "elm", "Line 2 is for this library too")]),
        ("Code,Name\nELM,öak LIBRARY\n", [(2, "ELM", "OAK has that too")]),
        ("Code,Name\nELM,Elm\nBIRCH,elm\n", [(3, "BIRCH", "Name: ELM has that too")]),
        ("Code,Symbol\nOAK,isil:us-maple\n", [(2, "OAK", "Symbol: MAPLE has that too")]),
        ("Code,Symbol\nOAK,zzz\n", [(2, "OAK", "with a colon between")]),
        ("Code,Kind,Lends,Loan days,Emailed,Not lent,Catalog\nOAK,zoo,maybe,ten,hourly,parrots,Koala\n", [
            (2, "OAK", "public, school, academic, special or other"), (2, "OAK", "Lends: “maybe” should be Yes or No"),
            (2, "OAK", "Loan days: “ten” should be a whole number"), (2, "OAK", "each, daily or never"),
            (2, "OAK", "“parrots” isn't a format"), (2, "OAK", "no connection is called “Koala”")]),
        ("Code,Loan days,Email\nOAK,400,oak\n", [(2, "OAK", "email address"), (2, "OAK", "365")]),
        ("Code,Name\nELMELMELMELMELMELMELM,Elm\n", [(2, "ELMELMELMELMELMELMELM", "Code: String should have at most 20")]),
        ("Code,Asks first\nOAK,ELM\n", [(2, "OAK", "no library has the code “ELM”")]),
        ("Code,Asks first,Never asks\nOAK,MAPLE,maple\n", [(2, "OAK", "both asked first and never asked")]),
        ("Code,Never asks\nOAK,OAK\n", [(2, "OAK", "from itself")]),
        ("Code,Name\nELM,Elm,and more\n", [(2, None, "more cells than")]),
    ])
    def test_what_is_wrong(self, two, text, problems):
        found = wrong(check(two, text))
        assert [(line, code) for line, code, _ in found] == [(line, code) for line, code, _ in problems], found
        for expected, (_, _, message) in zip(problems, found):
            assert expected[2] in message

    def test_then_none_of_it(self, two):
        text = "Code,Name,City\nELM,Elm,Elmton\nOAK,,Oakton\nBIRCH,,\n"
        assert wrong(check(two, text)) == [(4, "BIRCH", "It's a new library: give its name")]
        load(two, text, 422)
        assert named(two, "ELM") is None and look(two, two.oak)["city"] is None

    @pytest.mark.parametrize("text, said", [
        ("", "empty"), ("Name\nElm\n", "no Code column"), (b"Code\n\xff\xfe", "UTF-8"), ("Code,code\nA,B\n", "Two columns"),
        (b"x" * (ill_directory.MAX_BYTES + 1), "larger than 2 MB"),
    ])
    def test_what_cannot_be_read(self, two, text, said):
        for how in (True, False):
            assert said in str(load(two, text, 422, check=how))

    def test_columns_it_does_not_know(self, two):
        body = load(two, "Code,City,Librarian's cat\nOAK,Oakton,Tom\n")
        assert (body["change"], body["ignored"]) == (1, ["Librarian's cat"]) and look(two, two.oak)["city"] == "Oakton"

    def test_many(self, ill):  # noqa: F811
        text = "Code,Name,Asks first\n" + "".join(f"L{i},Library {i},L{(i + 1) % 300}; L{(i + 2) % 300}\n" for i in range(300))
        assert load(ill, text)["add"] == 300 and load(ill, export(ill))["same"] == 300


class TestWho:
    def test_may(self, two):
        text = "Code,City\nOAK,Oakton\n"
        for keys in (["ill.view", "ill.request"], ["connectors.edit"]):
            who, _ = person(two, keys)
            export(two, who, 403)
            load(two, text, 403, who=who)
        # Not even a library's own manager.
        load(two, text, 403, who=two.manager)
        who, _ = person(two, ["ill.manage"])
        export(two, who)
        load(two, text, who=who)

    def test_another_organization(self, two, db_session):
        from app.models import Organization

        other = Organization(name="Other", slug="other-ill-directory")
        db_session.add(other)
        db_session.flush()
        theirs = IllLibrary(organization_id=other.organization_id, name="Elm Library", code="ELM", city="Elmton")
        db_session.add(theirs)
        db_session.commit()
        assert "ELM" not in export(two)
        assert load(two, "Code,Name,City\nELM,Elm Library,Here\n")["add"] == 1
        db_session.refresh(theirs)
        assert theirs.city == "Elmton"
