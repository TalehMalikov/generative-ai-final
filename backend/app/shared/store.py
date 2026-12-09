# store.py
#
# Every Postgres table and query in one place. Callers run these inside their own
# transactions and handle errors, so a failed batch can be retried as a whole.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] INSERT ... ON CONFLICT: https://www.postgresql.org/docs/17/sql-insert.html#SQL-ON-CONFLICT
# [1] unnest for bulk inserts: https://www.postgresql.org/docs/17/functions-array.html
# [2] SELECT ... FOR UPDATE: https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE

from collections import Counter

from ..rules.frames import AUDIO, SENSOR
from ..rules.report import AudioRow, SensorRow

# a worker renews its claim on a transcription job this often...
CLAIM_HEARTBEAT_SECONDS = 10
# ...so a claim not renewed for this long belongs to a worker that is gone
CLAIM_LEASE_SECONDS = 60

# The unique keys are the frame identities (CONTRACT.md); a resent frame hits them and is skipped.
SCHEMA = """
CREATE TABLE IF NOT EXISTS audio_frames (
    device_id int, boot_id smallint, seq bigint, ts_ms bigint, day date, pcm bytea,
    PRIMARY KEY (device_id, boot_id, seq));
CREATE INDEX IF NOT EXISTS audio_frames_by_time ON audio_frames (device_id, day, ts_ms);

CREATE TABLE IF NOT EXISTS sensor_frames (
    device_id int, boot_id smallint, seq bigint, ts_ms bigint, day date,
    heart_rate smallint, steps int, temperature_c double precision,
    PRIMARY KEY (device_id, boot_id, seq));
CREATE INDEX IF NOT EXISTS sensor_frames_by_day ON sensor_frames (device_id, day);

CREATE TABLE IF NOT EXISTS device_days (
    device_id int, day date,
    status text NOT NULL,                    -- OPEN, CLOSED or REPORTED
    version int NOT NULL,                    -- +1 on every save of new frames
    duplicates int NOT NULL, corrupt int NOT NULL,
    last_frame_at timestamptz NOT NULL, closed_at timestamptz,
    PRIMARY KEY (device_id, day));

CREATE TABLE IF NOT EXISTS reports (
    device_id int, day date, version int NOT NULL, body jsonb NOT NULL,
    PRIMARY KEY (device_id, day));

CREATE TABLE IF NOT EXISTS conversations (
    device_id int, day date, start_ms bigint, end_ms bigint,
    status text NOT NULL,                    -- PENDING, IN_PROGRESS, DONE or FAILED
    transcript text,
    updated_at timestamptz NOT NULL,         -- while IN_PROGRESS: the worker's last heartbeat
    attempt int NOT NULL DEFAULT 0,          -- +1 on every claim: only that claim may save the result
    PRIMARY KEY (device_id, day, start_ms, end_ms));

-- how far the Processor has read each Kafka partition, saved in the same transaction as the frames
CREATE TABLE IF NOT EXISTS kafka_offsets (
    topic text, partition int,
    next_offset bigint NOT NULL,             -- the first message not saved yet
    PRIMARY KEY (topic, partition));

-- where each device's conversation stood after its last saved batch, saved in the same
-- transaction as the frames, so the next Processor to read the device goes on from there
CREATE TABLE IF NOT EXISTS conversation_state (
    device_id int PRIMARY KEY,
    open_start_ms bigint, open_last_ms bigint,   -- the conversation still going; NULL if none
    closed_last_ms bigint);                      -- last audio of the last one that ended; NULL if none
"""


async def create_schema(pool):
    await pool.execute(SCHEMA)


async def load_last_seqs(pool):
    """
    Helper method for reading the highest saved seq of every stream, so seq unwrapping
    continues where it stopped after a restart.

    :param pool: Connection pool
    :return: Dict of (device_id, boot_id, type) to the highest unwrapped seq
    """
    last = {}
    for table, ftype in (("audio_frames", AUDIO), ("sensor_frames", SENSOR)):
        rows = await pool.fetch(f"SELECT device_id, boot_id, max(seq) AS seq FROM {table} GROUP BY 1, 2")
        last.update({(r["device_id"], r["boot_id"], ftype): r["seq"] for r in rows})
    return last


async def insert_audio(conn, rows):
    """
    Helper method for saving audio frames in one statement, skipping any already saved.

    :param conn: Connection inside a transaction
    :param rows: Tuples (device_id, boot_id, seq, ts_ms, day, pcm)
    :return: Counter of (device_id, day) to frames actually inserted
    """
    if not rows:
        return Counter()
    # [0], [1]
    inserted = await conn.fetch(
        """INSERT INTO audio_frames (device_id, boot_id, seq, ts_ms, day, pcm)
           SELECT * FROM unnest($1::int[], $2::smallint[], $3::bigint[], $4::bigint[], $5::date[], $6::bytea[])
           ON CONFLICT DO NOTHING
           RETURNING device_id, day""",
        *zip(*rows))
    return Counter((r["device_id"], r["day"]) for r in inserted)


