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

# The unique keys are the frame identities (CONTRACT.md); a resent frame hits them and is skipped.
SCHEMA = """
CREATE TABLE IF NOT EXISTS audio_frames (
    device_id int, boot_id smallint, seq bigint, ts_ms bigint, day date, pcm bytea,
    PRIMARY KEY (device_id, boot_id, seq));
CREATE INDEX IF NOT EXISTS audio_frames_by_day ON audio_frames (device_id, day);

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


async def lock_day(conn, device_id, day):
    """
    Helper method for reading a device-day and locking it until the transaction ends,
    so no new frames change it while its report is built.

    :param conn: Connection inside a transaction
    :param device_id: Device ID
    :param day: Date
    :return: Record (status, version, duplicates, corrupt), or None
    """
    # [2]
    return await conn.fetchrow(
        """SELECT status, version, duplicates, corrupt FROM device_days
           WHERE device_id = $1 AND day = $2 FOR UPDATE""",
        device_id, day)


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
