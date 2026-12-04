"""The Z39.50 server: one TCP connection per client, one request at a time.

Each request is a BER element, read until all of it has arrived, decoded
(app/z3950/protocol.py), answered by a ``Connection`` (app/z3950/handlers.py)
in a worker thread, since the database work is synchronous, and the answer
written back. A connection is closed when the client closes it or sends
Close, after ``idle_seconds`` without a request, on a request longer than
``MAX_REQUEST_BYTES``, on one that isn't Z39.50, and on anything but Init
first. Z39.50 is a read-only search of the public catalog here: no
passwords cross it.
"""

from __future__ import annotations

import asyncio
import logging

from app.z3950 import ber, protocol
from app.z3950.handlers import Connection

logger = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 64 * 1024
MAX_CONNECTIONS = 200


class Z3950Server:
    def __init__(self, connection_factory, *, idle_seconds: float = 600):
        self.connection_factory = connection_factory
        self.idle_seconds = idle_seconds
        self._slots = asyncio.Semaphore(MAX_CONNECTIONS)

    async def start(self, host: str, port: int) -> asyncio.base_events.Server:
        return await asyncio.start_server(self._serve, host, port)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        if self._slots.locked():
            writer.close()
            return
        async with self._slots:
            connection: Connection = self.connection_factory()
            buffer = b""
            try:
                while True:
                    # Every request is a context-class, constructed element:
                    # anything else (an HTTP request, say) is closed at once,
                    # not waited on for the length its first bytes seem to give.
                    if buffer and buffer[0] & 0xE0 != ber.CONTEXT | 0x20:
                        logger.info("Z39.50 %s: not a Z39.50 request; closing", peer)
                        writer.write(protocol.close(None, protocol.PROTOCOL_ERROR, "Not a Z39.50 request"))
                        break
                    try:
                        size = ber.element_size(buffer)
                    except ber.BerError as error:
                        logger.info("Z39.50 %s: %s; closing", peer, error)
                        writer.write(protocol.close(None, protocol.PROTOCOL_ERROR, str(error)))
                        break
                    if size is not None and size > MAX_REQUEST_BYTES:
                        logger.info("Z39.50 %s: a request of %s bytes; closing", peer, size)
                        writer.write(protocol.close(None, protocol.PROTOCOL_ERROR, "Request too large"))
                        break
                    if size is None or len(buffer) < size:
                        chunk = await asyncio.wait_for(reader.read(65536), timeout=self.idle_seconds)
                        if not chunk:
                            break
                        buffer += chunk
                        if len(buffer) > MAX_REQUEST_BYTES + 16:
                            writer.write(protocol.close(None, protocol.PROTOCOL_ERROR, "Request too large"))
                            break
                        continue
                    data, buffer = buffer[:size], buffer[size:]
                    try:
                        request = protocol.parse(data)
                    except ber.BerError as error:
                        logger.info("Z39.50 %s: %s; closing", peer, error)
                        writer.write(protocol.close(None, protocol.PROTOCOL_ERROR, str(error)))
                        break
                    answer, done = await asyncio.to_thread(connection.handle, request)
                    writer.write(answer)
                    await writer.drain()
                    if done:
                        break
            except asyncio.TimeoutError:
                writer.write(protocol.close(None, protocol.LACK_OF_ACTIVITY))
            except (ConnectionError, asyncio.IncompleteReadError):
                pass
            except Exception:  # noqa: BLE001 - one connection's failure must not stop the server
                logger.exception("Z39.50 %s: failed", peer)
                try:
                    writer.write(protocol.close(None, protocol.SYSTEM_PROBLEM))
                except Exception:  # noqa: BLE001
                    pass
            finally:
                try:
                    await writer.drain()
                    writer.close()
                    await writer.wait_closed()
                except Exception:  # noqa: BLE001
                    pass
