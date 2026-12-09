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
    offsets: dict = field(default_factory=dict)     # Kafka partition -> (first, next) offset, saved with the batch
    tracker: list = field(default_factory=list)     # rows for store.save_conversation_state


async def run_processor(pool, reader, bus, unwrapper, tracker):
    """
    Main loop: takes frames from Kafka in batches and saves each batch with its offsets,
    retrying until it is saved, so a database outage only makes the Processor fall behind
    in Kafka and never drops frames. A handover of its partitions waits for the batch being
    saved. A batch another Processor saved first is dropped, and reading goes on from the
    saved offsets. Conversations that ended are posted only after they are saved.

    :param pool: Connection pool
    :param reader: KafkaReader on the frames topic
    :param bus: KafkaPublisher, for conversation-closed
    :param unwrapper: SeqUnwrapper, brought up to date by prepare_partitions
    :param tracker: ConversationTracker
    :return: None, runs until stopped
    """
    while True:
        frames, offsets = await reader.next_batch(BATCH_SIZE)
        # a handover of these partitions waits until this batch is saved
        async with reader.saving():
            rows = prepare_rows(frames, unwrapper, tracker)
            rows.offsets = offsets
            try:
                while error := await save_rows(pool, rows):
                    log_event(log, "batch_retry", logging.WARNING, error=error)
                    await asyncio.sleep(RETRY_SECONDS)
            except store.AlreadySaved as e:
                # these partitions moved during the batch, and their new Processor saved it first
                log_event(log, "batch_already_saved", logging.WARNING, error=str(e))
                await reader.rewind()
                continue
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
    rows, followed = BatchRows(), set()
    for frame in frames:
        key = (frame.device_id, utc_day(frame.timestamp_ms))
        rows.days.add(key)
        if not frame.crc_ok:
            rows.corrupt[key] += 1
            continue

        _, boot_id, _, seq = unwrapper.unwrap(frame)
        followed.add(frame.device_id)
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
    # saved with the frames, so the next Processor to read these devices goes on from here
    rows.tracker = tracker.state_of(followed)
    return rows


async def save_rows(pool, rows):
    """
    Helper method for saving one batch in a single transaction: the Kafka offsets first,
    then the frames, the conversations' state and the device-day counters. A crash saves all
    of them or none, so a batch is never counted twice and never lost. Claiming the offsets first locks the
    partitions, so a second Processor holding them during a handover waits, then finds them
    already saved.

    :param pool: Connection pool
    :param rows: BatchRows
    :return: Either error message in case of failure or None in case of success.
             Raises store.AlreadySaved, after rolling back, if another Processor saved the batch.
    """
    try:
        # [1]
        async with pool.acquire() as conn, conn.transaction():
            await store.save_offsets(conn, FRAMES, rows.offsets)
            inserted = await store.insert_audio(conn, rows.audio)
            await store.insert_sensors(conn, rows.sensors)
            await store.add_conversations(conn, rows.conversations)
            await store.save_conversation_state(conn, rows.tracker)
            # [0] audio frames received but not inserted were already saved: duplicates
            await store.touch_days(conn, [
                (device_id, day, rows.received[(device_id, day)] - inserted[(device_id, day)],
                 rows.corrupt[(device_id, day)])
                for device_id, day in rows.days])
        return None
    except DB_ERRORS as e:
        return f"batch save error: {e}"


async def prepare_partitions(pool, unwrapper, tracker):
    """
    Helper method for getting ready to read partitions Kafka just handed over: reads how far
    each was saved, brings the seq counters up to date with frames other Processors saved,
    and picks up each device's conversation where its last saved batch left it.
    Retries until Postgres answers: going on from anywhere else would lose frames or count them twice.

    :param pool: Connection pool
    :param unwrapper: SeqUnwrapper
    :param tracker: ConversationTracker
    :return: Dict of partition to the next offset to read
    """
    while True:
        try:
            offsets = await store.load_offsets(pool, FRAMES)
            # read after the offsets, so the counters are at least as far along as the reading
            unwrapper.catch_up(await store.load_last_seqs(pool))
            # if another Processor saves in between, the state is ahead of these offsets, but
            # then the first batch read from them is refused (AlreadySaved) and this runs again
            tracker.restore(await store.load_conversation_state(pool))
            return offsets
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
