# scheduler.py
#
# The reconciliation job: a safety net that runs at startup and then every
# interval. It posts day-closed again for any closed day still without a report,
# and conversation-closed again for any transcription job still waiting, in case
# their events were lost in a crash or the work failed. It also hands back jobs
# whose worker stopped renewing its claim, and posts them again.
##

import asyncio
import logging

from ..shared import store
from ..shared.db import DB_ERRORS
from ..shared.events import CONVERSATION_CLOSED, DAY_CLOSED, ConversationClosed, DayClosed
from ..shared.logs import log_event

STUCK_AFTER_SECONDS = 30   # far longer than building a report or starting a job takes
MAX_PER_RUN = 50           # spread a big recovery over several runs

log = logging.getLogger("scheduler")


async def run_scheduler(pool, bus, interval_seconds):
    """
    Main loop: finds stuck days and jobs and posts their events again. Posting twice is
    harmless: Summary checks the day's status and version, and a job is claimed by one worker at a time.

    :param pool: Connection pool
    :param bus: KafkaPublisher
    :param interval_seconds: Time between runs
    :return: None, runs until stopped
    """
    while True:
        try:
            days = await store.find_stuck_days(pool, STUCK_AFTER_SECONDS, MAX_PER_RUN)
            jobs = await store.find_stuck_conversations(pool, STUCK_AFTER_SECONDS, MAX_PER_RUN)
            # handed back with a fresh updated_at, so they are not in jobs too
            released = await store.release_abandoned_conversations(pool, store.CLAIM_LEASE_SECONDS, MAX_PER_RUN)
        except DB_ERRORS as e:
            log_event(log, "scheduler_error", logging.WARNING, error=str(e))
            days, jobs, released = [], [], []

        for day in days:
            log_event(log, "day_reposted", device_id=day["device_id"], date=day["day"], version=day["version"])
            await bus.publish(DAY_CLOSED, DayClosed(day["device_id"], day["day"], day["version"]))
        for job in jobs:
            log_event(log, "job_reposted", device_id=job["device_id"], date=job["day"], start_ms=job["start_ms"])
            await bus.publish(CONVERSATION_CLOSED, ConversationClosed(*job))
        for job in released:
            log_event(log, "job_released", device_id=job["device_id"], date=job["day"], start_ms=job["start_ms"])
            await bus.publish(CONVERSATION_CLOSED, ConversationClosed(*job))
        await asyncio.sleep(interval_seconds)

### EOF
