# test_kafka.py
#
# Tests for the Kafka publisher and reader with a fake producer and consumer, so no
# broker is needed: events go out as protobuf keyed by device, a lost event is logged,
# and the reader hands back decoded batches, skipping messages it cannot decode.
# Run using: python -m pytest  (from backend/)
##

import asyncio
import logging
from datetime import date
from types import SimpleNamespace

from app.rules.frames import AUDIO, Frame
from app.shared.codec import decode, encode
from app.shared.events import DAY_CLOSED, FRAMES, DayClosed
from app.shared.kafka import KafkaPublisher, KafkaReader, log_failed_delivery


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


def record(value, offset):
    return SimpleNamespace(value=value, partition=0, offset=offset)


def frame(seq):
    return Frame(2, AUDIO, 3, 1, seq, 1773446400000 + seq * 20, bytes(640), True)


def test_reader_waits_through_empty_reads_and_keeps_partition_order():
    consumer = FakeConsumer([
        {},
        {"p0": [record(encode(frame(1)), 0), record(encode(frame(2)), 1)],
         "p2": [record(encode(frame(9)), 0)]},
    ])
    batch = asyncio.run(KafkaReader(consumer, FRAMES).next_batch(1000))
    assert batch == [frame(1), frame(2), frame(9)]


def test_reader_skips_and_logs_a_message_it_cannot_decode(caplog):
    consumer = FakeConsumer([{"p0": [record(bytes([255, 255, 255]), 0), record(encode(frame(1)), 1)]}])
    with caplog.at_level(logging.ERROR, logger="kafka"):
        batch = asyncio.run(KafkaReader(consumer, FRAMES).next_batch(1000))
    assert batch == [frame(1)]
    assert "kafka_bad_message" in caplog.text

### EOF