async def insert_sensors(conn, rows):
    """
    Helper method for saving sensor frames in one statement, skipping any already saved.

    :param conn: Connection inside a transaction
    :param rows: Tuples (device_id, boot_id, seq, ts_ms, day, heart_rate, steps, temperature_c)
    :return: None
    """
    if not rows:
        return
    await conn.execute(
        """INSERT INTO sensor_frames (device_id, boot_id, seq, ts_ms, day, heart_rate, steps, temperature_c)
           SELECT * FROM unnest($1::int[], $2::smallint[], $3::bigint[], $4::bigint[], $5::date[],
                                $6::smallint[], $7::int[], $8::double precision[])
           ON CONFLICT DO NOTHING""",
        *zip(*rows))


async def touch_days(conn, rows):
    """
    Helper method for recording that new frames arrived for some device-days: adds their
    counters, raises the version, and (re)opens the day.

    :param conn: Connection inside a transaction
    :param rows: Tuples (device_id, day, duplicates, corrupt)
    :return: None
    """
    await conn.executemany(
        """INSERT INTO device_days (device_id, day, status, version, duplicates, corrupt, last_frame_at)
           VALUES ($1, $2, 'OPEN', 1, $3, $4, now())
           ON CONFLICT (device_id, day) DO UPDATE SET
               status = 'OPEN', version = device_days.version + 1, closed_at = NULL,
               duplicates = device_days.duplicates + EXCLUDED.duplicates,
               corrupt = device_days.corrupt + EXCLUDED.corrupt,
               last_frame_at = now()""",
        rows)


class AlreadySaved(Exception):
    """Another reader saved this batch's messages first, e.g. during a handover."""


async def save_offsets(conn, topic, ranges):
    """
    Helper method for saving how far a Kafka topic has been read. Run in the same
    transaction as the frames, so frames and offsets are saved together or not at all.
    Each partition is saved only if nobody has saved past the batch's first message yet,
    so two readers that briefly hold the same partition can never both save a batch.

    :param conn: Connection inside a transaction
    :param topic: Topic name, e.g. events.FRAMES
    :param ranges: Dict of partition to (first offset in the batch, next offset to read)
    :return: None, raises AlreadySaved so the caller rolls back the whole batch
    """
    # same order in every transaction, so two readers never wait on each other's rows
    for partition, (first, after) in sorted(ranges.items()):
        # [0] the WHERE makes it a compare-and-set; the row stays locked until commit
        saved = await conn.fetchval(
            """INSERT INTO kafka_offsets (topic, partition, next_offset) VALUES ($1, $2, $3)
               ON CONFLICT (topic, partition) DO UPDATE SET next_offset = EXCLUDED.next_offset
               WHERE kafka_offsets.next_offset <= $4
               RETURNING true""",
            topic, partition, after, first)
        if saved is None:
            raise AlreadySaved(f"{topic} partition {partition} already saved past offset {first}")


async def load_offsets(pool, topic):
    """
    Helper method for reading how far a Kafka topic has been saved.

    :param pool: Connection pool
    :param topic: Topic name
    :return: Dict of partition to the next offset to read
    """
    rows = await pool.fetch("SELECT partition, next_offset FROM kafka_offsets WHERE topic = $1", topic)
    return {r["partition"]: r["next_offset"] for r in rows}


async def save_conversation_state(conn, rows):
    """
    Helper method for saving where devices' conversations stand. Run in the same transaction
    as the frames and offsets, so it always matches how far each device has been saved.

    :param conn: Connection inside a transaction
    :param rows: Tuples (device_id, open_start_ms, open_last_ms, closed_last_ms), None where there is none
    :return: None
    """
    if rows:
        # [0]
        await conn.executemany(
            """INSERT INTO conversation_state (device_id, open_start_ms, open_last_ms, closed_last_ms)
               VALUES ($1, $2, $3, $4)
               ON CONFLICT (device_id) DO UPDATE SET open_start_ms = EXCLUDED.open_start_ms,
                   open_last_ms = EXCLUDED.open_last_ms, closed_last_ms = EXCLUDED.closed_last_ms""",
            rows)


