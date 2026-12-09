# vectors.py
#
# The vector store: transcript chunks and their embeddings, kept in Postgres with
# pgvector next to the conversations they came from. Every search is for one
# device, so one user's question can never return another's conversations.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] pgvector, HNSW index and cosine distance (<=>): https://github.com/pgvector/pgvector
# [1] asyncpg transactions: https://magicstack.github.io/asyncpg/current/api/index.html#transactions

from .embeddings import DIMENSIONS, to_pgvector

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS transcript_chunks (
    device_id int, day date, start_ms bigint, end_ms bigint,
    chunk_no int,                            -- 0, 1, 2 ... in the order they were said
    body text NOT NULL,
    embedding vector({DIMENSIONS}) NOT NULL,
    PRIMARY KEY (device_id, day, start_ms, end_ms, chunk_no),
    FOREIGN KEY (device_id, day, start_ms, end_ms) REFERENCES conversations ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS transcript_chunks_by_meaning
    ON transcript_chunks USING hnsw (embedding vector_cosine_ops);
"""


async def create_schema(pool):
    await pool.execute(SCHEMA)


async def load_transcribed(pool, device_id, day):
    """
    Helper method for reading a device-day's transcribed conversations.

    :param pool: Connection pool
    :param device_id: Device ID
    :param day: The day, a date
    :return: List of records with start_ms, end_ms and transcript
    """
    return await pool.fetch(
        "SELECT start_ms, end_ms, transcript FROM conversations"
        " WHERE device_id = $1 AND day = $2 AND status = 'DONE'", device_id, day)


async def load_indexed(pool, device_id, day):
    """
    Helper method for reading which of a device-day's conversations already have chunks.

    :return: Set of (start_ms, end_ms)
    """
    rows = await pool.fetch("SELECT DISTINCT start_ms, end_ms FROM transcript_chunks"
                            " WHERE device_id = $1 AND day = $2", device_id, day)
    return {(r["start_ms"], r["end_ms"]) for r in rows}


async def replace_chunks(pool, device_id, day, keep, new_chunks):
    """
    Helper method for saving a device-day's new chunks and dropping those of replaced
    conversations, in one transaction.

    :param keep: Set of (start_ms, end_ms) whose chunks stay
    :param new_chunks: List of (start_ms, end_ms, chunk_no, body, vector)
    :return: None
    """
    # [1]
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(
            "DELETE FROM transcript_chunks WHERE device_id = $1 AND day = $2"
            " AND (start_ms, end_ms) NOT IN (SELECT * FROM unnest($3::bigint[], $4::bigint[]))",
            device_id, day, [s for s, _ in keep], [e for _, e in keep])
        await conn.executemany(
            "INSERT INTO transcript_chunks VALUES ($1, $2, $3, $4, $5, $6, $7::vector) ON CONFLICT DO NOTHING",
            [(device_id, day, s, e, n, body, to_pgvector(v)) for s, e, n, body, v in new_chunks])


async def find_unindexed_days(pool):
    """
    Helper method for finding device-days with transcripts but no chunks yet,
    e.g. those transcribed before the indexer first ran.

    :return: List of records with device_id and day
    """
    return await pool.fetch(
        "SELECT DISTINCT c.device_id, c.day FROM conversations c WHERE c.status = 'DONE'"
        " AND NOT EXISTS (SELECT 1 FROM transcript_chunks t WHERE (t.device_id, t.day, t.start_ms, t.end_ms)"
        " = (c.device_id, c.day, c.start_ms, c.end_ms)) ORDER BY 1, 2")


async def search_chunks(pool, device_id, vector, limit):
    """
    Helper method for finding one device's chunks closest in meaning to a question.

    :param pool: Connection pool
    :param device_id: Only this device's conversations are searched
    :param vector: The question's embedding
    :param limit: How many chunks to return
    :return: List of records with day, start_ms, end_ms, chunk_no, body and distance (0 = same meaning)
    """
    # [0]
    return await pool.fetch(
        "SELECT day, start_ms, end_ms, chunk_no, body, embedding <=> $2::vector AS distance"
        " FROM transcript_chunks WHERE device_id = $1 ORDER BY distance LIMIT $3",
        device_id, to_pgvector(vector), limit)


async def list_devices(pool):
    """
    Helper method for listing the devices that have indexed conversations.

    :return: List of records with device_id, days and chunks
    """
    return await pool.fetch("SELECT device_id, count(DISTINCT day) AS days, count(*) AS chunks"
                            " FROM transcript_chunks GROUP BY 1 ORDER BY 1")


async def load_conversation_times(pool, device_id):
    """
    Helper method for reading when each of a device's conversations started and ended.
    A conversation extended by late frames counts once, with its latest end.

    :param pool: Connection pool
    :param device_id: Device ID
    :return: List of records with day, start_ms and end_ms, in time order
    """
    return await pool.fetch(
        "SELECT DISTINCT ON (day, start_ms) day, start_ms, end_ms FROM conversations"
        " WHERE device_id = $1 ORDER BY day, start_ms, end_ms DESC", device_id)

### EOF
