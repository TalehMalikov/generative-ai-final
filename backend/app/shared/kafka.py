# kafka.py
#
# Kafka is the event bus. KafkaPublisher posts events with publish(topic, event).
# Events go out as protobuf (codec.py), keyed by device, so one device's events stay
# in order. KafkaReader reads them back in batches, keeping its offsets in Postgres
# (saved with the work) or in Kafka (committed after the work, see run_consumer).
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] aiokafka producer: https://aiokafka.readthedocs.io/en/stable/producer.html
# [1] Kafka producer settings (acks, enable.idempotence, batch.size, linger.ms):
#     https://kafka.apache.org/documentation/#producerconfigs
# [2] aiokafka consumer, getmany and manual commits:
#     https://aiokafka.readthedocs.io/en/stable/consumer.html
# [3] aiokafka consumer, section "Local state and storing offsets outside of Kafka"
#     (rebalance listener + seek): https://aiokafka.readthedocs.io/en/stable/consumer.html
# [4] aiokafka API, AIOKafkaConsumer (rebalance_timeout_ms) and ConsumerRebalanceListener:
#     https://aiokafka.readthedocs.io/en/stable/api.html
# [5] aiokafka 0.15 source, GroupCoordinator._on_join_complete: fetching resumes
#     (assign_from_subscribed) before on_partitions_assigned is awaited:
#     https://github.com/aio-libs/aiokafka/blob/master/aiokafka/consumer/group_coordinator.py

import asyncio
import itertools
import logging

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, ConsumerRebalanceListener
from aiokafka.errors import KafkaError

from .codec import decode, encode, key_of
from .logs import log_event

KAFKA_ERRORS = (KafkaError,)

# an audio frame is about 660 bytes on the wire, so the 16 KB default holds only 24
MAX_BATCH_BYTES = 256 * 1024
# wait up to 5 ms to fill a batch: fewer, bigger requests to the broker
LINGER_MS = 5
# how long one read waits for events before asking again
POLL_MS = 1000
# how long a handover waits for the batch being saved: well under the 10 s Kafka gives
# a reader to rejoin once a handover starts ([4] rebalance_timeout_ms = session_timeout_ms)
HANDOVER_SECONDS = 5

log = logging.getLogger("kafka")


class KafkaPublisher:

    def __init__(self, producer):
        self.producer = producer

    async def publish(self, topic, event):
        """
        Helper method for sending one event to a Kafka topic.
        Waits while the producer's buffer is full: that is the backpressure.

        :param topic: Topic name, e.g. events.FRAMES
        :param event: The event
        :return: None. Raises one of KAFKA_ERRORS if Kafka cannot take the event in time.
        """
        # [0] send() returns once the event is in a batch; the broker confirms it later
        delivery = await self.producer.send(topic, encode(event), key=key_of(event))
        delivery.add_done_callback(log_failed_delivery)

    async def stop(self):
        """
        Helper method for sending whatever is still in a batch, then disconnecting.

        :return: None
        """
        await self.producer.stop()


async def start_publisher(url):
    """
    Helper method for connecting a producer to Kafka.

    :param url: Kafka address, e.g. kafka:9092
    :return: Either error message in case of failure or the KafkaPublisher in case of success.
    """
    # [1] acks=all: the broker confirms only once the event is stored;
    # idempotence: a send the producer retries is never stored twice
    producer = AIOKafkaProducer(bootstrap_servers=url, acks="all", enable_idempotence=True,
                                max_batch_size=MAX_BATCH_BYTES, linger_ms=LINGER_MS)
    try:
        await producer.start()
        return None, KafkaPublisher(producer)
    except KafkaError as e:
        await producer.stop()
        return f"cannot connect to kafka at {url}: {e}", None


class KafkaReader:

    def __init__(self, consumer, topic, listener=None):
        self.consumer = consumer
        self.topic = topic
        self.listener = listener   # SeekToSaved when the offsets live in Postgres

    async def next_batch(self, max_size):
        """
        Helper method for taking a batch: waits for at least one event,
        then takes whatever else has already arrived, up to max_size.
        A message that cannot be decoded is logged and skipped, so it cannot block the topic.
        Whatever arrives before a handover's seek to the saved offsets is dropped and read
        again from them.

        :param max_size: Largest batch
        :return: List of events, and dict of partition to (its first offset in the batch,
                 the next offset to read after the batch)
        """
        batch, offsets = [], {}
        while not batch:
            # [2] records grouped by partition, each partition's in order
            records = await self.consumer.getmany(timeout_ms=POLL_MS, max_records=max_size)
            if self.listener and not self.listener.ready:
                # [5] fetched before the seek, so from the oldest event: the seek moves the
                # reader to the saved offsets, and reading goes on from there
                drop_early_read(records)
                offsets = {}
                continue
            for record in itertools.chain.from_iterable(records.values()):
                # skipped messages move the offset too, so they are not read again
                first = offsets.get(record.partition, (record.offset,))[0]
                offsets[record.partition] = (first, record.offset + 1)
                error, event = decode(self.topic, record.value)
                if error:
                    log_event(log, "kafka_bad_message", logging.ERROR, error=error,
                              partition=record.partition, offset=record.offset)
                    continue
                batch.append(event)
        return batch, offsets

    def saving(self):
        """
        Helper method for marking a batch as being saved: hold it (async with) while the
        batch is saved, so a handover of its partitions waits for the save to finish.

        :return: The lock of SeekToSaved
        """
        return self.listener.saving

    async def rewind(self):
        """
        Helper method for going back to the offsets saved in Postgres, e.g. after a batch
        turned out to be saved already by another reader during a handover.

        :return: None
        """
        await self.listener.on_partitions_assigned(self.consumer.assignment())

    async def commit(self):
        """
        Helper method for telling Kafka that every event handed out so far is handled.
        Only for readers whose work is safe to repeat, since their offsets live in Kafka,
        not in Postgres. If a partition moved to another reader in the meantime, the
        commit fails and the new owner handles those events again.

        :return: Either error message in case of failure or None in case of success.
        """
        try:
            # [2] commits the position after the last batch handed out
            await self.consumer.commit()
            return None
        except KafkaError as e:
            return f"kafka commit failed: {e!r}"

    async def stop(self):
        """
        Helper method for leaving the consumer group and disconnecting.

        :return: None
        """
        await self.consumer.stop()


