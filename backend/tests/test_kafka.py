# test_kafka.py
#
# Tests for the Kafka publisher and reader with a fake producer and consumer, so no
# broker is needed: events go out as protobuf keyed by device, a lost event is logged,
# the reader hands back decoded batches with their offsets, drops what it reads before a
# handover's seek, the Processor saves those offsets in the same transaction as the
# frames, a restart goes on from them, a handover
# waits for the batch being saved (but not forever), a batch another Processor saved
# first is dropped, and readers whose work is safe to repeat commit their offsets to
# Kafka after the work.
# Run using: python -m pytest  (from backend/)
##

import asyncio
import logging
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date
from types import SimpleNamespace

import pytest
from aiokafka import TopicPartition
from aiokafka.errors import CommitFailedError

from app.modules import processor
from app.rules.conversations import ConversationTracker
from app.rules.frames import AUDIO, Frame
from app.rules.repair import SeqUnwrapper
from app.shared import kafka, store
from app.shared.codec import decode, encode
from app.shared.events import CONVERSATION_CLOSED, DAY_CLOSED, FRAMES, DayClosed
from app.shared.kafka import KafkaPublisher, KafkaReader, SeekToSaved, log_failed_delivery, run_consumer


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
    assert offsets == {0: (40, 42), 2: (7, 8)}


def test_reader_skips_and_logs_a_message_it_cannot_decode(caplog):
    consumer = FakeConsumer([
        {"p0": [record(bytes([255, 255, 255]), 0, 5)]},
        {"p0": [record(encode(frame(1)), 0, 6)]},
    ])
    with caplog.at_level(logging.ERROR, logger="kafka"):
        batch, offsets = asyncio.run(KafkaReader(consumer, FRAMES).next_batch(1000))
    assert batch == [frame(1)]
    # the skipped message is part of the batch's range too
    assert offsets == {0: (5, 7)}
    assert "kafka_bad_message" in caplog.text


class SeekingConsumer(FakeConsumer):
    """
    A FakeConsumer whose handover finishes its seeks between the first read and the second.
    """

    def __init__(self, reads):
        super().__init__(reads)
        self.reads_given = 0

    async def getmany(self, timeout_ms, max_records):
        self.listener.ready = self.reads_given > 0
        self.reads_given += 1
        return await super().getmany(timeout_ms, max_records)


def test_reader_drops_what_it_reads_before_the_seek_to_saved_offsets(caplog):
    consumer = SeekingConsumer([
        # aiokafka fetches from the oldest event while the saved offsets load
        {"p2": [record(encode(frame(0)), 2, 0), record(encode(frame(1)), 2, 1)]},
        {"p2": [record(encode(frame(1100)), 2, 1100)]},
    ])
    consumer.listener = SeekToSaved(consumer, None)
    with caplog.at_level(logging.INFO, logger="kafka"):
        batch, offsets = asyncio.run(KafkaReader(consumer, FRAMES, consumer.listener).next_batch(1000))
    assert batch == [frame(1100)]
    assert offsets == {2: (1100, 1101)}
    assert "kafka_early_read_dropped" in caplog.text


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


def test_offsets_are_claimed_first_in_the_same_transaction_as_the_frames(monkeypatch):
    calls = []

    async def save_frames(conn, rows):
        calls.append("frames")
        return Counter()

    async def save_offsets(conn, topic, offsets):
        calls.append((topic, offsets, conn.in_transaction))

    for name in ("insert_audio", "insert_sensors", "add_conversations", "save_conversation_state", "touch_days"):
        monkeypatch.setattr(processor.store, name, save_frames)
    monkeypatch.setattr(processor.store, "save_offsets", save_offsets)

    rows = processor.BatchRows(offsets={0: (40, 42), 2: (7, 8)})
    assert asyncio.run(processor.save_rows(FakePool(), rows)) is None
    assert calls == [(FRAMES, {0: (40, 42), 2: (7, 8)}, True)] + ["frames"] * 5


def test_failed_offset_save_fails_the_whole_batch(monkeypatch):
    async def no_rows(conn, rows):
        return Counter()

    async def database_down(conn, topic, offsets):
        raise OSError("database is down")

    for name in ("insert_audio", "insert_sensors", "add_conversations", "save_conversation_state", "touch_days"):
        monkeypatch.setattr(processor.store, name, no_rows)
    monkeypatch.setattr(processor.store, "save_offsets", database_down)

    # an error here makes run_processor retry the batch, frames and offsets together
    assert asyncio.run(processor.save_rows(FakePool(), processor.BatchRows(offsets={0: (41, 42)})))


class FakeConn:
    """
    Stands in for a connection holding saved offsets: the compare-and-set save goes
    through only if the saved offset is not past the batch's first offset.
    """

    def __init__(self, saved):
        self.saved = dict(saved)
        self.order = []

    async def fetchval(self, sql, topic, partition, after, first):
        self.order.append(partition)
        if self.saved.get(partition, first) > first:
            return None
        self.saved[partition] = after
        return True


