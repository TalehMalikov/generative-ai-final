# __main__.py
#
# Starts the backend: Postgres connection, then the ingest port for phones,
# then the HTTPS API. Run using: python -m app
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Uvicorn settings: https://www.uvicorn.org/settings/
# [1] SSLContext.minimum_version: https://docs.python.org/3/library/ssl.html#ssl.SSLContext.minimum_version
# [2] CONTRACT.md, Ports: HTTPS with TLS 1.2 or later

import asyncio
import logging
import ssl
import sys

import uvicorn

from . import api, db, ingest
from .config import CERT_FILE, KEY_FILE, load_config
from .logs import log_event, setup_logging

log = logging.getLogger("main")


def create_https_server(cfg):
    """
    Helper method for creating the HTTPS server for the API.

    :param cfg: Backend settings
    :return: Either error message in case of failure or the server in case of success.
    """
    try:
        # [0]
        server_config = uvicorn.Config(
            api.app,
            host="0.0.0.0",
            port=cfg.api_port,
            ssl_certfile=CERT_FILE,
            ssl_keyfile=KEY_FILE,
            log_config=None,
            access_log=False,
        )
        server_config.load()
        # [1], [2]
        server_config.ssl.minimum_version = ssl.TLSVersion.TLSv1_2
        return None, uvicorn.Server(server_config)
    except OSError as e:
        return f"cannot load TLS certificate {CERT_FILE}: {e}", None


async def shutdown(ingest_server, pool):
    """
    Helper method for closing the ingest port and the database connections.

    :param ingest_server: Running ingest server
    :param pool: Postgres connection pool
    :return: None
    """
    ingest_server.close()
    error = await db.close_db(pool)
    if error:
        log_event(log, "shutdown_error", logging.WARNING, error=error)


def stop(message):
    """
    Helper method for stopping the backend after a fatal startup error.
    Docker then restarts it (restart: on-failure).

    :param message: What went wrong
    :return: None, the process exits
    """
    log_event(log, "startup_failed", logging.ERROR, error=message)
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

    # connect to the database
    error, pool = await db.connect_to_db(cfg.database_url)
    if error:
        stop(error)

    # open the ingest port for phones
    error, ingest_server = await ingest.start_ingest_server(cfg.ingest_port)
    if error:
        stop(error)

    # create the HTTPS server
    error, https_server = create_https_server(cfg)
    if error:
        stop(error)

    # serve until stopped; health answers only from here on
    log_event(log, "api_starting", port=cfg.api_port)
    try:
        await https_server.serve()
    finally:
        await shutdown(ingest_server, pool)


if __name__ == "__main__":
    asyncio.run(main())

### EOF