class SeekToSaved(ConsumerRebalanceListener):
    """
    Whenever Kafka gives the reader partitions, moves it to the offsets saved in Postgres,
    so it goes on right after the last saved batch. A partition with nothing saved yet
    starts from its oldest event. Whenever Kafka takes partitions away, first waits for
    the batch being saved, so the next owner reads on from after it.
    """

    def __init__(self, consumer, load_offsets):
        self.consumer = consumer
        self.load_offsets = load_offsets
        self.saving = asyncio.Lock()   # held while a batch is saved
        self.ready = False             # False from a handover until every partition is at its saved offset

    async def on_partitions_assigned(self, assigned):
        """
        Helper method for seeking every assigned partition to its saved offset.
        aiokafka starts fetching before this finishes, so until it does, the reader
        drops what it reads (see next_batch).

        :param assigned: TopicPartitions now read by this reader
        :return: None
        """
        offsets = await self.load_offsets()
        for partition in assigned:
            # [3] nothing saved yet: from offset 0, or the oldest event Kafka still keeps
            # (auto_offset_reset). Every partition is moved, since early reads are dropped
            self.consumer.seek(partition, offsets.get(partition.partition, 0))
        # the seeks above dropped every early read, so what comes next is from the saved offsets
        self.ready = True
        log_event(log, "kafka_partitions_assigned", partitions=sorted(p.partition for p in assigned),
                  saved_offsets=offsets)

    async def on_partitions_revoked(self, revoked):
        """
        Helper method for a clean handover: waits until the batch being saved is saved, so
        the next owner loads offsets after it and throws nothing away. Gives up after
        HANDOVER_SECONDS (e.g. Postgres is down and the save keeps retrying), because Kafka
        drops a reader that takes too long to rejoin. The offset fence still refuses a
        batch saved twice.

        :param revoked: TopicPartitions taken from this reader
        :return: None
        """
        partitions = sorted(p.partition for p in revoked)
        # whatever is read from here on waits for the next assignment's seeks
        self.ready = False
        try:
            # [4] Kafka hands these partitions to another reader only after this returns
            await asyncio.wait_for(self.saving.acquire(), HANDOVER_SECONDS)
        except TimeoutError:
            log_event(log, "kafka_handover_timeout", logging.WARNING, partitions=partitions,
                      waited_seconds=HANDOVER_SECONDS)
            return
        self.saving.release()
        log_event(log, "kafka_partitions_revoked", partitions=partitions)


async def start_reader(url, topic, group, load_offsets=None):
    """
    Helper method for connecting a consumer to one Kafka topic. Its offsets live either
    in Postgres (load_offsets given, saved with the work) or in Kafka (commit() after the work).

    :param url: Kafka address, e.g. kafka:9092
    :param topic: Topic to read, e.g. events.FRAMES
    :param group: Consumer group: readers in one group share the topic's partitions
    :param load_offsets: Async function returning the offsets saved in Postgres, dict of
                         partition to next offset; None to keep the offsets in Kafka
    :return: Either error message in case of failure or the KafkaReader in case of success.
    """
    # [2] no auto commit: an offset is saved only once its event is handled;
    # earliest: a partition with nothing saved starts from its oldest event
    consumer = AIOKafkaConsumer(bootstrap_servers=url, group_id=group,
                                enable_auto_commit=False, auto_offset_reset="earliest")
    # [3] offsets in Postgres: on every assignment, go on from them
    listener = SeekToSaved(consumer, load_offsets) if load_offsets else None
    consumer.subscribe([topic], listener=listener)
    try:
        await consumer.start()
        return None, KafkaReader(consumer, topic, listener)
    except KafkaError as e:
        await consumer.stop()
        return f"cannot connect to kafka at {url}: {e}", None


async def run_consumer(reader, batch_size, handle):
    """
    Main loop for a reader whose work is safe to repeat: takes up to batch_size events,
    handles them side by side, then commits. A crash repeats at most the unfinished batch.

    :param reader: KafkaReader with its offsets in Kafka
    :param batch_size: How many events are handled at the same time
    :param handle: Async function taking one event
    :return: None, runs until stopped
    """
    while True:
        events, _ = await reader.next_batch(batch_size)
        await asyncio.gather(*(handle(event) for event in events))
        error = await reader.commit()
        if error:
            # the partition moved to another reader, which will handle these events again
            log_event(log, "kafka_commit_failed", logging.WARNING, error=error)


def drop_early_read(records):
    """
    Helper method for logging a read that came before a handover's seek to the saved offsets.

    :param records: What getmany returned: dict of partition to its records
    :return: None
    """
    dropped = list(itertools.chain.from_iterable(records.values()))
    if dropped:
        log_event(log, "kafka_early_read_dropped", records=len(dropped),
                  partitions=sorted({record.partition for record in dropped}))


def log_failed_delivery(delivery):
    """
    Helper method for logging an event Kafka did not store, even after the producer's retries.

    :param delivery: The future that send() returned
    :return: None
    """
    if not delivery.cancelled() and delivery.exception():
        log_event(log, "kafka_delivery_failed", logging.ERROR, error=repr(delivery.exception()))

### EOF
