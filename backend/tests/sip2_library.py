"""A library's SIP2 server, for tests: it knows a few cards, and can be made to
misbehave as some do. Serve it with tests.z3950_library.serving."""
from __future__ import annotations

import asyncio

from app.sip2 import protocol
from app.sip2.protocol import checksum


class Cards:
    """``people`` are whose cards it knows: a card's PIN, then anything else it
    says of them (name, email, phone, blocked). How it misbehaves:

    login       (user, password): it wants these first
    silent      it never answers
    hang_up     it closes the connection instead of answering
    answer      it answers with this, whatever it is asked
    end         what an answer ends with
    checksums   whether it sends them
    leaves_out  fields it doesn't send
    """

    def __init__(self, people=None, *, login=None, silent=False, hang_up=False, answer=None, end=b"\r", checksums=True,
                 leaves_out=(), institution="MAIN", encoding="utf-8"):
        self.people = {card: (pin, more) for card, (pin, more) in (people or {}).items()}
        self.login, self.silent, self.hang_up, self.answer, self.end = login, silent, hang_up, answer, end
        self.checksums, self.leaves_out, self.institution, self.encoding = checksums, leaves_out, institution, encoding
        self.heard: list[protocol.Message] = []

    def told(self, code):
        """The fields of each message with that code."""
        return [dict(m.fields) for m in self.heard if m.code == code]

    def _say(self, code, fixed, fields, sequence) -> bytes:
        text = code + fixed + "".join(f"{k}{v}|" for k, v in fields if k not in self.leaves_out)
        data = text.encode(self.encoding)
        if self.checksums and sequence:
            data += f"AY{sequence}AZ".encode()
            data += checksum(data).encode()
        return data + self.end

    def _answer(self, m: protocol.Message) -> bytes:
        said = dict(m.fields)
        when = "20261209    120000"
        if m.code == "93":
            ok = (said.get("CN"), said.get("CO")) == self.login
            return self._say("94", "1" if ok else "0", (), m.sequence)
        if m.code == "99":
            return self._say("98", "YYYYYY" + "600003" + when + "2.00", (("AO", self.institution), ("AM", "A library")),
                             m.sequence)
        pin, more = self.people.get(said["AA"], (None, {}))
        status = ("Y" if more.get("blocked") else " ") + " " * 13
        return self._say("64", status + "001" + when + "0000" * 6, (
            ("AO", self.institution), ("AA", said["AA"]), ("AE", more.get("name", "")), ("BL", "Y" if pin else "N"),
            ("CQ", "Y" if pin and pin == said.get("AD") else "N"),
            ("BE", more.get("email", "")), ("BF", more.get("phone", ""))), m.sequence)

    async def _serve(self, reader, writer):
        try:
            while line := await reader.readuntil(b"\r"):
                self.heard.append(protocol.parse(line))
                if self.silent:
                    await asyncio.sleep(60)
                if self.hang_up:
                    break
                writer.write(self.answer if self.answer is not None else self._answer(self.heard[-1]))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()
