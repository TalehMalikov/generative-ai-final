# __main__.py
#
# Starts one service of the backend, named by the first argument, e.g.
# python -m app processor. Each service runs in its own container (compose.yaml)
# and talks to the others only through Kafka and Postgres.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Uvicorn settings: https://www.uvicorn.org/settings/
# [1] asyncio tasks: https://docs.python.org/3/library/asyncio-task.html#creating-tasks
# [2] asyncio signal handlers: https://docs.python.org/3/library/asyncio-eventloop.html#unix-signals

import asyncio
import functools
import logging
import signal
import sys

import uvicorn

from .modules import api, ingest, processor, scheduler, summary, transcription
from .rules.conversations import ConversationTracker
from .rules.repair import SeqUnwrapper
from .shared import db, store, vectors
from .shared.config import load_config
from .shared.events import CONVERSATION_CLOSED, DAY_CLOSED, FRAMES, TRANSCRIPT_READY
from .shared.kafka import start_publisher, start_reader
from .shared.logs import log_event, setup_logging

log = logging.getLogger("main")


async def migrate(pool):
    """
    Helper method for creating the tables (if new). Runs once, before the other services start.

    :param pool: Connection pool
    :return: Either error message in case of failure or None in case of success.
    """
    try:
        await store.create_schema(pool)
        await vectors.create_schema(pool)
        return None
    except db.DB_ERRORS as e:
        return f"database setup error: {e}"


async def start_ingest(cfg, pool, kafka):
    """
    Helper method for opening the ingest port for phones.

    :return: Either error message in case of failure or (main loops, Kafka readers) in case of success.
    """
    error, server = await ingest.start_ingest_server(cfg.ingest_port, kafka)
    if error:
        return error, None
    return None, ([("ingest", server.serve_forever())], [])


async def start_processor(cfg, pool, kafka):
    """
    Helper method for reading frames from the saved offsets. Several Processors can run:
    each time Kafka hands one partitions, it reloads the offsets, seq counters and
    conversation state from Postgres.

    :return: Either error message in case of failure or (main loops, Kafka readers) in case of success.
    """
    unwrapper, tracker = SeqUnwrapper(), ConversationTracker()
    error, reader = await start_reader(cfg.kafka_url, FRAMES, "processor",
                                       functools.partial(processor.prepare_partitions, pool, unwrapper, tracker))
    if error:
        return error, None
    return None, ([("processor", processor.run_processor(pool, reader, kafka, unwrapper, tracker)),
                   ("day_timer", processor.run_day_timer(pool, kafka, cfg.quiet_seconds))], [reader])


async def start_transcription(cfg, pool, kafka):
    """
    Helper method for reading conversation-closed. Several can run: each job is claimed by
    one worker at a time, and the Scheduler hands back jobs whose worker stopped renewing its claim.

    :return: Either error message in case of failure or (main loops, Kafka readers) in case of success.
    """
    error, reader = await start_reader(cfg.kafka_url, CONVERSATION_CLOSED, "transcription")
    if error:
        return error, None
    return None, ([("transcription", transcription.run_transcription(pool, reader, kafka, cfg.transcriber_url))],
                  [reader])


async def start_summary(cfg, pool, kafka):
    """
    Helper method for reading day-closed and transcript-ready, each in its own consumer group.

    :return: Either error message in case of failure or (main loops, Kafka readers) in case of success.
    """
    error, days = await start_reader(cfg.kafka_url, DAY_CLOSED, "summary-days")
    if error:
        return error, None
    error, transcripts = await start_reader(cfg.kafka_url, TRANSCRIPT_READY, "summary-transcripts")
    if error:
        return error, None
    wait = cfg.transcript_wait_seconds
    return None, ([("summary_days", summary.run_on_day_closed(pool, days, kafka, wait)),
                   ("summary_transcripts", summary.run_on_transcript_ready(pool, transcripts, kafka, wait))],
                  [days, transcripts])


async def start_scheduler(cfg, pool, kafka):
    """
    Helper method for the reconciliation job, which only posts.

    :return: Either error message in case of failure or (main loops, Kafka readers) in case of success.
    """
    return None, ([("scheduler", scheduler.run_scheduler(pool, kafka, cfg.scheduler_interval_seconds))], [])


