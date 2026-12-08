"""Interlibrary loan with libraries outside the group (services/ill_outside.py,
ill_outside_in.py, iso18626.py, connectors/core/ill_system.py,
routers/ill_systems.py).

Invariants under test:
  * the connection type: what is refused, its passwords kept to the server they
    are for, the migration registers it as the code defines it;
  * a library outside the group: asked last, by staff only, not searched, not
    emailed; what it does is said by the library at the other end, and no one else;
  * borrowing from one reached by ISO 18626: it is told what is done here, in
    order, and what it says is done; a late answer, or one that can't be,
    changes nothing;
  * lending to one: its request is made once, for the library it names; it
    hears how it gets on;
  * a system that doesn't answer is tried again, and one that won't listen is
    left to staff; messages never say who something is for;
  * ILLiad, and OpenURL;
  * the address systems send to answers only who has its key, and only about
    that connection's requests; one organization sees nothing of another's.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import uuid
from datetime import date, timedelta
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from sqlalchemy import text

from app.config import get_settings
from app.connectors.core import ill_system
from app.models import ConnectorDefinition, ConnectorInstance, IllLibrary, IllRequest, IllSystemMessage
from app.services import ill_mail, ill_outside, iso18626, url_guard
from tests.test_ill_libraries import add_library, call, ill, said, staff_of  # noqa: F401 - ill is a fixture
from tests.test_ill_requests import (  # noqa: F401 - four and mail are fixtures
    act, four, has, hourly, lender, lid, listed, look, mail, place, tell_time,
)

URL = "https://ill.example.org/iso18626"
NS_ = iso18626.NAMESPACE


class Other:
    """Another system: what it was sent, and what it says."""

    def __init__(self):
        self.calls: list = []
        self.answers: list = []

    def request(self, method, url, **kwargs):
        self.calls.append(NS(method=method, url=url, **kwargs))
        answer = self.answers.pop(0) if self.answers else (200, confirmation())
        if isinstance(answer, Exception):
            raise answer
        code, body = answer
        found = requests.Response()
        found.status_code = code
        found._content = False
        import io

        found.raw = io.BytesIO(body if isinstance(body, bytes) else body.encode())
        return found

    @property
    def messages(self):
        return [iso18626.read(c.data) for c in self.calls]

    def told(self):
        """What it was told, in short; forgotten."""
        out = []
        for m in self.messages:
            out.append({"request": lambda: "request", "requestingAgencyMessage": lambda: m.text("action"),
                        "supplyingAgencyMessage": lambda: f"{m.text('messageInfo/reasonForMessage')} {m.text('statusInfo/status')}"
                        + {None: "", "Y": " yes", "N": " no"}[m.text("messageInfo/answerYesNo")]}[m.kind]())
        self.calls.clear()
        return out


def confirmation(error=None):
    body = f"<errorData><errorType>{error}</errorType><errorValue>why</errorValue></errorData>" if error else ""
    return (f'<ISO18626Message xmlns="{NS_}"><requestConfirmation><confirmationHeader><messageStatus>'
            f'{"ERROR" if error else "OK"}</messageStatus></confirmationHeader>{body}</requestConfirmation></ISO18626Message>')


@pytest.fixture
def other(monkeypatch):
    made = Other()
    monkeypatch.setattr(ill_outside.requests, "request", made.request)
    monkeypatch.setattr(ill_outside, "validate_public_url", lambda url: None)
    return made


def connect(four, kind="iso18626", name="State network", **config):
    definition = four.db.query(ConnectorDefinition).filter_by(key=ill_system.ILL_SYSTEM_KEY).first()
    if definition is None:
        definition = ConnectorDefinition(**ill_system.DEFINITION)
        four.db.add(definition)
        four.db.commit()
    config = {"kind": kind, "url": URL, **({"symbol": "ISIL:US-GROUP"} if kind == "iso18626" else {}), **config}
    return call(four.admin, "post", "/api/connector-instances", {
        "organization_id": str(four.org.organization_id), "name": name, "config": config,
        "connector_definition_id": str(definition.connector_definition_id)}, 201)


@pytest.fixture
def net(four, other, monkeypatch):
    """The four, and Faraway: a library outside the group, reached by ISO 18626."""
    four.other = other
    monkeypatch.setattr(ill_outside, "deliver_soon", lambda org_id, request_id: ill_outside.deliver(four.db, org_id, request_id))
    four.system = connect(four)
    four.lib["Faraway"] = add_library(
        four, "Faraway Library", "FAR", outside=True, system_id=four.system["connector_instance_id"],
        symbol="ISIL:US-FAR", email="loans@faraway.example.org", street="1 Far Road", city="Faraway")
    call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Maple')}", {
        "street": "2 Maple Street", "city": "Maple", "postal_code": "00001"})
    call(four.admin, "patch", f"{four.base}/libraries/{lid(four, 'Oak')}", {"symbol": "isil:US-OAK"})
    four.address = urlsplit(call(four.admin, "get", f"{four.base}/systems")["items"][0]["address"]).path
    return four


def send(net, xml, status=200, address=None):
    r = net.client.post(address or net.address, data=xml, content_type="application/xml")
    assert r.status_code == status, r.text
    net.db.expire_all()
    if status != 200:
        return None
    back = iso18626.read(r.content)
    return back.text("confirmationHeader/messageStatus"), back.text("errorData/errorValue")


def supplier(net, number, status, reason="StatusChange", **more):
    info = "".join(f"<{k}>{v}</{k}>" for k, v in more.get("info", {}).items())
    state = f"<dueDate>{more['due']}</dueDate>" if "due" in more else ""
    delivery = f"<deliveryInfo><itemId>{more['item']}</itemId></deliveryInfo>" if "item" in more else ""
    return (f'<ISO18626Message xmlns="{NS_}"><supplyingAgencyMessage><header>'
            f"<requestingAgencyRequestId>{number}</requestingAgencyRequestId>"
            f"<supplyingAgencyRequestId>S-77</supplyingAgencyRequestId></header>"
            f"<messageInfo><reasonForMessage>{reason}</reasonForMessage>{info}</messageInfo>"
            f"<statusInfo><status>{status}</status>{state}</statusInfo>{delivery}</supplyingAgencyMessage></ISO18626Message>")


def asks(net, number="R-1", to="ISIL:US-OAK", by="ISIL:US-FAR", service="Loan", title="The Overstory", extra=""):
    (to_type, to_value), (by_type, by_value) = to.split(":"), by.split(":")
    return (f'<ISO18626Message xmlns="{NS_}"><request><header>'
            f"<supplyingAgencyId><agencyIdType>{to_type}</agencyIdType><agencyIdValue>{to_value}</agencyIdValue></supplyingAgencyId>"
            f"<requestingAgencyId><agencyIdType>{by_type}</agencyIdType><agencyIdValue>{by_value}</agencyIdValue></requestingAgencyId>"
            f"<requestingAgencyRequestId>{number}</requestingAgencyRequestId></header>"
            f"<bibliographicInfo><title>{title}</title><author>Powers, Richard</author>"
            "<bibliographicItemId><bibliographicItemIdentifier>9780393635522</bibliographicItemIdentifier>"
            "<bibliographicItemIdentifierCode>ISBN</bibliographicItemIdentifierCode></bibliographicItemId>"
            "<bibliographicRecordId><bibliographicRecordIdentifierCode>OCLC</bibliographicRecordIdentifierCode>"
            "<bibliographicRecordIdentifier>988171146</bibliographicRecordIdentifier></bibliographicRecordId></bibliographicInfo>"
            "<publicationInfo><publisher>Norton</publisher><publicationType>Book</publicationType>"
            "<publicationDate>c2018</publicationDate></publicationInfo>"
            f"<serviceInfo><serviceType>{service}</serviceType>{extra}</serviceInfo></request></ISO18626Message>")


def does(net, action, number="R-1", note=None):
    return (f'<ISO18626Message xmlns="{NS_}"><requestingAgencyMessage><header>'
            f"<requestingAgencyRequestId>{number}</requestingAgencyRequestId></header><action>{action}</action>"
            f"{f'<note>{note}</note>' if note else ''}</requestingAgencyMessage></ISO18626Message>")


def theirs(net, number="R-1"):
    """A request from outside, as those who run interlibrary loan see it."""
    found = net.db.query(IllRequest).filter_by(outside_id=number).one()
    return look(net, net.admin, {"request_id": str(found.request_id)})


class TestMessages:
    HEADER = iso18626.Header("ISIL:US-FAR", "US-MPL", "12-1", account="us", password="pw")

    def test_a_request_as_the_schema_has_it(self):
        at = library_now()
        xml = iso18626.request(
            self.HEADER, at, iso18626.Wanted("Cats & <Dogs>\x0b", "Bell", isbns=("111", "222"), oclc="9", year=1999, type="Book"),
            iso18626.Place("Maple", street="2 Maple Street", city="Maple"), needed_by=date(2026, 12, 24), note="Large type")
        root = xml.split("?>", 1)[1]
        assert f'xmlns:ill="{NS_}"' in root and 'ill:version="1.2"' in root
        m = iso18626.read(xml.encode())
        assert (m.kind, m.text("bibliographicInfo/title"), m.symbol("header/supplyingAgencyId"), m.symbol(
            "header/requestingAgencyId")) == ("request", "Cats & <Dogs>", "ISIL:US-FAR", "ISIL:US-MPL")
        assert m.pairs("bibliographicInfo/bibliographicItemId", "bibliographicItemIdentifierCode",
                       "bibliographicItemIdentifier") == [("ISBN", "111"), ("ISBN", "222")]
        assert m.day("serviceInfo/needBeforeDate") == date(2026, 12, 24)
        order = [x.split("}")[-1] for x in (e.tag for e in m._element)]
        assert order == ["header", "bibliographicInfo", "publicationInfo", "serviceInfo", "requestedDeliveryInfo",
                         "requestingAgencyInfo"]
        assert [e.tag.split("}")[-1] for e in m._element[0]] == [
            "supplyingAgencyId", "requestingAgencyId", "multipleItemRequestId", "timestamp",
            "requestingAgencyRequestId", "requestingAgencyAuthentication"]

    @pytest.mark.parametrize("data", [
        b"", b"hello", b"<a/>", f'<ISO18626Message xmlns="{NS_}"/>'.encode(),
        f'<ISO18626Message xmlns="{NS_}"><request/><request/></ISO18626Message>'.encode(),
        b'<!DOCTYPE x [<!ENTITY a "b">]><ISO18626Message><request>&a;</request></ISO18626Message>',
        b'<!DOCTYPE x SYSTEM "file:///etc/passwd"><ISO18626Message><request/></ISO18626Message>',
        b'<?xml version="1.0" encoding="nonsense"?><ISO18626Message><request/></ISO18626Message>',
    ])
    def test_what_is_not_one(self, data):
        with pytest.raises(iso18626.BadMessage):
            iso18626.read(data)

    def test_read_whatever_its_namespace(self):
        m = iso18626.read(b"<ISO18626Message><request><header/><bibliographicInfo><title/><title> X </title>"
                          b"</bibliographicInfo></request></ISO18626Message>")
        assert (m.text("bibliographicInfo/title"), m.text("no/such"), m.day("bibliographicInfo/title")) == ("X", None, None)

    def test_symbols(self):
        assert iso18626.symbol_parts(" isil:US-MB ") == ("ISIL", "US-MB") and iso18626.symbol_parts("X") == ("ISIL", "X")
        assert iso18626.same_symbol("ISIL:us-mb", "isil:US-MB") and not iso18626.same_symbol(None, "ISIL:X")


def library_now():
    from app.services import library_time

    return library_time.now()


class TestConnection:
    @pytest.mark.parametrize("config, problem", [
        ({}, "kind of system"), ({"kind": "iso18626"}, "address"), ({"kind": "carrier", "url": URL}, "kind of system"),
        ({"kind": "openurl", "url": "ftp://x.org"}, "whole address"), ({"kind": "openurl", "url": "x.org"}, "whole address"),
        ({"kind": "openurl", "url": "https://u:p@x.org"}, "whole address"),
        ({"kind": "openurl", "url": "https://x.org:port/"}, "whole address"),
        ({"kind": "openurl", "url": "https://x.org/a b"}, "whole address"),
        ({"kind": "iso18626", "url": URL}, "symbol"), ({"kind": "iso18626", "url": URL, "symbol": "US-MB"}, "colon"),
        ({"kind": "illiad", "url": URL, "user": "ill"}, "API key"), ({"kind": "illiad", "url": URL, "api_key": "k"}, "ILLiad user"),
        ({"kind": "openurl", "url": URL, "more": 1}, "aren't right"),
    ])
    def test_refused(self, config, problem):
        with pytest.raises(ill_system.IllSystemError, match=problem):
            ill_system.check_config(config)

    def test_refused_when_saved(self, net):
        body = {"organization_id": str(net.org.organization_id), "config": {"kind": "illiad", "url": URL}}
        url = f"/api/connector-instances/{net.system['connector_instance_id']}"
        assert "API key" in said(call(net.admin, "patch", url, body, 422))

    def test_its_password_is_for_its_server(self, net):
        made = connect(net, "illiad", "ILLiad", user="ill", api_key="sekrit")
        assert "sekrit" not in said(made)
        url = f"/api/connector-instances/{made['connector_instance_id']}"
        org = str(net.org.organization_id)
        config = {**made["config"], "url": "https://elsewhere.example.org"}
        assert "Give the password again" in said(call(net.admin, "patch", url, {"organization_id": org, "config": config}, 422))
        call(net.admin, "patch", url, {"organization_id": org, "config": {**made["config"], "user": "ill2"}})
        saved = net.db.query(ConnectorInstance).filter_by(connector_instance_id=uuid.UUID(made["connector_instance_id"])).one()
        assert (saved.config["api_key"], saved.config["user"]) == ("sekrit", "ill2")
        # Nor is it sent elsewhere to try it.
        call(net.admin, "post", f"{net.base}/systems/try", {
            "config": config, "connector_instance_id": made["connector_instance_id"]})
        assert net.other.calls == []
        net.other.answers = [(200, '"9.2"')]
        tried = call(net.admin, "post", f"{net.base}/systems/try", {
            "config": made["config"], "connector_instance_id": made["connector_instance_id"]})
        assert tried["ok"] and net.other.calls[0].headers["ApiKey"] == "sekrit"
        assert net.other.calls[0].url == URL + "/ILLiadWebPlatform/SystemInfo/SecurePlatformVersion"

    @pytest.mark.parametrize("answer, ok, words", [
        ((200, confirmation()), True, "answered"), ((200, confirmation("UnrecognisedDataValue")), True, "answered"),
        ((200, "<html/>"), False, "wasn't ISO 18626"), ((404, ""), False, "404"), ((401, ""), False, "let us in"),
        (requests.ConnectTimeout(), False, "too long"), (requests.ConnectionError(), False, "reached"),
        ((302, ""), False, "302"), ((200, b"x" * (ill_outside.MOST_BYTES + 1)), False, "too much"),
    ])
    def test_tried(self, net, answer, ok, words):
        net.other.answers = [answer]
        out = call(net.admin, "post", f"{net.base}/systems/try", {"config": {"kind": "iso18626", "url": URL, "symbol": "ISIL:X"}})
        assert out["ok"] is ok and words in out["message"]
        net.other.answers = [answer]
        r = call(net.admin, "post", f"/api/connector-instances/{net.system['connector_instance_id']}/test"
                 f"?organization_id={net.org.organization_id}")
        assert r["ok"] is ok

    def test_not_on_this_network_unless_it_is_said_to_be(self, net, monkeypatch):
        monkeypatch.setattr(ill_outside, "validate_public_url", url_guard.validate_public_url)
        config = {"kind": "illiad", "url": "http://127.0.0.1:9/", "user": "x", "api_key": "y"}
        out = call(net.admin, "post", f"{net.base}/systems/try", {"config": config})
        assert out == {"ok": False, "message": "Its address isn't one on the internet."} and net.other.calls == []
        monkeypatch.setattr(get_settings(), "ill_private_addresses", True)
        net.other.answers = [(200, "{}")]
        assert call(net.admin, "post", f"{net.base}/systems/try", {"config": config})["ok"]

    def test_listed_for_those_who_run_it(self, net):
        place(net, "Faraway")
        out = call(net.admin, "get", f"{net.base}/systems")["items"]
        assert [(x["name"], x["kind"], x["is_active"], x["libraries"], x["waiting"], x["failed"]) for x in out] == [
            ("State network", "iso18626", True, ["Faraway Library"], 0, 0)]
        assert out[0]["address"].startswith(f"{get_settings().app_base_url}/api/ill/iso18626/")
        call(net.at["Maple"], "get", f"{net.base}/systems", status=403)

    def test_migration_matches(self):
        path = next((pathlib.Path(__file__).parent.parent / "migrations/versions").glob("*d15e8a60c3b7*.py"))
        spec = importlib.util.spec_from_file_location("migration", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert module.DEFINITION == ill_system.DEFINITION

    def test_illiad_addresses(self):
        for url in ("https://x.edu", "https://x.edu/", "https://x.edu/ILLiadWebPlatform/", "https://x.edu/illiadwebplatform"):
            assert ill_system.illiad_address({"url": url}, "Transaction/").lower() == "https://x.edu/illiadwebplatform/transaction/"


class TestLibraries:
    def test_is_said_to_be_outside(self, net):
        url = f"{net.base}/libraries/{lid(net, 'Faraway')}"
        out = call(net.admin, "get", url)
        assert (out["outside"], out["system_name"], out["symbol"]) == (True, "State network", "ISIL:US-FAR")
        # Its catalog isn't searched; nor is one of the group reached by a system.
        out = call(net.admin, "patch", url, {"connector_instance_id": str(net.connection.connector_instance_id), "branch_codes": ["X"]})
        assert (out["connector_instance_id"], out["branch_codes"]) == (None, [])
        assert "Give the symbol" in said(call(net.admin, "patch", url, {"symbol": None}, 422))
        assert call(net.admin, "get", url)["symbol"] == "ISIL:US-FAR"
        assert "colon" in said(call(net.admin, "patch", url, {"symbol": "US FAR"}, 422))
        assert "has that symbol" in said(call(net.admin, "patch", url, {"symbol": "ISIL:us-oak"}, 409))
        assert call(net.admin, "patch", url, {"outside": False})["system_id"] is None
        call(net.admin, "patch", url, {"outside": True, "system_id": str(net.connection.connector_instance_id)}, 404)

    def test_only_those_who_run_it_may(self, net):
        manager = staff_of(net, net.lib["Elm"], manager=True)
        for body in ({"outside": True}, {"symbol": "ISIL:X"}, {"system_id": None}):
            call(manager, "patch", f"{net.base}/libraries/{lid(net, 'Elm')}", body, 403)

    def test_asked_last_and_not_by_one_outside(self, net):
        call(net.admin, "put", f"{net.base}/libraries/{lid(net, 'Maple')}/lenders",
             {"preferred": [lid(net, "Faraway")], "blocked": []})
        lenders = has(net, "Faraway", "Oak", "Elm")
        lenders[1]["status"] = "out"
        out = call(net.at["Maple"], "post", f"{net.base}/route", {"borrower_id": lid(net, "Maple"), "lenders": lenders})
        assert [x["code"] for x in out["lenders"]] == ["ELM", "OAK", "FAR"]
        far = add_library(net, "Further Library", "FURTHER", outside=True)
        out = call(net.admin, "post", f"{net.base}/route", {"borrower_id": far["library_id"], "lenders": lenders})
        assert {x["code"]: x["why"] for x in out["left_out"]} == {"FAR": "not_lending"}

    def test_has_longer_to_answer(self, net):
        assert place(net, "Oak")["respond_by"] == "2026-12-14"
        assert place(net, "Faraway")["respond_by"] == "2026-12-23"

    def test_not_for_readers(self, net):
        call(net.admin, "patch", f"{net.base}/settings", {"reader_pages": True})
        from app.models import Organization

        slug = net.db.query(Organization.slug).filter_by(organization_id=net.org.organization_id).scalar()
        pages = f"/api/borrow/{slug}"
        assert "Faraway Library" not in [x["name"] for x in call(net.client, "get", pages)["libraries"]]
        body = {"title": "X", "name": "Ada", "card": "1", "phone": "555-0100", "lenders": has(net, "Faraway", "Oak")}
        call(net.client, "post", f"{pages}/requests", {**body, "library_id": lid(net, "Faraway")}, 404)
        made = call(net.client, "post", f"{pages}/requests", {**body, "library_id": lid(net, "Maple")}, 201)["request"]
        assert [a["library"]["code"] for a in look(net, "Maple", made)["attempts"]] == ["OAK"]


class TestByHand:
    """A library outside the group that nothing is sent to."""

    @pytest.fixture
    def hand(self, net):
        call(net.admin, "patch", f"{net.base}/libraries/{lid(net, 'Faraway')}", {"system_id": None})
        return net

    def test_there_and_back(self, hand):
        made = place(hand, "Faraway")
        assert (lender(made), made["outside"]["how"], made["outside"]["side"]) == ("FAR", None, "lender")
        # Its staff are to pass it on; it isn't emailed.
        assert [x["number"] for x in listed(hand, "Maple", "borrowing", show="todo")] == [made["number"]]
        assert hand.mail == [] and hand.other.calls == []
        assert {"pass_on", "will_send", "cannot", "ship", "cancel"} <= set(made["may"])
        out = act(hand, "Maple", made, "pass_on", outside_id="WS-1")
        assert (out["outside"]["number"], out["outside"]["status"]) == ("WS-1", "passed_on")
        assert listed(hand, "Maple", "borrowing", show="todo") == []
        act(hand, "Maple", made, "ship", due_on="2027-01-10")
        act(hand, "Maple", made, "receive")
        act(hand, "Maple", made, "ask_renewal")
        out = act(hand, "Maple", made, "renew", due_on="2027-01-20")
        assert (out["status"], out["due_on"]) == ("received", "2027-01-20")
        call(hand.at["Maple"], "patch", f"{hand.base}/requests/{made['request_id']}", {"due_on": "2027-01-21"})
        act(hand, "Maple", made, "return")
        assert act(hand, "Maple", made, "complete")["status"] == "done"
        assert act(hand, "Maple", made, "undo")["status"] == "returned"
        assert hand.other.calls == []

    def test_only_the_other_end_says(self, hand):
        made = place(hand, "Faraway", "Oak")
        assert lender(made) == "OAK" and "pass_on" not in made["may"] and "ship" not in made["may"]
        act(hand, "Maple", made, "pass_on", 409)
        act(hand, "Maple", made, "ship", 403)
        act(hand, "Oak", made, "cannot")
        look(hand, "Oak", made, 404)
        act(hand, "Elm", made, "ship", 404)
        out = act(hand, "Maple", made, "cannot", reason="not_owned")
        assert (out["status"], out["outside"]) == ("unfilled", None)

    def test_not_for_those_who_run_it_to_answer(self, hand):
        place(hand, "Faraway")
        counts = call(hand.admin, "get", f"{hand.base}/requests/counts")
        assert (counts["borrowing"]["todo"], counts["lending"]["todo"]) == (1, 0)

    def test_what_was_known_there_is_not_the_next_ones(self, hand):
        far = add_library(hand, "Further Library", "FURTHER", outside=True)
        made = place(hand, "Faraway", lenders=[*has(hand, "Faraway"), {"library_id": far["library_id"]}], keep_order=True)
        act(hand, "Maple", made, "pass_on", outside_id="WS-1")
        out = act(hand, "Maple", made, "cannot")
        assert (lender(out), out["outside"]["number"], out["outside"]["status"]) == ("FURTHER", None, None)

    def test_lent_to_one(self, hand):
        # Only those who run interlibrary loan ask for one that has nobody here.
        body = {"borrower_id": lid(hand, "Faraway"), "title": "X", "lenders": has(hand, "Oak")}
        call(hand.at["Oak"], "post", f"{hand.base}/requests", body, 403)
        made = call(hand.admin, "post", f"{hand.base}/requests", body, 201)
        assert [m.to for m in hand.mail] == ["loans@oak.example.org"]
        seen = look(hand, "Oak", made)
        assert seen["outside"]["side"] == "borrower" and not {"cancel", "lenders", "pass_on"} & set(seen["may"])
        act(hand, "Oak", made, "cancel", 403)
        for step in ("ship", "receive", "return", "complete"):
            out = act(hand, "Oak", made, step)
        assert out["status"] == "done"

    def test_lent_to_one_that_nobody_can(self, hand):
        made = call(hand.admin, "post", f"{hand.base}/requests", {
            "borrower_id": lid(hand, "Faraway"), "title": "X", "lenders": has(hand, "Oak")}, 201)
        act(hand, "Oak", made, "cannot", 200)
        assert look(hand, hand.admin, made)["status"] == "cancelled"


class TestBorrowing:
    """From a library outside the group, by ISO 18626."""

    def ref(self, made, position=1):
        return f"{made['number']}-{position}"

    def test_there_and_back(self, net):
        made = place(net, "Faraway", note="Any edition", needed_by="2027-02-01", isbns=["9780393635522"], oclc="988171146")
        [sent] = net.other.messages
        assert net.other.calls[0].url == URL and net.other.calls[0].allow_redirects is False
        assert (sent.kind, sent.symbol("header/supplyingAgencyId"), sent.symbol("header/requestingAgencyId"),
                sent.text("header/requestingAgencyRequestId")) == ("request", "ISIL:US-FAR", "ISIL:US-GROUP", self.ref(made))
        assert (sent.text("bibliographicInfo/title"), sent.text("serviceInfo/note"), sent.text("requestingAgencyInfo/name"),
                sent.text("requestedDeliveryInfo/address/physicalAddress/line1")) == (
            "The Overstory", "Any edition", "Maple Library", "2 Maple Street")
        net.other.told()
        assert look(net, "Maple", made)["outside"]["status"] == "RequestReceived"
        assert listed(net, "Maple", "borrowing", show="todo") == []

        assert send(net, supplier(net, self.ref(made), "WillSupply")) == ("OK", None)
        out = look(net, "Maple", made)
        assert (out["status"], out["outside"]["number"], out["outside"]["status"]) == ("sending", "S-77", "WillSupply")
        send(net, supplier(net, self.ref(made), "Loaned", due="2027-01-15T00:00:00Z", item="3FAR", info={"note": "Fragile"}))
        out = look(net, "Maple", made)
        assert (out["status"], out["due_on"], out["item_barcode"]) == ("shipped", "2027-01-15", "3FAR")
        assert [m.to for m in net.mail] == ["loans@maple.example.org"] and net.mail[0].quote == "Fragile"
        # Said again, or sooner: nothing more.
        send(net, supplier(net, self.ref(made), "Loaned", due="2027-01-15T00:00:00Z"))
        send(net, supplier(net, self.ref(made), "WillSupply"))
        assert look(net, "Maple", made)["status"] == "shipped" and len(net.mail) == 1
        assert net.other.told() == []

        act(net, "Maple", made, "receive")
        act(net, "Maple", made, "ask_renewal")
        send(net, supplier(net, self.ref(made), "Loaned", "RenewResponse", due="2027-02-15", info={"answerYesNo": "Y"}))
        out = look(net, "Maple", made)
        assert (out["renewal"], out["due_on"]) == ("yes", "2027-02-15")
        act(net, "Maple", made, "message", note="Thank you")
        act(net, "Maple", made, "return")
        assert net.other.calls[0].data and net.other.messages[0].text("header/supplyingAgencyRequestId") == "S-77"
        assert net.other.told() == ["Received", "Renew", "Notification", "ShippedReturn"]
        send(net, supplier(net, self.ref(made), "LoanCompleted"))
        assert look(net, "Maple", made)["status"] == "done"

    def test_never_who_it_is_for(self, net):
        made = place(net, "Faraway")
        send(net, supplier(net, self.ref(made), "Loaned"))
        act(net, "Maple", made, "receive")
        act(net, "Maple", made, "return")
        bodies = "".join(c.data.decode() for c in net.other.calls)
        assert len(net.other.calls) == 3 and not any(x in bodies for x in ("Ada", "ada@", "29999", "likes trees"))

    def test_by_its_own_symbol(self, net):
        made = place(net, "Faraway", who="Oak")
        act(net, "Oak", made, "cancel")
        assert {m.symbol("header/requestingAgencyId") for m in net.other.messages} == {"ISIL:US-OAK"}

    @pytest.mark.parametrize("status", ["Unfilled", "RetryPossible", "Cancelled"])
    def test_it_cannot(self, net, status):
        further = add_library(net, "Further Library", "FURTHER", outside=True)
        made = place(net, lenders=[*has(net, "Faraway"), {"library_id": further["library_id"]}], keep_order=True)
        send(net, supplier(net, self.ref(made), status, "RequestResponse", info={"note": "Sorry", "reasonUnfilled": "OnLoan"}))
        out = look(net, "Maple", made)
        assert lender(out) == "FURTHER"
        assert (out["attempts"][0]["status"], out["attempts"][0]["reason"], out["attempts"][0]["note"]) == ("no", "in_use", "Sorry")
        # Too late to change its mind.
        assert send(net, supplier(net, self.ref(made), "Loaned")) == ("OK", None)
        out = look(net, "Maple", made)
        assert (out["status"], out["outside"]["status"]) == ("asking", None) and out["events"][-1]["what"] == "late"

    def test_asked_again_is_another_request(self, net):
        made = place(net, "Faraway")
        send(net, supplier(net, self.ref(made), "Unfilled"))
        act(net, "Maple", made, "lenders", lenders=has(net, "Faraway"))
        assert [m.text("header/requestingAgencyRequestId") for m in net.other.messages] == [self.ref(made), self.ref(made, 2)]
        # About the first time: there is nothing to it any more.
        send(net, supplier(net, self.ref(made), "Loaned"))
        assert look(net, "Maple", made)["status"] == "asking"

    def test_it_does_not_say(self, net, monkeypatch):
        made = place(net, "Faraway")
        tell_time(monkeypatch, date(2026, 12, 24))
        assert hourly(net)["expired"] == 1
        assert net.other.told() == ["request", "Cancel"] and look(net, "Maple", made)["status"] == "unfilled"

    def test_cancelled(self, net):
        made = place(net, "Faraway")
        act(net, "Maple", made, "cancel")
        assert net.other.told() == ["request", "Cancel"]
        send(net, supplier(net, self.ref(made), "Cancelled", "CancelResponse", info={"answerYesNo": "Y"}))
        send(net, supplier(net, self.ref(made), "Loaned", "CancelResponse", info={"answerYesNo": "N", "note": "Gone"}))
        out = look(net, "Maple", made)
        assert out["status"] == "cancelled" and out["events"][-1]["what"] == "cancel_refused"

    def test_not_renewed_and_lost(self, net):
        made = place(net, "Faraway")
        send(net, supplier(net, self.ref(made), "Loaned", due="2027-01-15"))
        act(net, "Maple", made, "receive")
        act(net, "Maple", made, "ask_renewal")
        send(net, supplier(net, self.ref(made), "Loaned", "RenewResponse", info={"answerYesNo": "N"}))
        assert look(net, "Maple", made)["renewal"] == "no"
        send(net, supplier(net, self.ref(made), "Recalled", due="2027-01-01", info={"note": "We need it"}))
        out = look(net, "Maple", made)
        assert [(m["body"], m["library"]) for m in out["messages"]] == [("We need it", "Faraway Library")] and out["unread"]
        net.other.told()
        act(net, "Maple", made, "lost")
        [sent] = net.other.messages
        assert (sent.text("action"), sent.text("note")) == ("Notification", "It has been lost.")

    @pytest.mark.parametrize("number", ["", "nonsense", "999999-1", "{n}-9"])
    def test_of_nothing_we_know(self, net, number):
        made = place(net, "Faraway")
        assert send(net, supplier(net, number.format(n=made["number"]), "Loaned")) == ("ERROR", "requestingAgencyRequestId")
        assert look(net, "Maple", made)["status"] == "asking"

    def test_not_of_one_asked_another_way(self, net):
        made = place(net, "Oak")
        assert send(net, supplier(net, self.ref(made), "Unfilled"))[0] == "ERROR"
        second = connect(net, name="Second")
        address = next(x["address"] for x in call(net.admin, "get", f"{net.base}/systems")["items"] if x["name"] == second["name"])
        made = place(net, "Faraway")
        assert send(net, supplier(net, self.ref(made), "Unfilled"), address=urlsplit(address).path)[0] == "ERROR"
        assert look(net, "Maple", made)["status"] == "asking"


class TestLending:
    """To a library outside the group, by ISO 18626."""

    def test_there_and_back(self, net):
        extra = "<needBeforeDate>2027-02-01T00:00:00Z</needBeforeDate><note>Any copy</note>"
        assert send(net, asks(net, extra=extra)) == ("OK", None)
        made = theirs(net)
        assert (made["status"], lender(made), made["borrower"]["code"], made["title"], made["isbns"], made["oclc"], made["year"],
                made["needed_by"], made["note"], made["publisher"]) == (
            "asking", "OAK", "FAR", "The Overstory", ["9780393635522"], "988171146", 2018, "2027-02-01", "Any copy", "Norton")
        assert [m.to for m in net.mail] == ["loans@oak.example.org"]
        # Sent again, it is the same one.
        assert send(net, asks(net)) == ("OK", None) and net.db.query(IllRequest).count() == 1

        assert [x["number"] for x in listed(net, "Oak", "lending", show="todo")] == [made["number"]]
        act(net, "Oak", made, "will_send")
        act(net, "Oak", made, "ship", due_on="2027-01-15", item_barcode="3OAK")
        sent = net.other.messages[-1]
        assert (sent.symbol("header/supplyingAgencyId"), sent.symbol("header/requestingAgencyId"),
                sent.text("header/requestingAgencyRequestId"), sent.text("header/supplyingAgencyRequestId"),
                sent.text("statusInfo/dueDate")[:10], sent.text("deliveryInfo/itemId"), sent.text("returnInfo/name")) == (
            "ISIL:US-OAK", "ISIL:US-FAR", "R-1", str(made["number"]), "2027-01-15", "3OAK", "Oak Library")
        assert net.other.told() == ["RequestResponse WillSupply", "StatusChange Loaned"]

        send(net, does(net, "Received", note="Thanks"))
        out = look(net, "Oak", made)
        assert (out["status"], [m["body"] for m in out["messages"]]) == ("received", ["Thanks"])
        send(net, does(net, "Renew"))
        assert look(net, "Oak", made)["renewal"] == "asked"
        act(net, "Oak", made, "renew", due_on="2027-02-15")
        act(net, "Oak", made, "message", note="You are welcome")
        send(net, does(net, "StatusRequest"))
        assert net.other.told() == ["RenewResponse Loaned yes", "Notification Loaned", "StatusRequestResponse Loaned"]
        send(net, does(net, "ShippedReturn"))
        assert look(net, "Oak", made)["status"] == "returned"
        act(net, "Oak", made, "complete")
        assert net.other.told() == ["StatusChange LoanCompleted"]

    def test_for_the_group_to_say_who(self, net):
        send(net, asks(net, to="ISIL:us-group"))
        made = theirs(net)
        assert (made["status"], made["attempts"]) == ("review", []) and net.mail == []
        assert [x["number"] for x in listed(net, net.admin, "borrowing", show="todo")] == [made["number"]]
        act(net, net.admin, made, "lenders", lenders=has(net, "Elm"))
        act(net, net.admin, made, "approve")
        act(net, "Elm", made, "ship")
        # By the name it was asked by.
        assert net.other.messages[0].symbol("header/supplyingAgencyId") == "ISIL:us-group"

    @pytest.mark.parametrize("more, why", [
        ({"by": "ISIL:US-WHO"}, "requestingAgencyId"), ({"to": "ISIL:US-WHO"}, "supplyingAgencyId"),
        ({"to": "ISIL:US-FAR"}, "supplyingAgencyId"), ({"service": "Copy"}, "serviceType: Copy"),
        ({"title": ""}, "bibliographicInfo/title"), ({"number": ""}, "requestingAgencyRequestId"),
        ({"number": "x" * 300}, "requestingAgencyRequestId"), ({"by": "ISIL:US-OAK"}, "requestingAgencyId"),
    ])
    def test_refused(self, net, more, why):
        status, value = send(net, asks(net, **more))
        assert status == "ERROR" and value == why or (why == "requestingAgencyRequestId" and status == "ERROR")
        assert net.db.query(IllRequest).count() == 0

    def test_nobody_can(self, net):
        send(net, asks(net))
        act(net, "Oak", theirs(net), "cannot", reason="in_use")
        [sent] = net.other.messages
        assert (sent.text("statusInfo/status"), sent.text("messageInfo/reasonUnfilled")) == ("Unfilled", "OnLoan")
        assert theirs(net)["status"] == "cancelled"

    def test_declined(self, net):
        send(net, asks(net, to="ISIL:US-GROUP"))
        act(net, net.admin, theirs(net), "cancel", note="Not ours to lend")
        [sent] = net.other.messages
        assert (sent.text("statusInfo/status"), sent.text("messageInfo/note")) == ("Unfilled", "Not ours to lend")

    def test_it_cancels(self, net):
        send(net, asks(net))
        send(net, does(net, "Cancel"))
        assert theirs(net)["status"] == "cancelled" and net.other.told() == ["CancelResponse Cancelled yes"]
        send(net, asks(net, "R-2"))
        act(net, "Oak", theirs(net, "R-2"), "ship")
        net.other.told()
        send(net, does(net, "Cancel", "R-2"))
        assert theirs(net, "R-2")["status"] == "shipped" and net.other.told() == ["CancelResponse Loaned no"]

    def test_it_does_not_say_everything(self, net):
        send(net, asks(net))
        act(net, "Oak", theirs(net), "ship")
        send(net, does(net, "ShippedReturn"))
        assert theirs(net)["status"] == "returned"
        net.other.told()
        # It can't be renewed now.
        send(net, does(net, "Renew"))
        assert net.other.told() == ["RenewResponse Loaned no"]

    def test_not_renewed(self, net):
        send(net, asks(net))
        act(net, "Oak", theirs(net), "ship")
        send(net, does(net, "Renew"))
        act(net, "Oak", theirs(net), "refuse_renewal")
        assert net.other.told()[-1] == "RenewResponse Loaned no"

    def test_of_nothing_we_know(self, net):
        send(net, asks(net))
        assert send(net, does(net, "Received", "R-9")) == ("ERROR", "requestingAgencyRequestId")
        assert send(net, does(net, "ShippedForward")) == ("ERROR", "ShippedForward")
        assert send(net, does(net, "")) == ("ERROR", None)

    def test_a_note_when_it_is_over(self, net):
        send(net, asks(net))
        act(net, "Oak", theirs(net), "cannot")
        send(net, does(net, "Notification", note="Oh well"))
        assert theirs(net)["events"][-1]["what"] == "noted"


class TestSending:
    def unsent(self, net, made):
        return [(x["what"], x["failed"], x["why"]) for x in look(net, "Maple", made)["outside"]["unsent"]]

    def test_tried_again(self, net, monkeypatch):
        net.other.answers = [requests.ConnectionError(), (503, "")]
        made = place(net, "Faraway")
        assert self.unsent(net, made) == [("asked", False, "It couldn't be reached")]
        hourly(net)
        assert len(net.other.calls) == 1
        # In order: what comes after waits for it.
        act(net, "Maple", made, "message", note="Hello?")
        assert [m.kind for m in net.other.messages] == ["request", "request"]
        assert self.unsent(net, made) == [("asked", False, "It had a problem (it said 503)")]
        later(net)
        assert hourly(net)["told"] == 2
        assert net.other.told()[-2:] == ["request", "Notification"] and self.unsent(net, made) == []

    def test_not_for_ever(self, net):
        net.other.answers = [requests.ReadTimeout()] * ill_outside.MOST_TRIES
        made = place(net, "Faraway")
        for _ in range(ill_outside.MOST_TRIES + 2):
            later(net)
            hourly(net)
        assert len(net.other.calls) == ill_outside.MOST_TRIES
        assert self.unsent(net, made) == [("asked", True, "It took too long to answer")]
        assert look(net, "Maple", made)["events"][-1]["what"] == "not_told"
        assert [x["number"] for x in listed(net, "Maple", "borrowing", show="todo")] == [made["number"]]

    @pytest.mark.parametrize("answer, why", [
        ((200, confirmation("UnrecognisedDataValue")), "It refused it (UnrecognisedDataValue: why)"),
        ((403, ""), "It wouldn't let us in (it said 403)"), ((200, "Welcome!"), "What it said wasn't ISO 18626"),
        ((301, ""), "It didn't understand (it said 301)"),
    ])
    def test_it_will_not_listen(self, net, answer, why):
        net.other.answers = [answer]
        made = place(net, "Faraway")
        assert self.unsent(net, made) == [("asked", True, why)]
        later(net)
        hourly(net)
        assert len(net.other.calls) == 1
        message = look(net, "Maple", made)["outside"]["unsent"][0]["message_id"]
        url = f"{net.base}/requests/{made['request_id']}/unsent/{message}"
        call(net.at["Elm"], "post", f"{url}/again", status=404)
        out = call(net.at["Maple"], "post", f"{url}/again")
        assert out["outside"]["unsent"] == [] and out["outside"]["status"] == "RequestReceived" and len(net.other.calls) == 2
        call(net.at["Maple"], "post", f"{url}/again", status=404)

    def test_told_some_other_way(self, net):
        net.other.answers = [(200, confirmation("BadlyFormedMessage"))]
        made = place(net, "Faraway")
        message = look(net, "Maple", made)["outside"]["unsent"][0]["message_id"]
        out = call(net.at["Maple"], "post", f"{net.base}/requests/{made['request_id']}/unsent/{message}/drop")
        assert out["outside"]["unsent"] == [] and len(net.other.calls) == 1
        act(net, "Maple", made, "pass_on")
        assert listed(net, "Maple", "borrowing", show="todo") == []

    def test_not_while_it_is_off(self, net):
        made = place(net, "Faraway")
        url = f"/api/connector-instances/{net.system['connector_instance_id']}"
        net.other.answers = [requests.ConnectionError()]
        act(net, "Maple", made, "message", note="Hello")
        call(net.admin, "patch", url, {"organization_id": str(net.org.organization_id), "status": "disabled"})
        later(net)
        assert hourly(net)["told"] == 0
        act(net, "Maple", made, "message", note="Hello again")
        assert len(net.other.calls) == 2
        assert net.client.post(net.address, data=supplier(net, "1-1", "Loaned"), content_type="application/xml").status_code == 404


def later(net):
    """An hour on: what waits to be tried again can be."""
    net.db.query(IllSystemMessage).update({"next_try_at": library_now() - timedelta(hours=1)})
    net.db.commit()


class TestIlliad:
    @pytest.fixture
    def illiad(self, net):
        made = connect(net, "illiad", "University ILLiad", url="https://ill.example.edu", user="groupill", api_key="sekrit")
        call(net.admin, "patch", f"{net.base}/libraries/{lid(net, 'Faraway')}", {"system_id": made["connector_instance_id"]})
        return net

    def test_passed_on(self, illiad):
        illiad.other.answers = [(200, json.dumps({"TransactionNumber": 4411, "TransactionStatus": "Awaiting Request Processing"}))]
        made = place(illiad, "Faraway", oclc="988171146", isbns=["9780393635522"], year=2018, needed_by="2027-02-01")
        [sent] = illiad.other.calls
        assert (sent.method, sent.url, sent.headers["ApiKey"]) == (
            "POST", "https://ill.example.edu/ILLiadWebPlatform/Transaction/", "sekrit")
        assert json.loads(sent.data) == {
            "Username": "groupill", "ProcessType": "Borrowing", "RequestType": "Loan", "LoanTitle": "The Overstory",
            "LoanAuthor": "Powers, Richard", "LoanDate": "2018", "ISSN": "9780393635522", "ESPNumber": "988171146",
            "NotWantedAfter": "2027-02-01", "CitedIn": f"Interlibrary loan {made['number']}"}
        out = look(illiad, "Maple", made)["outside"]
        assert (out["how"], out["system"], out["number"], out["status"]) == (
            "illiad", "University ILLiad", "4411", "Awaiting Request Processing")
        # How it is getting on there; the rest is said here.
        illiad.other.calls.clear()
        illiad.other.answers = [(200, json.dumps({"TransactionStatus": "Request Sent"}))]
        assert hourly(illiad)["seen"] == 1
        assert (illiad.other.calls[0].method, illiad.other.calls[0].url) == (
            "GET", "https://ill.example.edu/ILLiadWebPlatform/Transaction/4411")
        assert look(illiad, "Maple", made)["outside"]["status"] == "Request Sent"
        illiad.other.calls.clear()
        act(illiad, "Maple", made, "ship")
        act(illiad, "Maple", made, "receive")
        assert illiad.other.calls == []

    @pytest.mark.parametrize("answer", [(200, "[]"), (200, "no"), (404, ""), (500, ""), requests.ConnectionError()])
    def test_it_does_not_say(self, illiad, answer):
        illiad.other.answers = [(200, json.dumps({"TransactionNumber": 4411, "TransactionStatus": "New"})), answer]
        made = place(illiad, "Faraway")
        assert hourly(illiad)["seen"] == 0 and look(illiad, "Maple", made)["outside"]["status"] == "New"


class TestOpenUrl:
    def test_a_link_filled_in(self, net):
        made = connect(net, "openurl", "WorldShare", url="https://ill.example.org/request?inst=9")
        call(net.admin, "patch", f"{net.base}/libraries/{lid(net, 'Faraway')}", {"system_id": made["connector_instance_id"]})
        made = place(net, "Faraway", oclc="988171146", isbns=["9780393635522"], year=2018)
        link = urlsplit(made["outside"]["link"])
        asked = parse_qs(link.query)
        assert (link.netloc, asked["inst"], asked["rft.btitle"], asked["rft_id"], asked["rft.isbn"], asked["rft.date"]) == (
            "ill.example.org", ["9"], ["The Overstory"], ["info:oclcnum/988171146"], ["9780393635522"], ["2018"])
        assert "Ada" not in link.query and net.other.calls == []
        assert [x["number"] for x in listed(net, "Maple", "borrowing", show="todo")] == [made["number"]]


class TestTheAddress:
    def test_is_for_who_has_its_key(self, net):
        made = place(net, "Faraway")
        xml = supplier(net, f"{made['number']}-1", "Unfilled")
        base, _, key = net.address.rpartition("/")
        for address in (f"{base}/nope", f"/api/ill/iso18626/{uuid.uuid4()}/{key}", f"{base}/{key}x"):
            send(net, xml, 404, address)
        assert look(net, "Maple", made)["status"] == "asking"

    def test_only_for_iso_18626(self, net):
        made = uuid.UUID(connect(net, "openurl", "Link")["connector_instance_id"])
        for connection_id in (made, net.connection.connector_instance_id):
            send(net, asks(net), 404, urlsplit(ill_outside.address_of(connection_id)).path)

    def test_not_when_bridge_is_off(self, net):
        from tests.conftest import enable_app

        enable_app(net.db, net.org.organization_id, "bridge", enabled=False)
        net.db.commit()
        send(net, asks(net), 404)

    @pytest.mark.parametrize("xml", ["", "hello", "<ISO18626Message><requestConfirmation/></ISO18626Message>"])
    def test_what_is_not_a_message(self, net, xml):
        assert send(net, xml)[0] == "ERROR"

    def test_nor_one_too_long(self, net):
        send(net, "x" * (iso18626.MOST_BYTES + 1), 413)

    def test_another_organizations_is_not_touched(self, net):
        """The same numbers and symbols, in another organization."""
        from app.models import IllAttempt, Organization
        from tests.conftest import enable_app

        org = Organization(name="Other", slug="other-ill-outside", status="active")
        net.db.add(org)
        net.db.flush()
        enable_app(net.db, org.organization_id, "bridge")
        definition = net.db.query(ConnectorDefinition).filter_by(key=ill_system.ILL_SYSTEM_KEY).one()
        connection = ConnectorInstance(
            organization_id=org.organization_id, connector_definition_id=definition.connector_definition_id, name="Theirs",
            config={"kind": "iso18626", "url": URL, "symbol": "ISIL:US-GROUP"})
        net.db.add(connection)
        net.db.flush()
        far = IllLibrary(organization_id=org.organization_id, name="F", code="F", outside=True, symbol="ISIL:US-FAR",
                         system_id=connection.connector_instance_id)
        net.db.add(far)
        net.db.commit()
        made = place(net, "Faraway")
        send(net, asks(net))
        address = urlsplit(ill_outside.address_of(connection.connector_instance_id)).path
        assert send(net, supplier(net, f"{made['number']}-1", "Unfilled"), address=address)[0] == "ERROR"
        assert send(net, does(net, "Cancel"), address=address)[0] == "ERROR"
        assert send(net, asks(net), address=address) == ("ERROR", "supplyingAgencyId")
        assert (look(net, "Maple", made)["status"], theirs(net)["status"]) == ("asking", "asking")
        assert net.db.query(IllAttempt).filter_by(organization_id=org.organization_id).count() == 0
        assert [x["name"] for x in call(net.admin, "get", f"{net.base}/systems")["items"]] == ["State network"]


def test_with_the_roles_production_has(rls_client, rls_db_session, monkeypatch):
    from app.models import IllSettings, Organization
    from tests.conftest import _RLS_TEST_ROLE, enable_app

    monkeypatch.setattr(ill_mail, "send", lambda mails: 0)
    monkeypatch.setattr(ill_outside, "deliver_soon", lambda *a: None)
    db, connection = rls_db_session, rls_db_session.connection()
    connection.execute(text("RESET ROLE"))
    org = Organization(name="Roles", slug=f"roles-{uuid.uuid4().hex[:8]}", status="active")
    definition = db.query(ConnectorDefinition).filter_by(key=ill_system.ILL_SYSTEM_KEY).first() or ConnectorDefinition(
        **ill_system.DEFINITION)
    db.add_all([org, definition])
    db.flush()
    enable_app(db, org.organization_id, "bridge")
    system = ConnectorInstance(
        organization_id=org.organization_id, connector_definition_id=definition.connector_definition_id, name="Net",
        config={"kind": "iso18626", "url": URL, "symbol": "ISIL:US-GROUP"})
    db.add(system)
    db.flush()
    db.add_all([
        IllLibrary(organization_id=org.organization_id, name="Oak", code="OAK", symbol="ISIL:US-OAK"),
        IllLibrary(organization_id=org.organization_id, name="Far", code="FAR", symbol="ISIL:US-FAR", outside=True,
                   system_id=system.connector_instance_id),
        IllSettings(organization_id=org.organization_id),
    ])
    db.commit()
    net = NS(client=rls_client, address=urlsplit(ill_outside.address_of(system.connector_instance_id)).path, db=db)
    connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
    assert send(net, asks(net)) == ("OK", None)
    assert send(net, does(net, "Cancel")) == ("OK", None)
    connection.execute(text("RESET ROLE"))
    assert db.query(IllRequest.status).filter_by(outside_id="R-1").scalar() == "cancelled"
    assert db.query(IllSystemMessage.what).filter_by(organization_id=org.organization_id).scalar() == "cancelled"
