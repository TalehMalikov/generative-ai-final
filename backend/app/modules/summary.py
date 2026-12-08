# summary.py
#
# Builds a device-day's report once the day is closed and every conversation has
# its transcript. Runs on day-closed and on every transcript-ready, read from Kafka. The day is
# locked while its report is built, and the API serves a report only if it was
# built from the day's current version.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, Summary JSON and Counting rules
# [1] docs/challenge/TOOLS.md, the validator scores the first 200 it gets

import json
import logging

from ..rules.conversations import conversation_spans, match_spans
from ..rules.report import build_report
from ..shared import store
from ..shared.db import DB_ERRORS
from ..shared.events import CONVERSATION_CLOSED, ConversationClosed
from ..shared.kafka import run_consumer
from ..shared.logs import log_event

log = logging.getLogger("summary")


async def run_on_day_closed(pool, reader, bus, wait_seconds):
    """
    Main loop: tries to build a report for every day-closed event, one at a time.
    A failure is only logged: the Scheduler posts day-closed again later.

    :param pool: Connection pool
    :param reader: KafkaReader on the day-closed topic
    :param bus: KafkaPublisher, for conversation-closed
    :param wait_seconds: How long after closing to wait for transcripts
    :return: None, runs until stopped
    """
    await run_consumer(reader, 1, lambda event: try_report(
        pool, bus, event.device_id, event.day, event.version, wait_seconds))


async def run_on_transcript_ready(pool, reader, bus, wait_seconds):
    """
    Main loop: tries again for a closed day each time one of its transcripts is saved.

    :param pool: Connection pool
    :param reader: KafkaReader on the transcript-ready topic
    :param bus: KafkaPublisher, for conversation-closed
    :param wait_seconds: How long after closing to wait for transcripts
    :return: None, runs until stopped
    """
    await run_consumer(reader, 1, lambda event: try_report(
        pool, bus, event.device_id, event.day, None, wait_seconds))


async def try_report(pool, bus, device_id, day, version, wait_seconds):
    """
    Helper method for building a report, logging any failure.

    :param version: The version from day-closed, or None to use the day's current one
    :return: None
    """
    error, new_jobs = await build_and_save_report(pool, device_id, day, version, wait_seconds)
    if error:
        log_event(log, "report_error", logging.WARNING, device_id=device_id, date=day, error=error)
    # jobs are posted only after they are saved
    for start_ms, end_ms in new_jobs:
        await bus.publish(CONVERSATION_CLOSED, ConversationClosed(device_id, day, start_ms, end_ms))


async def build_and_save_report(pool, device_id, day, version, wait_seconds):
    """
    Helper method for building and saving one device-day's report, once it is complete.
    The day is locked meanwhile, so no new frames can change it halfway. Conversations are
    taken from all the day's frames; any without a transcription job get one now.

    :param pool: Connection pool
    :param device_id: Device ID
    :param day: Date
    :param version: The version from day-closed, or None to use the day's current one
    :param wait_seconds: After this long, the report is saved with whatever transcripts exist
    :return: Either error message in case of failure or None, and the new jobs to post
    """
    try:
        async with pool.acquire() as conn, conn.transaction():
            state = await store.lock_day(conn, device_id, day, wait_seconds)
            # not closed, or new frames since this event: a newer day-closed will come
            if state is None or state["status"] != "CLOSED" or version not in (None, state["version"]):
                return None, []

            audio, sensors = await store.load_day_frames(conn, device_id, day)
            jobs = await store.load_conversations(conn, device_id, day)
            transcripts, missing, waiting = match_spans(conversation_spans(r.timestamp_ms for r in audio), jobs)
            await store.add_conversations(conn, [(device_id, day, start, end) for start, end in missing])

            # [1] the first 200 is scored, so wait for every transcript (but not forever)
            if (missing or waiting) and not state["waited_enough"]:
                log_event(log, "report_waiting", device_id=device_id, date=day,
                          transcripts_missing=len(missing) + waiting)
                return None, missing

            # [0]
            report = build_report(device_id, day.isoformat(), audio, sensors,
                                  state["duplicates"], state["corrupt"], transcripts)
            await store.save_report(conn, device_id, day, state["version"], json.dumps(report))

        log_event(log, "report_saved", device_id=device_id, date=day, version=state["version"],
                  conversations=len(report["conversations"]), gaps=len(report["link"]["gaps"]),
                  transcripts=sum(c["transcript"] is not None for c in report["conversations"]))
        return None, missing
    except DB_ERRORS as e:
        return f"report error: {e}", []

### EOF
