# test_kafka.py
#
# Tests for the Kafka publisher and reader with a fake producer and consumer, so no
# broker is needed: events go out as protobuf keyed by device, a lost event is logged,
# the reader hands back decoded batches with their offsets, the Processor saves those
# offsets in the same transaction as the frames, and a restart goes on from them.
# Run using: python -m pytest  (from backend/)
##

import asyncio
import logging
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date
from types import SimpleNamespace

from aiokafka import TopicPartition

from app.modules import processor
from app.rules.frames import AUDIO, Frame
from app.shared.codec import decode, encode
from app.shared.events import DAY_CLOSED, FRAMES, DayClosed
from app.shared.kafka import KafkaPublisher, KafkaReader, SeekToSaved, log_failed_delivery


class FakeProducer:
    """
    Stands in for AIOKafkaProducer: remembers what was sent, and the broker "confirms" at once.
    """

    def __init__(self):
        self.sent = []

    async def send(self, topic, value, key):
        self.sent.append((topic, value, key))
        delivery = asyncio.get_running_loop().create_future()
        delivery.set_result(None)
        return delivery


def test_event_goes_out_as_protobuf_keyed_by_device():
    producer = FakeProducer()
    event = DayClosed(3, date(2026, 3, 14), 21736)
    asyncio.run(KafkaPublisher(producer).publish(DAY_CLOSED, event))

    [(topic, value, key)] = producer.sent
    assert topic == DAY_CLOSED
    assert key == b"3"
    assert decode(DAY_CLOSED, value) == (None, event)


def test_event_kafka_did_not_store_is_logged(caplog):
    async def fail():
        delivery = asyncio.get_running_loop().create_future()
        delivery.set_exception(TimeoutError("broker gone"))
        log_failed_delivery(delivery)

    with caplog.at_level(logging.ERROR, logger="kafka"):
        asyncio.run(fail())
    assert "kafka_delivery_failed" in caplog.text


class FakeConsumer:
    """
    Stands in for AIOKafkaConsumer: each getmany() hands out the next prepared read.
    """

    def __init__(self, reads):
        self.reads = list(reads)

    async def getmany(self, timeout_ms, max_records):
        return self.reads.pop(0)


def record(value, partition, offset):
    return SimpleNamespace(value=value, partition=partition, offset=offset)


def frame(seq):
    return Frame(2, AUDIO, 3, 1, seq, 1773446400000 + seq * 20, bytes(640), True)


def test_reader_waits_through_empty_reads_and_keeps_partition_order():
    consumer = FakeConsumer([
        {},
        {"p0": [record(encode(frame(1)), 0, 40), record(encode(frame(2)), 0, 41)],
         "p2": [record(encode(frame(9)), 2, 7)]},
    ])
    batch, offsets = asyncio.run(KafkaReader(consumer, FRAMES).next_batch(1000))
    assert batch == [frame(1), frame(2), frame(9)]
    assert offsets == {0: 42, 2: 8}


def test_reader_skips_and_logs_a_message_it_cannot_decode(caplog):
    consumer = FakeConsumer([
        {"p0": [record(bytes([255, 255, 255]), 0, 5)]},
        {"p0": [record(encode(frame(1)), 0, 6)]},
    ])
    with caplog.at_level(logging.ERROR, logger="kafka"):
        batch, offsets = asyncio.run(KafkaReader(consumer, FRAMES).next_batch(1000))
    assert batch == [frame(1)]
    assert offsets == {0: 7}
    assert "kafka_bad_message" in caplog.text


class FakePool:
    """
    Stands in for the asyncpg pool: its one connection knows whether it is inside a transaction.
    """

    def __init__(self):
        self.conn = SimpleNamespace(in_transaction=False, transaction=self.transaction)

    @asynccontextmanager
    async def acquire(self):
        yield self.conn

    @asynccontextmanager
    async def transaction(self):
        self.conn.in_transaction = True
        yield
        self.conn.in_transaction = False


def test_offsets_are_saved_in_the_same_transaction_as_the_frames(monkeypatch):
    saved = []

    async def no_rows(conn, rows):
        return Counter()

    async def save_offsets(conn, topic, offsets):
        saved.append((topic, offsets, conn.in_transaction))

    for name in ("insert_audio", "insert_sensors", "add_conversations", "touch_days"):
        monkeypatch.setattr(processor.store, name, no_rows)
    monkeypatch.setattr(processor.store, "save_offsets", save_offsets)

    rows = processor.BatchRows(offsets={0: 42, 2: 8})
    assert asyncio.run(processor.save_rows(FakePool(), rows)) is None
    assert saved == [(FRAMES, {0: 42, 2: 8}, True)]


def test_failed_offset_save_fails_the_whole_batch(monkeypatch):
    async def no_rows(conn, rows):
        return Counter()

    async def database_down(conn, topic, offsets):
        raise OSError("database is down")

    for name in ("insert_audio", "insert_sensors", "add_conversations", "touch_days"):
        monkeypatch.setattr(processor.store, name, no_rows)
    monkeypatch.setattr(processor.store, "save_offsets", database_down)

    # an error here makes run_processor retry the batch, frames and offsets together
    assert asyncio.run(processor.save_rows(FakePool(), processor.BatchRows(offsets={0: 42})))


def test_assigned_partitions_go_on_from_their_saved_offsets():
    seeks = []
    consumer = SimpleNamespace(seek=lambda partition, offset: seeks.append((partition.partition, offset)))

    async def load_offsets():
        return {0: 42, 2: 8}

    # partition 1 has nothing saved yet, so it is left to start from its oldest event
    assigned = [TopicPartition(FRAMES, 0), TopicPartition(FRAMES, 1), TopicPartition(FRAMES, 2)]
    asyncio.run(SeekToSaved(consumer, load_offsets).on_partitions_assigned(assigned))
    assert seeks == [(0, 42), (2, 8)]


def test_saved_offsets_are_retried_until_postgres_answers(monkeypatch):
    calls = []

    async def flaky(pool, topic):
        calls.append(topic)
        if len(calls) == 1:
            raise OSError("database is down")
        return {0: 42}

    monkeypatch.setattr(processor, "RETRY_SECONDS", 0)
    monkeypatch.setattr(processor.store, "load_offsets", flaky)
    assert asyncio.run(processor.load_saved_offsets(None)) == {0: 42}
    assert calls == [FRAMES, FRAMES]

### EOF
