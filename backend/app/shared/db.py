# db.py
#
# Connection pool to Postgres.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] asyncpg connection pools: https://magicstack.github.io/asyncpg/current/api/index.html#connection-pools

import asyncio
import logging

import asyncpg

from .logs import log_event

CONNECT_ATTEMPTS = 30
CONNECT_RETRY_SECONDS = 1
DB_ERRORS = (OSError, asyncpg.PostgresError, asyncpg.InterfaceError)

log = logging.getLogger("db")


async def connect_to_db(database_url):
    """
    Helper method for connecting to Postgres, retrying while it starts or restarts.

    :param database_url: Postgres connection URL
    :return: Either error message in case of failure or connection pool in case of success.
    """
    for attempt in range(1, CONNECT_ATTEMPTS + 1):
        try:
            # [0]
            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=5)
            log_event(log, "db_connected", attempt=attempt)
            return None, pool
        except DB_ERRORS as e:
            log_event(log, "db_not_ready", logging.WARNING, attempt=attempt, error=str(e))
            await asyncio.sleep(CONNECT_RETRY_SECONDS)

    return f"could not connect to Postgres after {CONNECT_ATTEMPTS} attempts", None


async def close_db(pool):
    """
    Helper method for closing all Postgres connections.

    :param pool: Connection pool
    :return: Either error message in case of failure or None in case of success.
    """
    try:
        await pool.close()
        return None
    except DB_ERRORS as e:
        return f"db close error: {e}"

### EOF