async def load_conversation_state(pool):
    """
    Helper method for reading where every device's conversation stood after its last saved batch.

    :param pool: Connection pool
    :return: List of (device_id, open_start_ms, open_last_ms, closed_last_ms)
    """
    rows = await pool.fetch(
        "SELECT device_id, open_start_ms, open_last_ms, closed_last_ms FROM conversation_state")
    return [tuple(r) for r in rows]


async def close_quiet_days(pool, quiet_seconds):
    """
    Helper method for closing every open day whose phone has sent nothing for quiet_seconds.

    :param pool: Connection pool
    :param quiet_seconds: How long a day must be quiet
    :return: Records (device_id, day, version) of the days just closed
    """
    return await pool.fetch(
        """UPDATE device_days SET status = 'CLOSED', closed_at = now()
           WHERE status = 'OPEN' AND last_frame_at < now() - make_interval(secs => $1)
           RETURNING device_id, day, version""",
        quiet_seconds)


async def find_stuck_days(pool, older_than_seconds, limit):
    """
    Helper method for finding closed days that still have no report long after closing.

    :param pool: Connection pool
    :param older_than_seconds: How long ago they must have closed
    :param limit: Most days to return in one go
    :return: Records (device_id, day, version)
    """
    return await pool.fetch(
        """SELECT device_id, day, version FROM device_days
           WHERE status = 'CLOSED' AND closed_at < now() - make_interval(secs => $1)
           ORDER BY closed_at LIMIT $2""",
        older_than_seconds, limit)


async def lock_day(conn, device_id, day, wait_seconds):
    """
    Helper method for reading a device-day and locking it until the transaction ends,
    so no new frames change it while its report is built.

    :param conn: Connection inside a transaction
    :param device_id: Device ID
    :param day: Date
    :param wait_seconds: How long after closing to wait for transcripts
    :return: Record (status, version, duplicates, corrupt, waited_enough), or None
    """
    # [2]
    return await conn.fetchrow(
        """SELECT status, version, duplicates, corrupt,
                  coalesce(closed_at < now() - make_interval(secs => $3), false) AS waited_enough
           FROM device_days WHERE device_id = $1 AND day = $2 FOR UPDATE""",
        device_id, day, wait_seconds)


async def load_day_frames(conn, device_id, day):
    """
    Helper method for loading a device-day's unique frames, without the audio itself.

    :param conn: Connection
    :param device_id: Device ID
    :param day: Date
    :return: (list of AudioRow, list of SensorRow)
    """
    audio = await conn.fetch(
        "SELECT boot_id, seq, ts_ms FROM audio_frames WHERE device_id = $1 AND day = $2", device_id, day)
    sensors = await conn.fetch(
        """SELECT boot_id, seq, ts_ms, heart_rate, steps, temperature_c FROM sensor_frames
           WHERE device_id = $1 AND day = $2""", device_id, day)
    return [AudioRow(*r) for r in audio], [SensorRow(*r) for r in sensors]


async def save_report(conn, device_id, day, version, body):
    """
    Helper method for saving a day's report and marking the day REPORTED.

    :param conn: Connection inside a transaction
    :param device_id: Device ID
    :param day: Date
    :param version: The day's version the report was built from
    :param body: The report as a JSON string
    :return: None
    """
    await conn.execute(
        """INSERT INTO reports (device_id, day, version, body) VALUES ($1, $2, $3, $4::jsonb)
           ON CONFLICT (device_id, day) DO UPDATE SET version = EXCLUDED.version, body = EXCLUDED.body""",
        device_id, day, version, body)
    await conn.execute(
        "UPDATE device_days SET status = 'REPORTED' WHERE device_id = $1 AND day = $2", device_id, day)


async def add_conversations(conn, rows):
    """
    Helper method for saving conversations that need a transcript, skipping any already saved.

    :param conn: Connection inside a transaction
    :param rows: Tuples (device_id, day, start_ms, end_ms)
    :return: None
    """
    if rows:
        await conn.executemany(
            """INSERT INTO conversations (device_id, day, start_ms, end_ms, status, updated_at)
               VALUES ($1, $2, $3, $4, 'PENDING', now()) ON CONFLICT DO NOTHING""",
            rows)


async def load_conversations(conn, device_id, day):
    """
    Helper method for loading a device-day's transcription jobs.

    :param conn: Connection
    :param device_id: Device ID
    :param day: Date
    :return: Records (start_ms, end_ms, status, transcript)
    """
    return await conn.fetch(
        "SELECT start_ms, end_ms, status, transcript FROM conversations WHERE device_id = $1 AND day = $2",
        device_id, day)


