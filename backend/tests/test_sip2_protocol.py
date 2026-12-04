"""The SIP2 wire format (app/sip2/protocol.py).

Invariants under test:
  * the checksum is the specification's: its own example checks;
  * a message's fixed fields are read by position and its variable fields
    by their two-letter identifiers, a field may repeat, and error
    detection (AY, AZ) is read off the end and checked;
  * a bad checksum, an unknown message or a short one can't be read;
  * an answer never carries a field separator or a line break in a value,
    leaves out empty optional fields, and with error detection ends with
    the sequence number and a checksum that checks.
"""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.sip2.protocol import Reply, SipError, checksum, clean, parse, sip_datetime


def _with_checksum(text: str) -> bytes:
    data = text.encode("ascii")
    return data + checksum(data).encode("ascii")


class TestChecksum:
    def test_the_specifications_example(self):
        # SC status from the SIP2 specification: "9900302.00AY1AZFCA5".
        assert checksum(b"9900302.00AY1AZ") == "FCA5"
        assert parse(b"9900302.00AY1AZFCA5").sequence == "1"

    def test_a_wrong_one_is_refused(self):
        with pytest.raises(SipError, match="bad checksum"):
            parse(b"9900302.00AY1AZFCA6")

    def test_lower_case_hex_is_read(self):
        assert parse(b"9900302.00AY1AZfca5").code == "99"


class TestReading:
    def test_fixed_and_variable_fields(self):
        message = parse(
            _with_checksum("1100" + "20261206    101500" + " " * 18 + "AOMain|AAP-1|ABG-1|ACterm|AD2468|AY3AZ"),
        )
        assert message.code == "11"
        assert message.fixed == {
            "sc_renewal_policy": "0", "no_block": "0",
            "transaction_date": "20261206    101500", "nb_due_date": " " * 18,
        }
        assert [message.get(t) for t in ("AO", "AA", "AB", "AC", "AD")] == ["Main", "P-1", "G-1", "term", "2468"]
        assert message.sequence == "3"
        assert message.get("BI") is None and message.get("BI", "N") == "N"

    def test_without_error_detection(self):
        message = parse(b"9300CNsclogin|COsecret|CPDesk|")
        assert (message.code, message.sequence) == ("93", None)
        assert (message.get("CN"), message.get("CO"), message.get("CP")) == ("sclogin", "secret", "Desk")

    def test_a_checksum_without_a_sequence_number(self):
        message = parse(_with_checksum("9900302.00AZ"))
        assert message.sequence == ""

    def test_a_field_may_repeat(self):
        message = parse(b"6300020261206    101500Y         AOMain|AAP-1|BP1|BP2|")
        assert [v for t, v in message.fields if t == "BP"] == ["1", "2"]
        assert message.get("BP") == "1"

    def test_the_last_field_may_lack_its_separator(self):
        assert parse(b"23000" + b"20261206    101500" + b"AOMain|AAP-1").get("AA") == "P-1"

    def test_a_character_set(self):
        raw = b"17" + "20261206    101500AOMain|ABÉ-1|".encode("cp850")
        assert parse(raw, "cp850").get("AB") == "É-1"

    @pytest.mark.parametrize("raw", [b"", b"9", b"XX123", b"6300020261206"])
    def test_what_cant_be_read(self, raw):
        with pytest.raises(SipError):
            parse(raw)

    def test_y_and_n(self):
        message = parse(b"0" b"1Y20261206    101500AOMain|AAP-1|")
        assert message.flag("card_retained") is True


class TestWriting:
    def test_fields_in_order_empty_ones_left_out(self):
        reply = Reply("94", "1")
        assert reply.encode() == b"941\r"
        reply = Reply("36", "Y" + "20261206    101500")
        reply.add("AO", "Main", always=True).add("AA", "").add("AF", None).add("AG", "", always=True)
        assert reply.encode() == b"36Y20261206    101500AOMain|AG|\r"

    def test_values_never_break_the_message(self):
        assert clean("Atlas | maps\r\nof\rold") == "Atlas / maps  of old"
        reply = Reply("18", "03" + "00" + "01" + "20261206    101500").add("AJ", "Atlas | maps\n")
        assert reply.encode() == b"18030001" + b"20261206    101500" + b"AJAtlas / maps |\r"

    def test_error_detection(self):
        data = Reply("94", "1").encode(sequence="4")
        assert data.startswith(b"941AY4AZ") and data.endswith(b"\r")
        assert checksum(data[:-5]) == data[-5:-1].decode()

    def test_a_checksum_without_a_sequence_number(self):
        data = Reply("96").encode(sequence="")
        assert data == b"96AZ" + checksum(b"96AZ").encode() + b"\r"

    def test_character_sets(self):
        reply = Reply("17").add("AJ", "Érable")
        assert reply.encode("cp850") == b"17AJ" + "Érable".encode("cp850") + b"|\r"
        assert reply.encode("utf-8") == "17AJÉrable|\r".encode("utf-8")

    def test_dates_in_local_time(self):
        moment = datetime(2026, 12, 7, 3, 30, 5, tzinfo=timezone.utc)
        assert sip_datetime(moment, ZoneInfo("America/New_York")) == "20261206    223005"
        assert len(sip_datetime(moment, timezone.utc)) == 18
