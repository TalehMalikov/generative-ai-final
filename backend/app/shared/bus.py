# bus.py
#
# The in-memory event bus: modules publish events to a topic, and every module
# that subscribed to it gets them. Each subscriber has its own size-limited queue,
# so a slow module makes publishers wait instead of filling memory.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] asyncio Queue: https://docs.python.org/3/library/asyncio-queue.html

import asyncio
from collections import defaultdict

QUEUE_SIZE = 3000  # about 2 MB of audio frames: room for bursts, well under what a phone resends


class EventBus:

    def __init__(self):
        self.queues = defaultdict(list)

    def subscribe(self, topic):
        """
        Helper method for subscribing to a topic. Subscribe before anything publishes to it.

        :param topic: Topic name, e.g. events.FRAMES
        :return: The queue this subscriber reads its events from
        """
        # [0]
        queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.queues[topic].append(queue)
        return queue

    async def publish(self, topic, event):
        """
        Helper method for publishing one event to every subscriber of a topic.
        Waits while a subscriber's queue is full: that is the backpressure.

        :param topic: Topic name
        :param event: The event
        :return: None
        """
        for queue in self.queues[topic]:
            await queue.put(event)


async def next_batch(queue, max_size):
    """
    Helper method for taking a batch: waits for one event, then takes whatever else is
    already waiting, up to max_size. Busy times give big batches, quiet times small ones.

    :param queue: A subscriber's queue
    :param max_size: Largest batch
    :return: List of events
    """
    batch = [await queue.get()]
    while len(batch) < max_size and not queue.empty():
        batch.append(queue.get_nowait())
    return batch

### EOF
