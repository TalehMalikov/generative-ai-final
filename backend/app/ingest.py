# ingest.py
#
# Accepts phone connections on the ingest port and reads their bytes.
# For now the bytes are only counted; the frame parser comes next.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] asyncio start_server: https://docs.python.org/3/library/asyncio-stream.html#asyncio.start_server
# [1] CONTRACT.md, Ports: listen on 0.0.0.0 inside the container

import asyncio
import itertools
import logging

from .logs import log_event

READ_CHUNK_BYTES = 64 * 1024

log = logging.getLogger("ingest")
connection_ids = itertools.count(1)


async def start_ingest_server(port):
    """
    Helper method for opening the ingest port for phones.

    :param port: TCP port to listen on
    :return: Either error message in case of failure or the running server in case of success.
    """
    try:
        # [0], [1]
        server = await asyncio.start_server(handle_connection, host="0.0.0.0", port=port)
        log_event(log, "ingest_listening", port=port)
        return None, server
    except OSError as e:
        return f"cannot open ingest port {port}: {e}", None


async def handle_connection(reader, writer):
    """
    Handles one phone connection from start to end.

    :param reader: Stream the phone's bytes arrive on
    :param writer: Stream back to the phone, used only to close the connection
    :return: None
    """
    conn = f"c-{next(connection_ids)}"
    log_event(log, "connection_opened", conn=conn, peer=str(writer.get_extra_info("peername")))

    # read until the phone closes the connection
    error, total_bytes = await read_until_closed(reader)
    if error:
        log_event(log, "connection_error", logging.WARNING, conn=conn, error=error)

    # close our side and record what we received
    writer.close()
    log_event(log, "connection_closed", conn=conn, bytes=total_bytes)


async def read_until_closed(reader):
    """
    Helper method for reading a connection until the phone closes it.
    We never close it ourselves: every reconnect makes the phone resend data.

    :param reader: Stream the phone's bytes arrive on
    :return: Either error message in case of failure or None in case of success, and the bytes read.
    """
    total_bytes = 0
    try:
        while chunk := await reader.read(READ_CHUNK_BYTES):
            total_bytes += len(chunk)
        return None, total_bytes
    except ConnectionError as e:
        return f"connection dropped: {e}", total_bytes

### EOF
