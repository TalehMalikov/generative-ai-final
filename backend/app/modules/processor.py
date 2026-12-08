# processor.py
#
# Reads frames from Kafka and saves them to Postgres in batches, with their offsets:
# unwraps seq, drops duplicates by identity, counts duplicates and corrupt frames,
# and posts conversation-closed when a conversation ends. Its day timer closes a
# device-day once the phone goes quiet and posts day-closed.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, Counting rules: duplicates_dropped (audio only) and corrupt_dropped
# [1] asyncpg transactions: https://magicstack.github.io/asyncpg/current/api/index.html#transactions

import asyncio
import logging
from collections import Counter
from dataclasses import dataclass, field

from ..rules.frames import AUDIO, decode_sensor
from ..rules.report import utc_day
from ..shared import store
from ..shared.db import DB_ERRORS
from ..shared.events import CONVERSATION_CLOSED, DAY_CLOSED, FRAMES, ConversationClosed, DayClosed
from ..shared.logs import log_event

BATCH_SIZE = 1000
RETRY_SECONDS = 1
TIMER_SECONDS = 1

log = logging.getLogger("processor")


@dataclass
class BatchRows:
    audio: list = field(default_factory=list)       # rows for store.insert_audio
    sensors: list = field(default_factory=list)     # rows for store.insert_sensors
    received: Counter = field(default_factory=Counter)  # valid audio frames per (device, day)
    corrupt: Counter = field(default_factory=Counter)   # corrupt frames per (device, day)
    days: set = field(default_factory=set)          # every (device, day) the batch touches
    conversations: list = field(default_factory=list)  # (device, day, start_ms, end_ms) that ended
    offsets: dict = field(default_factory=dict)     # Kafka partition -> next offset, saved with the batch


async def run_processor(pool, reader, bus, unwrapper, tracker):
    """
    Main loop: takes frames from Kafka in batches and saves each batch with its offsets,
    retrying until it is saved, so a database outage only makes the Processor fall behind
    in Kafka and never drops frames. Conversations that ended are posted only after they are saved.

    :param pool: Connection pool
    :param reader: KafkaReader on the frames topic
    :param bus: KafkaPublisher, for conversation-closed
    :param unwrapper: SeqUnwrapper, already holding the saved counters
    :param tracker: ConversationTracker
    :return: None, runs until stopped
    """
    while True:
        frames, offsets = await reader.next_batch(BATCH_SIZE)
        rows = prepare_rows(frames, unwrapper, tracker)
        rows.offsets = offsets
        while error := await save_rows(pool, rows):
            log_event(log, "batch_retry", logging.WARNING, error=error)
            await asyncio.sleep(RETRY_SECONDS)
        log_event(log, "batch_saved", logging.DEBUG, audio=len(rows.audio), sensors=len(rows.sensors))
        for device_id, day, start_ms, end_ms in rows.conversations:
            await bus.publish(CONVERSATION_CLOSED, ConversationClosed(device_id, day, start_ms, end_ms))


def prepare_rows(frames, unwrapper, tracker):
    """
    Helper method for turning a batch of frames into database rows.

    :param frames: Frames from Kafka, valid and corrupt
    :param unwrapper: SeqUnwrapper
    :param tracker: ConversationTracker
    :return: BatchRows
    """
    rows = BatchRows()
    for frame in frames:
        key = (frame.device_id, utc_day(frame.timestamp_ms))
        rows.days.add(key)
        if not frame.crc_ok:
            rows.corrupt[key] += 1
            continue

        _, boot_id, _, seq = unwrapper.unwrap(frame)
        ended = tracker.add(frame.device_id, frame.timestamp_ms, frame.type == AUDIO)
        if ended:
            rows.conversations.append((frame.device_id, utc_day(ended[0])) + ended)
        if frame.type == AUDIO:
            rows.audio.append((frame.device_id, boot_id, seq, frame.timestamp_ms, key[1], frame.payload))
            rows.received[key] += 1
        else:
            reading = decode_sensor(frame)
            rows.sensors.append((frame.device_id, boot_id, seq, frame.timestamp_ms, key[1],
                                 reading.heart_rate, reading.steps, reading.temperature_c))
    return rows


async def save_rows(pool, rows):
    """
    Helper method for saving one batch in a single transaction: frames first, then the
    device-day counters, then the Kafka offsets. A crash saves all of them or none, so a
    batch is never counted twice and never lost.

    :param pool: Connection pool
    :param rows: BatchRows
    :return: Either error message in case of failure or None in case of success.
    """
    try:
        # [1]
        async with pool.acquire() as conn, conn.transaction():
            inserted = await store.insert_audio(conn, rows.audio)
            await store.insert_sensors(conn, rows.sensors)
            await store.add_conversations(conn, rows.conversations)
            # [0] audio frames received but not inserted were already saved: duplicates
            await store.touch_days(conn, [
                (device_id, day, rows.received[(device_id, day)] - inserted[(device_id, day)],
                 rows.corrupt[(device_id, day)])
                for device_id, day in rows.days])
            await store.save_offsets(conn, FRAMES, rows.offsets)
        return None
    except DB_ERRORS as e:
        return f"batch save error: {e}"


async def load_saved_offsets(pool):
    """
    Helper method for reading how far the frames topic has been saved, retrying until
    Postgres answers: going on from anywhere else would lose frames or count them twice.

    :param pool: Connection pool
    :return: Dict of partition to the next offset to read
    """
    while True:
        try:
            return await store.load_offsets(pool, FRAMES)
        except DB_ERRORS as e:
            log_event(log, "offsets_retry", logging.WARNING, error=str(e))
            await asyncio.sleep(RETRY_SECONDS)


async def run_day_timer(pool, bus, quiet_seconds):
    """
    Main loop: every second, closes the days whose phone has gone quiet and posts day-closed.

    :param pool: Connection pool
    :param bus: KafkaPublisher
    :param quiet_seconds: How long a phone must send nothing before its day closes
    :return: None, runs until stopped
    """
    while True:
        await asyncio.sleep(TIMER_SECONDS)
        try:
            closed = await store.close_quiet_days(pool, quiet_seconds)
        except DB_ERRORS as e:
            log_event(log, "day_timer_error", logging.WARNING, error=str(e))
            continue
        for day in closed:
            log_event(log, "day_closed", device_id=day["device_id"], date=day["day"], version=day["version"])
            await bus.publish(DAY_CLOSED, DayClosed(day["device_id"], day["day"], day["version"]))

### EOF
