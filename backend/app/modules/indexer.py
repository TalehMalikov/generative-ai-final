# indexer.py
#
# Keeps the vector store up to date: on every transcript-ready, read from Kafka,
# splits the device-day's transcripts into chunks, embeds them and saves them.
# Indexing a day again changes nothing, so a repeated event is harmless.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/diagrams/22-answer-flow.png, the top row: what the indexer does

import logging

from ..rules.chunks import latest_conversations, split_transcript
from ..shared import vectors
from ..shared.db import DB_ERRORS
from ..shared.kafka import run_consumer
from ..shared.logs import log_event

log = logging.getLogger("indexer")


async def run_indexer(pool, reader, embedder):
    """
    Main loop: first indexes any day transcribed before the indexer ran, then one
    transcript-ready event at a time. A failure is only logged: the next event for that
    day, or the next start, indexes it again.

    :param pool: Connection pool
    :param reader: KafkaReader on the transcript-ready topic
    :param embedder: Embedder
    :return: None, runs until stopped
    """
    # catch up on days transcribed while the indexer was not running
    try:
        days = await vectors.find_unindexed_days(pool)
    except DB_ERRORS as e:
        log_event(log, "backfill_error", logging.WARNING, error=str(e))
        days = []
    for row in days:
        await index_day(pool, embedder, row["device_id"], row["day"])

    # then follow new transcripts
    await run_consumer(reader, 1, lambda event: index_day(pool, embedder, event.device_id, event.day))


async def index_day(pool, embedder, device_id, day):
    """
    Helper method for indexing one device-day, logging any failure.

    :param day: The day, a date
    :return: None
    """
    error, added = await build_and_save_chunks(pool, embedder, device_id, day)
    if error:
        log_event(log, "index_error", logging.WARNING, device_id=device_id, date=str(day), error=error)
    elif added:
        log_event(log, "day_indexed", device_id=device_id, date=str(day), chunks=added)


async def build_and_save_chunks(pool, embedder, device_id, day):
    """
    Helper method for adding the chunks a device-day is missing.

    :return: Either error message in case of failure or the number of chunks added in case of success.
    """
    # read the day's transcripts and what is already indexed
    try:
        current = latest_conversations([dict(r) for r in await vectors.load_transcribed(pool, device_id, day)])
        indexed = await vectors.load_indexed(pool, device_id, day)
    except DB_ERRORS as e:
        return f"database error: {e}", 0

    # split the new ones
    pieces = [(start, end, n, body)
              for (start, end), transcript in sorted(current.items()) if (start, end) not in indexed
              for n, body in enumerate(split_transcript(transcript))]
    stale = indexed - current.keys()
    if not pieces and not stale:
        return None, 0

    # embed them
    error, vecs = await embedder.embed_chunks([body for *_, body in pieces]) if pieces else (None, [])
    if error:
        return error, 0

    # save them, dropping the chunks of conversations that were replaced
    try:
        await vectors.replace_chunks(pool, device_id, day, set(current),
                                     [(*piece, vec) for piece, vec in zip(pieces, vecs)])
    except DB_ERRORS as e:
        return f"database error: {e}", 0
    return None, len(pieces)

### EOF
