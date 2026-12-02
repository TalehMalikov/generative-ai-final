# ingest.py
#
# Accepts phone connections on the ingest port and turns each connection's
# bytes into frames. For now the frames are only counted; posting them to
# the event bus comes next.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] asyncio start_server: https://docs.python.org/3/library/asyncio-stream.html#asyncio.start_server
# [1] CONTRACT.md, Ports: listen on 0.0.0.0 inside the container

import asyncio
import itertools
import logging
from dataclasses import dataclass

from .frames import AUDIO, FrameParser
from .logs import log_event

READ_CHUNK_BYTES = 64 * 1024

log = logging.getLogger("ingest")
connection_ids = itertools.count(1)


@dataclass
class ConnectionStats:
    device_id: int | None = None
    bytes: int = 0
    audio: int = 0
    sensor: int = 0
    corrupt: int = 0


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
    Handles one phone connection from start to end, with its own parser,
    so a frame cut off by a disconnect is never glued to the next connection's bytes.

    :param reader: Stream the phone's bytes arrive on
    :param writer: Stream back to the phone, used only to close the connection
    :return: None
    """
    conn = f"c-{next(connection_ids)}"
    log_event(log, "connection_opened", conn=conn, peer=str(writer.get_extra_info("peername")))
    parser = FrameParser()
    stats = ConnectionStats()

    # read and parse until the phone closes the connection
    error = await read_frames(reader, parser, stats)
    if error:
        log_event(log, "connection_error", logging.WARNING, conn=conn, error=error)

    # close our side; bytes still waiting are a frame cut off by the disconnect
    writer.close()
    log_event(log, "connection_closed", conn=conn, device_id=stats.device_id, bytes=stats.bytes,
              audio=stats.audio, sensor=stats.sensor, corrupt=stats.corrupt,
              junk_bytes=parser.junk_bytes, cut_off_bytes=parser.leftover_bytes())


async def read_frames(reader, parser, stats):
    """
    Helper method for reading a connection until the phone closes it, parsing as bytes arrive.
    We never close it ourselves: every reconnect makes the phone resend data.

    :param reader: Stream the phone's bytes arrive on
    :param parser: This connection's frame parser
    :param stats: Counters for this connection, updated in place
    :return: Either error message in case of failure or None in case of success.
    """
    try:
        while chunk := await reader.read(READ_CHUNK_BYTES):
            stats.bytes += len(chunk)
            for frame in parser.feed(chunk):
                count_frame(frame, stats)
        return None
    except ConnectionError as e:
        return f"connection dropped: {e}"


def count_frame(frame, stats):
    """
    Helper method for adding one frame to the connection's counters.

    :param frame: A frame from the parser
    :param stats: Counters for this connection
    :return: None
    """
    if not frame.crc_ok:
        stats.corrupt += 1
        return
    stats.device_id = frame.device_id
    if frame.type == AUDIO:
        stats.audio += 1
    else:
        stats.sensor += 1

### EOF
