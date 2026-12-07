# test_kafka.py
#
# Tests for the Kafka publisher with a fake producer, so no broker is needed:
# events go out as protobuf keyed by device, and a lost event is logged.
# Run using: python -m pytest  (from backend/)
##

import asyncio
import logging
from datetime import date

from app.shared.codec import decode
from app.shared.events import DAY_CLOSED, DayClosed
from app.shared.kafka import KafkaPublisher, log_failed_delivery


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

### EOF
