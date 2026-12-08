"""Asking a library's system about a reader's card (app/sip2/client.py).

Invariants under test:
  * whether the card is good, whether the PIN is, whose it is, and whether it
    is blocked, whatever else the system leaves out;
  * it signs in if it is to, and says which library it is asking for;
  * a card or PIN that would be read as more than one is never sent;
  * a system that doesn't answer, hangs up or talks nonsense is an error staff
    can read; one at an address that isn't public isn't connected to.
"""
from __future__ import annotations

import asyncio

import pytest

from app.sip2 import client
from app.sip2.client import Person, SipClientError, Target
from tests.sip2_library import Cards
from tests.z3950_library import serving

ADA = {"29999": ("1234", {"name": "Reader, Ada", "email": "ada@example.org", "phone": "555-0100"}),
       "28888": ("4321", {"name": "Blocked, Bo", "blocked": True})}


@pytest.fixture(autouse=True)
def _here(monkeypatch):
    monkeypatch.setenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES", "true")


def target(cards, **more):
    return Target("127.0.0.1", cards.port, **more)


def ask(cards, card="29999", pin="1234", seconds=5, **more):
    with serving(cards):
        return asyncio.run(client.ask_about(target(cards, **more), card, pin, seconds=seconds))


class TestACard:
    @pytest.mark.parametrize("card, pin, said", [
        ("29999", "1234", Person(True, True, False, "Reader, Ada", "ada@example.org", "555-0100")),
        (" 29999 ", "1234", Person(True, True, False, "Reader, Ada", "ada@example.org", "555-0100")),
        ("29999", "9", Person(True, False, False, "Reader, Ada", "ada@example.org", "555-0100")),
        ("28888", "4321", Person(True, True, True, "Blocked, Bo")),
        ("1", "1", Person(False, False)),
    ])
    def test_what_is_said(self, card, pin, said):
        assert ask(Cards(ADA), card, pin) == said

    def test_what_is_left_out(self):
        # Whether it is good: then only one that is has a name.
        assert ask(Cards(ADA, leaves_out=("BL",))).valid is True
        assert ask(Cards(ADA, leaves_out=("BL",)), "1", "1").valid is False
        # Whether the PIN is.
        assert ask(Cards(ADA, leaves_out=("CQ",))).pin_ok is None
        assert ask(Cards(ADA, leaves_out=("AE", "BE", "BF"))) == Person(True, True)

    @pytest.mark.parametrize("how", [{"end": b"\r\n"}, {"checksums": False}, {"encoding": "latin-1"}])
    def test_however_it_is_said(self, how):
        assert ask(Cards({"1": ("2", {"name": "Zoë"})}, **how), "1", "2").name == "Zoë"

    @pytest.mark.parametrize("card, pin", [("29999|AD1234", "x"), ("29999", "1234|"), ("29999\r63", "1234"), ("", "1234"),
                                           ("29999", " ")])
    def test_what_is_never_sent(self, card, pin):
        cards = Cards(ADA)
        assert ask(cards, card, pin) == Person(False, False) and cards.heard == []


class TestSigningIn:
    def test_if_it_is_to(self):
        cards = Cards(ADA, login=("ill", "s3cret"))
        assert ask(cards, user="ill", password="s3cret", location="desk").pin_ok is True
        assert cards.told("93") == [{"CN": "ill", "CO": "s3cret", "CP": "desk"}]
        assert [m.code for m in cards.heard] == ["93", "99", "63"]
        with pytest.raises(SipClientError, match="user name and password") as e:
            ask(Cards(ADA, login=("ill", "s3cret")), user="ill", password="wrong")
        assert e.value.kind == "refused"

    def test_and_not_if_not(self):
        cards = Cards(ADA)
        ask(cards)
        assert [m.code for m in cards.heard] == ["99", "63"]

    def test_for_which_library(self):
        told = Cards(ADA)
        ask(told)
        assert told.told("63")[0]["AO"] == "MAIN"
        ask(told, institution="EAST")
        assert told.told("63")[1]["AO"] == "EAST"

    def test_trying_it_out(self):
        cards = Cards(login=("ill", "s3cret"))
        with serving(cards):
            asyncio.run(client.try_out(target(cards, user="ill", password="s3cret")))
            with pytest.raises(SipClientError):
                asyncio.run(client.try_out(target(cards, user="ill", password="no")))


class TestGoingWrong:
    @pytest.mark.parametrize("how, kind", [
        ({"silent": True}, "timeout"), ({"hang_up": True}, "protocol"), ({"answer": b"HTTP/1.1 400 Bad Request\r\n"}, "protocol"),
        ({"answer": b"98" + b"x" * 40_000}, "protocol"), ({"answer": b"96\r"}, "protocol"),
    ])
    def test_it(self, how, kind):
        with pytest.raises(SipClientError) as e:
            ask(Cards(ADA, **how), seconds=0.5)
        assert e.value.kind == kind and e.value.message

    def test_nothing_there(self):
        cards = Cards()
        with serving(cards):
            pass
        with pytest.raises(SipClientError) as e:
            asyncio.run(client.ask_about(target(cards), "1", "2"))
        assert e.value.kind == "unreachable"

    def test_no_secure_connection(self):
        with pytest.raises(SipClientError) as e:
            ask(Cards(ADA, end=b"\r\n"), tls=True, seconds=2)
        assert e.value.kind in ("unreachable", "timeout")

    def test_not_a_public_address(self, monkeypatch):
        monkeypatch.delenv("LIBRARY_SYSTEM_ALLOW_PRIVATE_ADDRESSES")
        cards = Cards(ADA)
        with pytest.raises(SipClientError, match="public") as e:
            ask(cards)
        assert e.value.kind == "address" and cards.heard == []
