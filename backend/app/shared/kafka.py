# kafka.py
#
# The Kafka side of the event bus. KafkaPublisher has the same publish(topic, event)
# as EventBus, so a module posts to either one the same way. Events go out as
# protobuf (codec.py), keyed by device, so one device's events stay in order.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] aiokafka producer: https://aiokafka.readthedocs.io/en/stable/producer.html
# [1] Kafka producer settings (acks, enable.idempotence, batch.size, linger.ms):
#     https://kafka.apache.org/documentation/#producerconfigs

import logging

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError

from .codec import encode, key_of
from .logs import log_event

KAFKA_ERRORS = (KafkaError,)

# an audio frame is about 660 bytes on the wire, so the 16 KB default holds only 24
MAX_BATCH_BYTES = 256 * 1024
# wait up to 5 ms to fill a batch: fewer, bigger requests to the broker
LINGER_MS = 5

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


def log_failed_delivery(delivery):
    """
    Helper method for logging an event Kafka did not store, even after the producer's retries.

    :param delivery: The future that send() returned
    :return: None
    """
    if not delivery.cancelled() and delivery.exception():
        log_event(log, "kafka_delivery_failed", logging.ERROR, error=repr(delivery.exception()))

### EOF
