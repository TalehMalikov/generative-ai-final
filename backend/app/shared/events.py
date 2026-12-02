# events.py
#
# The topics on the event bus and what one event of each looks like.
# Each event maps one-to-one to a protobuf message once the bus is Kafka.
##

from dataclasses import dataclass
from datetime import date

FRAMES = "frames"            # one Frame (frames.py) per event, valid or corrupt
DAY_CLOSED = "day-closed"    # a device-day went quiet, so its report can be built


@dataclass(frozen=True, slots=True)
class DayClosed:
    device_id: int
    day: date
    version: int             # the day's version when it closed; a newer one means new data came

### EOF