def test_offsets_save_when_nobody_saved_past_the_batch():
    conn = FakeConn({0: 40})
    asyncio.run(store.save_offsets(conn, FRAMES, {2: (0, 8), 0: (40, 42)}))
    # partitions in the same order every time, so two Processors never wait on each other
    assert conn.order == [0, 2]
    assert conn.saved == {0: 42, 2: 8}


def test_batch_another_processor_saved_first_is_refused():
    # it saved partition 2 up to 1100 while this one still holds the batch from 100
    with pytest.raises(store.AlreadySaved):
        asyncio.run(store.save_offsets(FakeConn({2: 1100}), FRAMES, {2: (100, 1100)}))


def test_already_saved_batch_is_not_an_error_to_retry(monkeypatch):
    async def no_rows(conn, rows):
        return Counter()

    async def already_saved(conn, topic, offsets):
        raise store.AlreadySaved("frames partition 2 already saved past offset 100")

    for name in ("insert_audio", "insert_sensors", "add_conversations", "save_conversation_state", "touch_days"):
        monkeypatch.setattr(processor.store, name, no_rows)
    monkeypatch.setattr(processor.store, "save_offsets", already_saved)

    # retrying would never succeed, so it goes up to run_processor instead
    with pytest.raises(store.AlreadySaved):
        asyncio.run(processor.save_rows(FakePool(), processor.BatchRows(offsets={2: (100, 1100)})))


def test_assigned_partitions_go_on_from_their_saved_offsets():
    seeks = []
    consumer = SimpleNamespace(seek=lambda partition, offset: seeks.append((partition.partition, offset)))

    async def load_offsets():
        return {0: 42, 2: 8}

    # partition 1 has nothing saved yet, so it starts from its oldest event
    assigned = [TopicPartition(FRAMES, 0), TopicPartition(FRAMES, 1), TopicPartition(FRAMES, 2)]
    listener = SeekToSaved(consumer, load_offsets)
    asyncio.run(listener.on_partitions_assigned(assigned))
    assert seeks == [(0, 42), (1, 0), (2, 8)]
    # every partition is in place, so the reader keeps what it reads from now on
    assert listener.ready


def test_rewind_goes_back_to_the_saved_offsets():
    seeks = []
    consumer = SimpleNamespace(assignment=lambda: {TopicPartition(FRAMES, 2)},
                               seek=lambda partition, offset: seeks.append((partition.partition, offset)))

    async def load_offsets():
        return {0: 42, 2: 1100}

    asyncio.run(KafkaReader(consumer, FRAMES, SeekToSaved(consumer, load_offsets)).rewind())
    assert seeks == [(2, 1100)]


def test_handed_over_partitions_reload_offsets_and_seq_counters(monkeypatch):
    calls = []

    async def flaky(pool, topic):
        calls.append(topic)
        if len(calls) == 1:
            raise OSError("database is down")
        return {0: 42}

    async def last_seqs(pool):
        return {(2, 3, AUDIO): 70000, (1, 1, AUDIO): 400, (3, 1, AUDIO): 9}

    async def conversation_state(pool):
        return [(2, 1773446400000, 1773446460000, None)]

    monkeypatch.setattr(processor, "RETRY_SECONDS", 0)
    monkeypatch.setattr(processor.store, "load_offsets", flaky)
    monkeypatch.setattr(processor.store, "load_last_seqs", last_seqs)
    monkeypatch.setattr(processor.store, "load_conversation_state", conversation_state)

    # device 2 moved here after another Processor saved more of it; device 1 never left
    unwrapper = SeqUnwrapper()
    unwrapper.last = {(2, 3, AUDIO): 69000, (1, 1, AUDIO): 500}
    tracker = ConversationTracker()
    assert asyncio.run(processor.prepare_partitions(None, unwrapper, tracker)) == {0: 42}
    assert calls == [FRAMES, FRAMES]
    assert unwrapper.last == {(2, 3, AUDIO): 70000, (1, 1, AUDIO): 500, (3, 1, AUDIO): 9}
    # device 2's conversation goes on from where the other Processor saved it
    assert tracker.open == {2: [1773446400000, 1773446460000]}


def test_batch_carries_the_conversation_state_of_the_devices_it_followed():
    tracker = ConversationTracker()
    corrupt = Frame(2, AUDIO, 7, 1, 5, 1773446400000, bytes(640), False)
    rows = processor.prepare_rows([frame(1), frame(2), corrupt], SeqUnwrapper(), tracker)
    # device 7's only frame was corrupt, so its conversation was not followed
    assert rows.tracker == [(3, 1773446400020, 1773446400040, None)]


def test_handover_waits_for_the_batch_being_saved():
    listener = SeekToSaved(None, None)
    listener.ready = True
    log = []

    async def save_batch():
        async with listener.saving:
            await asyncio.sleep(0.05)
            log.append("saved")

    async def run():
        saving = asyncio.create_task(save_batch())
        await asyncio.sleep(0)   # the save starts first
        await listener.on_partitions_revoked([TopicPartition(FRAMES, 2)])
        log.append("handed over")
        await saving

    asyncio.run(run())
    assert log == ["saved", "handed over"]
    # reads wait for the next assignment's seeks
    assert not listener.ready


