# kafka.py
#
# The Kafka side of the event bus. KafkaPublisher has the same publish(topic, event)
# as EventBus, so a module posts to either one the same way. Events go out as
# protobuf (codec.py), keyed by device, so one device's events stay in order.
# KafkaReader reads them back in batches, like bus.next_batch.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] aiokafka producer: https://aiokafka.readthedocs.io/en/stable/producer.html
# [1] Kafka producer settings (acks, enable.idempotence, batch.size, linger.ms):
#     https://kafka.apache.org/documentation/#producerconfigs
# [2] aiokafka consumer, getmany and manual commits:
#     https://aiokafka.readthedocs.io/en/stable/consumer.html

import itertools
import logging

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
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

log = logging.getLogger("kafka")


class KafkaPublisher:

    def __init__(self, producer):
        self.producer = producer

    async def publish(self, topic, event):
        """
        Helper method for sending one event to a Kafka topic.
        Waits while the producer's buffer is full: that is the backpressure, as with EventBus.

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

    def __init__(self, consumer, topic):
        self.consumer = consumer
        self.topic = topic

    async def next_batch(self, max_size):
        """
        Helper method for taking a batch, like bus.next_batch: waits for at least one event,
        then takes whatever else has already arrived, up to max_size.
        A message that cannot be decoded is logged and skipped, so it cannot block the topic.

        :param max_size: Largest batch
        :return: List of events, and dict of partition to the next offset to read after them
        """
        batch, offsets = [], {}
        while not batch:
            # [2] records grouped by partition, each partition's in order
            records = await self.consumer.getmany(timeout_ms=POLL_MS, max_records=max_size)
            for record in itertools.chain.from_iterable(records.values()):
                # skipped messages move the offset too, so they are not read again
                offsets[record.partition] = record.offset + 1
                error, event = decode(self.topic, record.value)
                if error:
                    log_event(log, "kafka_bad_message", logging.ERROR, error=error,
                              partition=record.partition, offset=record.offset)
                    continue
                batch.append(event)
        return batch, offsets

    async def stop(self):
        """
        Helper method for leaving the consumer group and disconnecting.

        :return: None
        """
        await self.consumer.stop()


async def start_reader(url, topic, group):
    """
    Helper method for connecting a consumer to one Kafka topic.

    :param url: Kafka address, e.g. kafka:9092
    :param topic: Topic to read, e.g. events.FRAMES
    :param group: Consumer group: readers in one group share the topic's partitions
    :return: Either error message in case of failure or the KafkaReader in case of success.
    """
    # [2] no auto commit: we commit only once the events are saved;
    # earliest: a new group starts from the oldest event, not only from new ones
    consumer = AIOKafkaConsumer(topic, bootstrap_servers=url, group_id=group,
                                enable_auto_commit=False, auto_offset_reset="earliest")
    try:
        await consumer.start()
        return None, KafkaReader(consumer, topic)
    except KafkaError as e:
        await consumer.stop()
        return f"cannot connect to kafka at {url}: {e}", None


def log_failed_delivery(delivery):
    """
    Helper method for logging an event Kafka did not store, even after the producer's retries.

    :param delivery: The future that send() returned
    :return: None
    """
    if not delivery.cancelled() and delivery.exception():
        log_event(log, "kafka_delivery_failed", logging.ERROR, error=repr(delivery.exception()))

### EOF
