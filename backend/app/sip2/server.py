"""The SIP2 server: one TCP connection per machine, one message at a time.

Each message is read up to its carriage return (a line feed after it, which
some machines send, is ignored), answered by ``Handler``
(app/sip2/handlers.py) in a worker thread, since the database work is
synchronous, and the answer written back. A message whose checksum is
wrong gets "96", asking the machine to send it again; "97" from the machine gets
the last answer again. A connection is closed when the machine closes it,
after ``idle_seconds`` without a message, on a message longer than
``MAX_MESSAGE_BYTES`` or one that isn't SIP2, on a message other than
signing in or the status before signing in, or after
``MAX_FAILED_SIGN_INS`` failed sign-ins.

Failed sign-ins are also counted per address across connections: past
``MAX_FAILED_SIGN_INS_PER_ADDRESS`` within ``SIGN_IN_WINDOW_SECONDS`` an
address is refused without the password being checked, until the window
has passed.

With a certificate and key the server speaks TLS only. The SIP2 protocol
sends passwords and PINs as they are, so TLS, or a private network, is
needed wherever the traffic could be read.
"""

from __future__ import annotations

import asyncio
import logging
import ssl
import threading
import time
from collections import defaultdict, deque

from app.sip2.handlers import Connection, Handler
from app.sip2.protocol import MAX_MESSAGE_BYTES, Reply, SipError, parse

logger = logging.getLogger(__name__)

MAX_FAILED_SIGN_INS_PER_ADDRESS = 10
SIGN_IN_WINDOW_SECONDS = 15 * 60


class _SignInLimit:
    """Failed sign-ins per address, in a sliding window."""

    def __init__(self, limit: int = MAX_FAILED_SIGN_INS_PER_ADDRESS, window: float = SIGN_IN_WINDOW_SECONDS):
        self.limit = limit
        self.window = window
        self._failures: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, address: str, now: float) -> deque:
        failures = self._failures[address]
        while failures and now - failures[0] > self.window:
            failures.popleft()
        return failures

    def blocked(self, address: str) -> bool:
        with self._lock:
            return len(self._trim(address, time.monotonic())) >= self.limit

    def failed(self, address: str) -> None:
        with self._lock:
            self._trim(address, time.monotonic()).append(time.monotonic())


class Sip2Server:
    """Answers SIP2 connections with ``handler``."""

    def __init__(self, handler: Handler, *, idle_seconds: float = 600, sign_in_limit: _SignInLimit | None = None):
        self.handler = handler
        self.idle_seconds = idle_seconds
        self.sign_in_limit = sign_in_limit or _SignInLimit()

    def respond(self, conn: Connection, raw: bytes) -> tuple[bytes | None, bool]:
        """The bytes to send for ``raw``, and whether to close afterwards.
        Runs in a worker thread."""
        # Signing in is read in Latin-1: logins and passwords are plain
        # letters and digits, and the account's character set is not known.
        encoding = "latin-1" if raw[:2] == b"93" else conn.encoding
        try:
            message = parse(raw, encoding)
        except SipError as exc:
            logger.info("SIP2 %s: unreadable message (%s)", conn.address, exc)
            if str(exc) == "bad checksum":
                # Garbled on the way: ask for it again.
                return Reply("96").encode(conn.encoding, sequence=""), False
            # Not SIP2, or not a message this server knows: nothing to say.
            return None, True
        if message.code == "97":
            return conn.last_reply, False
        if message.code == "93" and self.sign_in_limit.blocked(conn.address):
            logger.warning("SIP2 %s: too many failed sign-ins; refused", conn.address)
            return Reply("94", "0").encode("latin-1", sequence=message.sequence), True
        try:
            outcome = self.handler.handle(conn, message)
        except Exception:
            logger.exception("SIP2 %s: message %s failed", conn.address, message.code)
            return None, True
        if message.code == "93" and conn.account_id is None:
            self.sign_in_limit.failed(conn.address)
        if outcome.reply is None:
            return None, outcome.close
        data = outcome.reply.encode(conn.encoding, sequence=message.sequence)
        conn.last_reply = data
        return data, outcome.close

    async def client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        address = peer[0] if isinstance(peer, tuple) and peer else str(peer or "")
        conn = Connection(address=address)
        logger.info("SIP2 %s: connected", address)
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(reader.readuntil(b"\r"), timeout=self.idle_seconds)
                except (asyncio.IncompleteReadError, ConnectionError):
                    break
                except asyncio.LimitOverrunError:
                    logger.info("SIP2 %s: message too long; closing", address)
                    break
                except TimeoutError:
                    logger.info("SIP2 %s: idle; closing", address)
                    break
                raw = raw.lstrip(b"\n").rstrip(b"\r")
                if not raw.strip():
                    continue
                data, close = await asyncio.to_thread(self.respond, conn, raw)
                if data:
                    writer.write(data)
                    await writer.drain()
                if close:
                    break
        finally:
            logger.info("SIP2 %s: disconnected", address)
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, ssl.SSLError):
                pass

    async def start(self, host: str, port: int, ssl_context: ssl.SSLContext | None = None) -> asyncio.Server:
        return await asyncio.start_server(self.client, host, port, ssl=ssl_context, limit=MAX_MESSAGE_BYTES)


def tls_context(cert_file: str, key_file: str) -> ssl.SSLContext:
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_file, key_file)
    return context