def test_handover_gives_up_on_a_save_that_hangs(monkeypatch, caplog):
    monkeypatch.setattr(kafka, "HANDOVER_SECONDS", 0.05)
    listener = SeekToSaved(None, None)

    async def run():
        # Postgres is down, so the batch keeps retrying and never lets go
        await listener.saving.acquire()
        await listener.on_partitions_revoked([TopicPartition(FRAMES, 2)])

    asyncio.run(run())
    assert "kafka_handover_timeout" in caplog.text


class FramesReader:
    """
    Stands in for the Processor's KafkaReader: hands out prepared batches, notes each
    rewind, and ends the loop when it runs out.
    """

    def __init__(self, batches, log):
        self.batches = list(batches)
        self.log = log
        self.lock = asyncio.Lock()

    async def next_batch(self, max_size):
        if not self.batches:
            raise StopLoop
        return self.batches.pop(0), {2: (100, 1100)}

    def saving(self):
        return self.lock

    async def rewind(self):
        self.log.append("rewind")


def test_processor_holds_the_handover_lock_while_it_saves(monkeypatch):
    log = []
    reader = FramesReader([["frames"]], log)

    async def save_rows(pool, rows):
        log.append(f"saving, handover waits: {reader.lock.locked()}")

    monkeypatch.setattr(processor, "prepare_rows", lambda frames, unwrapper, tracker: processor.BatchRows())
    monkeypatch.setattr(processor, "save_rows", save_rows)

    with pytest.raises(StopLoop):
        asyncio.run(processor.run_processor(None, reader, None, None, None))
    assert log == ["saving, handover waits: True"]
    # let go once saved, so a handover between batches does not wait
    assert not reader.lock.locked()


def test_batch_saved_first_elsewhere_is_dropped_and_reading_goes_back(monkeypatch):
    log = []
    saves = [store.AlreadySaved("frames partition 2 already saved past offset 100"), None]

    async def save_rows(pool, rows):
        result = saves.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def publish(topic, event):
        log.append(f"publish {topic}")

    # every batch ends one conversation
    monkeypatch.setattr(processor, "prepare_rows", lambda frames, unwrapper, tracker:
                        processor.BatchRows(conversations=[(2, date(2026, 3, 14), 0, 100)]))
    monkeypatch.setattr(processor, "save_rows", save_rows)

    reader = FramesReader([["first"], ["again"]], log)
    with pytest.raises(StopLoop):
        asyncio.run(processor.run_processor(None, reader, SimpleNamespace(publish=publish), None, None))
    # the dropped batch posts nothing: the Processor that saved it posts its conversations
    assert log == ["rewind", f"publish {CONVERSATION_CLOSED}"]


def test_commit_tells_kafka_the_events_are_handled():
    commits = []

    async def commit():
        commits.append(True)

    reader = KafkaReader(SimpleNamespace(commit=commit), DAY_CLOSED)
    assert asyncio.run(reader.commit()) is None
    assert commits == [True]


def test_refused_commit_is_an_error_not_a_crash():
    async def commit():
        # what Kafka says when the partition moved to another reader meanwhile
        raise CommitFailedError("group rebalanced")

    reader = KafkaReader(SimpleNamespace(commit=commit), DAY_CLOSED)
    assert "kafka commit failed" in asyncio.run(reader.commit())

class StopLoop(Exception):
    pass


class FakeReader:
    """
    Stands in for a KafkaReader with its offsets in Kafka: hands out prepared batches,
    notes each commit in the log, and ends the loop when it runs out.
    """

    def __init__(self, batches, commit_error=None):
        self.batches = list(batches)
        self.commit_error = commit_error
        self.log = []

    async def next_batch(self, max_size):
        if not self.batches:
            raise StopLoop
        return self.batches.pop(0), {}

    async def commit(self):
        self.log.append("commit")
        return self.commit_error


def test_consumer_handles_a_batch_side_by_side_then_commits():
    reader = FakeReader([["a", "b"], ["c"]])

    async def handle(event):
        reader.log.append(f"start {event}")
        await asyncio.sleep(0)
        reader.log.append(f"end {event}")

    with pytest.raises(StopLoop):
        asyncio.run(run_consumer(reader, 2, handle))
    assert reader.log == ["start a", "start b", "end a", "end b", "commit", "start c", "end c", "commit"]


def test_refused_commit_is_logged_and_the_loop_goes_on(caplog):
    reader = FakeReader([["a"], ["b"]], commit_error="kafka commit failed: group rebalanced")
    handled = []

    async def handle(event):
        handled.append(event)

    with caplog.at_level(logging.WARNING, logger="kafka"), pytest.raises(StopLoop):
        asyncio.run(run_consumer(reader, 1, handle))
    assert handled == ["a", "b"]
    assert "kafka_commit_failed" in caplog.text


def test_failed_event_is_not_committed():
    reader = FakeReader([["a"]])

    async def handle(event):
        raise OSError("transcriber gone")

    # the module crashes, Docker restarts it, and the event is read again
    with pytest.raises(OSError):
        asyncio.run(run_consumer(reader, 1, handle))
    assert reader.log == []

### EOF
