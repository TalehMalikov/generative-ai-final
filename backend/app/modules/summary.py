# summary.py
#
# Reads day-closed events and builds that device-day's report from its saved frames.
# The report is kept only if the day's version did not change, so a report built
# while new frames were arriving is never served.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, Summary JSON and Counting rules

import json
import logging

from ..rules.report import build_report
from ..shared import store
from ..shared.db import DB_ERRORS
from ..shared.logs import log_event

log = logging.getLogger("summary")


async def run_summary(pool, queue):
    """
    Main loop: builds a report for every day-closed event.
    A failure is only logged: the Scheduler posts day-closed again later.

    :param pool: Connection pool
    :param queue: This module's queue on the day-closed topic
    :return: None, runs until stopped
    """
    while True:
        event = await queue.get()
        error = await build_and_save_report(pool, event)
        if error:
            log_event(log, "report_error", logging.WARNING, device_id=event.device_id, date=event.day,
                      error=error)


async def build_and_save_report(pool, event):
    """
    Helper method for building and saving one device-day's report.
    The day is locked meanwhile, so no new frames can change it halfway.

    :param pool: Connection pool
    :param event: DayClosed
    :return: Either error message in case of failure or None in case of success.
    """
    try:
        async with pool.acquire() as conn, conn.transaction():
            day = await store.lock_day(conn, event.device_id, event.day)
            # new frames since this event: the day reopened and a newer day-closed will come
            if day is None or day["status"] != "CLOSED" or day["version"] != event.version:
                log_event(log, "report_skipped", device_id=event.device_id, date=event.day,
                          version=event.version)
                return None

            # [0]
            audio, sensors = await store.load_day_frames(conn, event.device_id, event.day)
            report = build_report(event.device_id, event.day.isoformat(), audio, sensors,
                                  day["duplicates"], day["corrupt"])
            await store.save_report(conn, event.device_id, event.day, day["version"], json.dumps(report))

        log_event(log, "report_saved", device_id=event.device_id, date=event.day, version=day["version"],
                  conversations=len(report["conversations"]), gaps=len(report["link"]["gaps"]))
        return None
    except DB_ERRORS as e:
        return f"report error: {e}"

### EOF