async def start_indexer(cfg, pool, kafka):
    """
    Helper method for loading the embedding model and reading transcript-ready in its own consumer group.

    :return: Either error message in case of failure or (main loops, Kafka readers) in case of success.
    """
    # imported here: only the AI image has the packages it needs
    from .modules import indexer
    from .shared.embeddings import load_embedder
    error, embedder = load_embedder()
    if error:
        return error, None
    error, reader = await start_reader(cfg.kafka_url, TRANSCRIPT_READY, "indexer")
    if error:
        return error, None
    return None, ([("indexer", indexer.run_indexer(pool, reader, embedder))], [reader])


# the services that talk through Kafka, and how each one starts
KAFKA_SERVICES = {"ingest": start_ingest, "processor": start_processor, "transcription": start_transcription,
                  "summary": start_summary, "scheduler": start_scheduler, "indexer": start_indexer}
SERVICES = ("migrate", "api", "assistant", *KAFKA_SERVICES)


async def run_until_stopped(coros):
    """
    Helper method for running a service's main loops until Docker stops the container
    (SIGTERM) or one of them fails. A main loop never ends on its own, so one that ends has failed.

    :param coros: List of (name, coroutine)
    :return: List of the names of the loops that failed
    """
    # [1] keep a reference to each task, or it may be garbage-collected while running
    tasks = [asyncio.create_task(coro, name=name) for name, coro in coros]
    stopping = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        # [2]
        asyncio.get_running_loop().add_signal_handler(sig, stopping.set)
    stop_wait = asyncio.create_task(stopping.wait())
    done, _ = await asyncio.wait([*tasks, stop_wait], return_when=asyncio.FIRST_COMPLETED)

    failed = [task.get_name() for task in tasks if task in done]
    for task in tasks:
        if task in done:
            log_event(log, "module_failed", logging.ERROR, module=task.get_name(), error=repr(task.exception()))
    # stop the others; a batch cut off mid-save is rolled back, frames and offsets together
    for task in [*tasks, stop_wait]:
        task.cancel()
    await asyncio.gather(*tasks, stop_wait, return_exceptions=True)
    return failed


def stop(message):
    """
    Helper method for stopping the service after a fatal error.
    Docker then restarts it (restart: on-failure).

    :param message: What went wrong
    :return: None, the process exits
    """
    log_event(log, "service_stopped", logging.ERROR, error=message)
    sys.exit(1)


async def main():
    """
    Main entry point: starts the named service, then runs until stopped.
    """
    # get configuration (log at INFO until the configured level is known)
    setup_logging("INFO")
    name = sys.argv[1] if len(sys.argv) > 1 else None
    if name not in SERVICES:
        stop(f"name a service: python -m app {'|'.join(SERVICES)}")
    error, cfg = load_config()
    if error:
        stop(error)
    setup_logging(cfg.log_level)

    # every service but Ingest uses the database
    pool = None
    if name != "ingest":
        error, pool = await db.connect_to_db(cfg.database_url)
        if error:
            stop(error)

    # migrate: create the tables, then exit
    if name == "migrate":
        error = await migrate(pool)
        if error:
            stop(error)
        log_event(log, "schema_ready")
        await pool.close()
        return

    # api: plain HTTP, the gateway ends TLS in front of it; uvicorn stops itself on SIGTERM
    if name == "api":
        api.app.state.pool = pool
        log_event(log, "api_starting", port=cfg.api_port)
        # [0]
        await uvicorn.Server(uvicorn.Config(api.app, host="0.0.0.0", port=cfg.api_port,
                                            log_config=None, access_log=False)).serve()
        await pool.close()
        return

    # assistant: plain HTTP for the UI; imported here, only the AI image has its packages
    if name == "assistant":
        from .modules import assistant
        from .shared.embeddings import load_embedder
        error, assistant.app.state.embedder = load_embedder()
        if error:
            stop(error)
        assistant.app.state.pool = pool
        log_event(log, "assistant_starting", port=cfg.assistant_port)
        await uvicorn.Server(uvicorn.Config(assistant.app, host="0.0.0.0", port=cfg.assistant_port,
                                            log_config=None, access_log=False)).serve()
        await pool.close()
        return

    # the others: connect to Kafka, start the main loops, run until stopped
    error, kafka = await start_publisher(cfg.kafka_url)
    if error:
        stop(error)
    error, started = await KAFKA_SERVICES[name](cfg, pool, kafka)
    if error:
        stop(error)
    coros, readers = started
    log_event(log, "service_started", service=name)
    failed = await run_until_stopped(coros)

    # leave the consumer groups now, so a restarted service gets its partitions at once
    for reader in readers:
        await reader.stop()
    await kafka.stop()
    if failed:
        stop(f"module failed: {', '.join(failed)}")
    if pool:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())

### EOF
