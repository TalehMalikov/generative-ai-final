# __main__.py
#
# Starts the backend in order: database, Kafka, modules, the ingest
# port for phones, then the HTTPS API. Run using: python -m app
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Uvicorn settings: https://www.uvicorn.org/settings/
# [1] SSLContext.minimum_version: https://docs.python.org/3/library/ssl.html#ssl.SSLContext.minimum_version
# [2] docs/challenge/CONTRACT.md, Ports: HTTPS with TLS 1.2 or later
# [3] asyncio tasks: https://docs.python.org/3/library/asyncio-task.html#creating-tasks

import asyncio
import functools
import logging
import ssl
import sys

import uvicorn

from .modules import api, ingest, processor, scheduler, summary, transcription
from .rules.conversations import ConversationTracker
from .rules.repair import SeqUnwrapper
from .shared import db, store
from .shared.bus import EventBus
from .shared.config import CERT_FILE, KEY_FILE, load_config
from .shared.events import CONVERSATION_CLOSED, DAY_CLOSED, FRAMES, TRANSCRIPT_READY
from .shared.kafka import start_publisher, start_reader
from .shared.logs import log_event, setup_logging

log = logging.getLogger("main")


async def prepare_database(pool):
    """
    Helper method for creating the tables (if new), restoring the seq counters, and handing
    back transcription jobs a previous run was working on when it stopped.

    :param pool: Connection pool
    :return: Either error message in case of failure or the SeqUnwrapper in case of success.
    """
    try:
        await store.create_schema(pool)
        unwrapper = SeqUnwrapper()
        unwrapper.last.update(await store.load_last_seqs(pool))
        await store.release_conversations(pool)
        return None, unwrapper
    except db.DB_ERRORS as e:
        return f"database setup error: {e}", None


def create_https_server(cfg):
    """
    Helper method for creating the HTTPS server for the API.

    :param cfg: Backend settings
    :return: Either error message in case of failure or the server in case of success.
    """
    try:
        # [0]
        server_config = uvicorn.Config(api.app, host="0.0.0.0", port=cfg.api_port,
                                       ssl_certfile=CERT_FILE, ssl_keyfile=KEY_FILE,
                                       log_config=None, access_log=False)
        server_config.load()
        # [1], [2]
        server_config.ssl.minimum_version = ssl.TLSVersion.TLSv1_2
        return None, uvicorn.Server(server_config)
    except OSError as e:
        return f"cannot load TLS certificate {CERT_FILE}: {e}", None


def start_modules(pool, cfg, unwrapper, frames_reader, https_server):
    """
    Helper method for starting every module as a background task. The Processor reads
    frames from Kafka; the other topics are still on the in-memory event bus, where every
    subscription is made before anything publishes, so no event is missed.
    If a module crashes, the backend stops and Docker restarts it.

    :param pool: Connection pool
    :param cfg: Backend settings
    :param unwrapper: SeqUnwrapper
    :param frames_reader: KafkaReader on the frames topic, for the Processor
    :param https_server: The HTTPS server, stopped if a module crashes
    :return: (the EventBus, the running tasks, a list that collects failed module names)
    """
    bus = EventBus()
    conversations_queue = bus.subscribe(CONVERSATION_CLOSED)
    transcripts_queue = bus.subscribe(TRANSCRIPT_READY)
    days_queue = bus.subscribe(DAY_CLOSED)
    tasks, failed = [], []
    wait = cfg.transcript_wait_seconds

    def on_done(task):
        if not task.cancelled() and task.exception():
            log_event(log, "module_failed", logging.ERROR, module=task.get_name(), error=repr(task.exception()))
            failed.append(task.get_name())
            https_server.should_exit = True

    # [3] keep a reference to each task, or it may be garbage-collected while running
    for name, coro in (
            ("processor", processor.run_processor(pool, frames_reader, bus, unwrapper, ConversationTracker())),
            ("day_timer", processor.run_day_timer(pool, bus, cfg.quiet_seconds)),
            ("transcription", transcription.run_transcription(pool, conversations_queue, bus, cfg.transcriber_url)),
            ("summary_days", summary.run_on_day_closed(pool, days_queue, bus, wait)),
            ("summary_transcripts", summary.run_on_transcript_ready(pool, transcripts_queue, bus, wait)),
            ("scheduler", scheduler.run_scheduler(pool, bus, cfg.scheduler_interval_seconds))):
        task = asyncio.create_task(coro, name=name)
        task.add_done_callback(on_done)
        tasks.append(task)
    return bus, tasks, failed


def stop(message):
    """
    Helper method for stopping the backend after a fatal error.
    Docker then restarts it (restart: on-failure).

    :param message: What went wrong
    :return: None, the process exits
    """
    log_event(log, "backend_stopped", logging.ERROR, error=message)
    sys.exit(1)


async def main():
    """
    Main entry point: starts every part in order, then serves until stopped.
    """
    # get configuration (log at INFO until the configured level is known)
    setup_logging("INFO")
    error, cfg = load_config()
    if error:
        stop(error)
    setup_logging(cfg.log_level)

    # connect to the database, create the tables, restore the seq counters
    error, pool = await db.connect_to_db(cfg.database_url)
    if error:
        stop(error)
    error, unwrapper = await prepare_database(pool)
    if error:
        stop(error)

    # connect to Kafka: Ingest posts frames, the Processor reads them from its saved offsets
    error, kafka = await start_publisher(cfg.kafka_url)
    if error:
        stop(error)
    error, frames_reader = await start_reader(cfg.kafka_url, FRAMES, "processor",
                                              functools.partial(processor.load_saved_offsets, pool))
    if error:
        stop(error)

    # create the HTTPS server
    error, https_server = create_https_server(cfg)
    if error:
        stop(error)

    # start the modules
    bus, tasks, failed = start_modules(pool, cfg, unwrapper, frames_reader, https_server)

    # open the ingest port for phones
    error, ingest_server = await ingest.start_ingest_server(cfg.ingest_port, kafka)
    if error:
        stop(error)

    # serve until stopped; health answers only from here on
    api.app.state.pool = pool
    log_event(log, "api_starting", port=cfg.api_port)
    await https_server.serve()
    ingest_server.close()
    # stop the modules first, so none is left reading a closed Kafka reader;
    # a batch cut off mid-save is rolled back, frames and offsets together
    for task in tasks:
        task.cancel()
    await kafka.stop()
    # leave the consumer group now, so a restarted Processor gets the partitions at once
    await frames_reader.stop()
    if failed:
        stop(f"module failed: {', '.join(failed)}")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())

### EOF