async def claim_conversation(pool, device_id, day, start_ms, end_ms):
    """
    Helper method for taking a waiting transcription job, so no other worker takes it too.

    :param pool: Connection pool
    :return: The claim's attempt number if this worker got it, else None
    """
    return await pool.fetchval(
        """UPDATE conversations SET status = 'IN_PROGRESS', attempt = attempt + 1, updated_at = now()
           WHERE device_id = $1 AND day = $2 AND start_ms = $3 AND end_ms = $4 AND status = 'PENDING'
           RETURNING attempt""",
        device_id, day, start_ms, end_ms)


async def renew_claim(pool, device_id, day, start_ms, end_ms, attempt):
    """
    Helper method for a worker's heartbeat: tells that it is still working on the job.

    :param pool: Connection pool
    :param attempt: The attempt number claim_conversation returned
    :return: True if the claim is still this worker's, False if the job was handed to another
    """
    renewed = await pool.fetchval(
        """UPDATE conversations SET updated_at = now()
           WHERE device_id = $1 AND day = $2 AND start_ms = $3 AND end_ms = $4
             AND status = 'IN_PROGRESS' AND attempt = $5
           RETURNING true""",
        device_id, day, start_ms, end_ms, attempt)
    return bool(renewed)


async def load_conversation_audio(pool, device_id, day, start_ms, end_ms):
    """
    Helper method for loading a conversation's audio frames.

    :param pool: Connection pool
    :return: List of (ts_ms, pcm)
    """
    rows = await pool.fetch(
        """SELECT ts_ms, pcm FROM audio_frames
           WHERE device_id = $1 AND day = $2 AND ts_ms >= $3 AND ts_ms < $4""",
        device_id, day, start_ms, end_ms)
    return [(r["ts_ms"], r["pcm"]) for r in rows]


async def finish_conversation(pool, device_id, day, start_ms, end_ms, attempt, status, transcript):
    """
    Helper method for saving a transcription job's result, only if the claim is still this
    worker's: a worker whose claim ran out may still be working, and must not overwrite the new owner.

    :param pool: Connection pool
    :param attempt: The attempt number claim_conversation returned
    :param status: DONE or FAILED
    :param transcript: The text, or None
    :return: True if saved, False if the job was handed to another worker
    """
    saved = await pool.fetchval(
        """UPDATE conversations SET status = $6, transcript = $7, updated_at = now()
           WHERE device_id = $1 AND day = $2 AND start_ms = $3 AND end_ms = $4
             AND status = 'IN_PROGRESS' AND attempt = $5
           RETURNING true""",
        device_id, day, start_ms, end_ms, attempt, status, transcript)
    return bool(saved)


async def release_abandoned_conversations(pool, older_than_seconds, limit):
    """
    Helper method for handing back jobs whose worker stopped renewing its claim (it crashed,
    or was cut off), so another worker can take them.

    :param pool: Connection pool
    :param older_than_seconds: How long since the last heartbeat
    :param limit: Most jobs to hand back in one go
    :return: Records (device_id, day, start_ms, end_ms) of the jobs handed back
    """
    # [2] SKIP LOCKED: a job a worker is saving right now is left alone
    return await pool.fetch(
        """UPDATE conversations SET status = 'PENDING', updated_at = now()
           WHERE (device_id, day, start_ms, end_ms) IN (
               SELECT device_id, day, start_ms, end_ms FROM conversations
               WHERE status = 'IN_PROGRESS' AND updated_at < now() - make_interval(secs => $1)
               ORDER BY updated_at LIMIT $2 FOR UPDATE SKIP LOCKED)
           RETURNING device_id, day, start_ms, end_ms""",
        older_than_seconds, limit)


async def find_stuck_conversations(pool, older_than_seconds, limit):
    """
    Helper method for finding waiting transcription jobs whose event may have been lost.

    :param pool: Connection pool
    :param older_than_seconds: How long they must have waited
    :param limit: Most jobs to return in one go
    :return: Records (device_id, day, start_ms, end_ms)
    """
    return await pool.fetch(
        """SELECT device_id, day, start_ms, end_ms FROM conversations
           WHERE status = 'PENDING' AND updated_at < now() - make_interval(secs => $1)
           ORDER BY updated_at LIMIT $2""",
        older_than_seconds, limit)


async def read_summary(pool, device_id, day):
    """
    Helper method for reading what the API needs for one device-day.

    :param pool: Connection pool
    :param device_id: Device ID
    :param day: Date
    :return: Record (status, version, report_version, body), or None if there is no data
    """
    return await pool.fetchrow(
        """SELECT d.status, d.version, r.version AS report_version, r.body::text AS body
           FROM device_days d LEFT JOIN reports r USING (device_id, day)
           WHERE d.device_id = $1 AND d.day = $2""",
        device_id, day)

### EOF
