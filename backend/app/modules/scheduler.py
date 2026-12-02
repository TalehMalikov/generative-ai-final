# scheduler.py
#
# The reconciliation job: a safety net that runs at startup and then every
# interval, and posts day-closed again for any closed day still without a report
# (its event was lost in a crash, or building the report failed).
##

import asyncio
import logging

from ..shared import store
from ..shared.db import DB_ERRORS
from ..shared.events import DAY_CLOSED, DayClosed
from ..shared.logs import log_event

STUCK_AFTER_SECONDS = 30   # far longer than building a report takes
MAX_PER_RUN = 50           # spread a big recovery over several runs

log = logging.getLogger("scheduler")


async def run_scheduler(pool, bus, interval_seconds):
    """
    Main loop: finds stuck days and posts day-closed for each. Posting twice is harmless:
    Summary checks the day's version and status before building anything.

    :param pool: Connection pool
    :param bus: EventBus
    :param interval_seconds: Time between runs
    :return: None, runs until stopped
    """
    while True:
        try:
            stuck = await store.find_stuck_days(pool, STUCK_AFTER_SECONDS, MAX_PER_RUN)
        except DB_ERRORS as e:
            log_event(log, "scheduler_error", logging.WARNING, error=str(e))
            stuck = []

        for day in stuck:
            log_event(log, "day_reposted", device_id=day["device_id"], date=day["day"], version=day["version"])
            await bus.publish(DAY_CLOSED, DayClosed(day["device_id"], day["day"], day["version"]))
        await asyncio.sleep(interval_seconds)

### EOF
