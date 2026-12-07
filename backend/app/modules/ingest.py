# ingest.py
#
# Accepts phone connections on the ingest port, turns each connection's bytes
# into frames, and posts every frame to the frames topic. For now it posts to both
# the in-memory event bus (the Processor still reads there) and Kafka: a dual write
# while the modules move to Kafka one at a time.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] asyncio start_server: https://docs.python.org/3/library/asyncio-stream.html#asyncio.start_server
# [1] docs/challenge/CONTRACT.md, Ports: listen on 0.0.0.0 inside the container

import asyncio
import functools
import itertools
import logging
from dataclasses import dataclass

from ..rules.frames import AUDIO, FrameParser, HeaderCheck
from ..shared.events import FRAMES
from ..shared.kafka import KAFKA_ERRORS
from ..shared.logs import log_event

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


async def start_ingest_server(port, bus, kafka):
    """
    Helper method for opening the ingest port for phones.

    :param port: TCP port to listen on
    :param bus: EventBus the frames are posted to
    :param kafka: KafkaPublisher the frames are also posted to
    :return: Either error message in case of failure or the running server in case of success.
    """
    try:
        # [0], [1]
        server = await asyncio.start_server(functools.partial(handle_connection, bus, kafka),
                                            host="0.0.0.0", port=port)
        log_event(log, "ingest_listening", port=port)
        return None, server
    except OSError as e:
        return f"cannot open ingest port {port}: {e}", None


async def handle_connection(bus, kafka, reader, writer):
    """
    Handles one phone connection from start to end, with its own parser,
    so a frame cut off by a disconnect is never glued to the next connection's bytes.

    :param bus: EventBus the frames are posted to
    :param kafka: KafkaPublisher the frames are also posted to
    :param reader: Stream the phone's bytes arrive on
    :param writer: Stream back to the phone, used only to close the connection
    :return: None
    """
    conn = f"c-{next(connection_ids)}"
    log_event(log, "connection_opened", conn=conn, peer=str(writer.get_extra_info("peername")))
    parser = FrameParser()
    headers = HeaderCheck()
    stats = ConnectionStats()

    # read, parse and post frames until the phone closes the connection
    error = await read_frames(reader, parser, headers, stats, bus, kafka)
    if error:
        log_event(log, "connection_error", logging.WARNING, conn=conn, error=error)

    # close our side; bytes still waiting are a frame cut off by the disconnect
    writer.close()
    log_event(log, "connection_closed", conn=conn, device_id=stats.device_id, bytes=stats.bytes,
              audio=stats.audio, sensor=stats.sensor, corrupt=stats.corrupt,
              damaged_headers=headers.rejected + len(headers.pending),
              junk_bytes=parser.junk_bytes, cut_off_bytes=parser.leftover_bytes())


async def read_frames(reader, parser, headers, stats, bus, kafka):
    """
    Helper method for reading a connection until the phone closes it, parsing as bytes arrive
    and posting each frame. We close it ourselves only if Kafka cannot take frames: every
    reconnect makes the phone resend. If a bus is full, posting waits, reading pauses,
    and TCP slows the phone down.

    :param reader: Stream the phone's bytes arrive on
    :param parser: This connection's frame parser
    :param headers: This connection's HeaderCheck, which drops corrupt frames with damaged headers
    :param stats: Counters for this connection, updated in place
    :param bus: EventBus the frames are posted to
    :param kafka: KafkaPublisher the frames are also posted to
    :return: Either error message in case of failure or None in case of success.
    """
    try:
        while chunk := await reader.read(READ_CHUNK_BYTES):
            stats.bytes += len(chunk)
            for parsed in parser.feed(chunk):
                for frame in headers.check(parsed):
                    count_frame(frame, stats)
                    await bus.publish(FRAMES, frame)
                    await kafka.publish(FRAMES, frame)
        return None
    except ConnectionError as e:
        return f"connection dropped: {e}"
    except KAFKA_ERRORS as e:
        return f"kafka cannot take frames: {e!r}"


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
