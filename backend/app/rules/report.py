# report.py
#
# Builds one device's summary for one day (CONTRACT.md) from its unique frames:
# link stats, gaps, conversations and sensor stats. Pure functions, no I/O.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, Summary JSON: the shape of the report
# [1] docs/challenge/CONTRACT.md, Counting rules: how every number is counted
# [2] datetime.fromtimestamp: https://docs.python.org/3/library/datetime.html#datetime.datetime.fromtimestamp

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

FRAME_MS = 20                  # one audio frame covers 20 ms
CONVERSATION_SILENCE_MS = 5000
STEPS_RANGE = 65536            # steps is a 16-bit counter


@dataclass(frozen=True, slots=True)
class AudioRow:
    boot_id: int
    seq: int                   # unwrapped
    timestamp_ms: int


@dataclass(frozen=True, slots=True)
class SensorRow:
    boot_id: int
    seq: int                   # unwrapped
    timestamp_ms: int
    heart_rate: int | None     # None = no valid reading
    steps: int
    temperature_c: float | None


def build_report(device_id, date, audio, sensors, duplicates, corrupt):
    """
    Helper method for building the summary JSON of one device for one day.

    :param device_id: Device ID
    :param date: UTC date, "YYYY-MM-DD"
    :param audio: Unique valid audio frames of that day, as AudioRow
    :param sensors: Unique valid sensor frames of that day, as SensorRow
    :param duplicates: Audio frames received again that day
    :param corrupt: Frames with a wrong CRC that day
    :return: The summary as a dict
    """
    # [0]
    return {
        "device_id": device_id,
        "date": date,
        "link": {
            "audio_frames_unique": len(audio),
            "duplicates_dropped": duplicates,
            "corrupt_dropped": corrupt,
            "reboots": count_reboots(audio, sensors),
            "gaps": find_gaps(audio),
        },
        "conversations": find_conversations(audio),
        "sensors": {
            "heart_rate": heart_rate_stats(sensors),
            "temperature_c": temperature_stats(sensors),
            "steps": total_steps(sensors),
        },
    }


def count_reboots(audio, sensors):
    """
    Helper method for counting reboots: distinct boot IDs seen, minus one.

    :param audio: Unique audio frames
    :param sensors: Unique sensor frames
    :return: Number of reboots
    """
    boots = {row.boot_id for row in audio} | {row.boot_id for row in sensors}
    return max(len(boots) - 1, 0)


def find_gaps(audio):
    """
    Helper method for finding gaps: within one boot, wherever neighbouring frames' seq differ by
    more than 1. A gap starts 20 ms after the earlier frame and ends at the later one.

    :param audio: Unique audio frames
    :return: Gaps in time order, as {"start", "end"}
    """
    # [1] gaps never span two boots
    gaps = []
    for rows in group_by_boot(audio).values():
        rows.sort(key=lambda row: row.seq)
        for before, after in zip(rows, rows[1:]):
            if after.seq - before.seq > 1:
                gaps.append((before.timestamp_ms + FRAME_MS, after.timestamp_ms))
    return [{"start": iso_time(start), "end": iso_time(end)} for start, end in sorted(gaps)]


def find_conversations(audio):
    """
    Helper method for finding conversations: frames in time order, split wherever two
    neighbours are more than 5000 ms apart. A conversation ends 20 ms after its last frame.

    :param audio: Unique audio frames
    :return: Conversations in time order, as {"start", "end", "transcript"}
    """
    rows = sorted(audio, key=lambda row: (row.timestamp_ms, row.boot_id, row.seq))
    conversations = []
    for row in rows:
        if conversations and row.timestamp_ms - conversations[-1][1] <= CONVERSATION_SILENCE_MS:
            conversations[-1][1] = row.timestamp_ms
        else:
            conversations.append([row.timestamp_ms, row.timestamp_ms])
    return [{"start": iso_time(start), "end": iso_time(last + FRAME_MS), "transcript": None}
            for start, last in conversations]


def heart_rate_stats(sensors):
    """
    Helper method for heart rate min, max and average, leaving out "no valid reading".

    :param sensors: Unique sensor frames
    :return: {"min", "max", "avg"}, or None if there is no valid reading
    """
    values = [row.heart_rate for row in sensors if row.heart_rate is not None]
    if not values:
        return None
    return {"min": min(values), "max": max(values), "avg": round(sum(values) / len(values), 1)}


def temperature_stats(sensors):
    """
    Helper method for temperature min, max and average in °C, each rounded to one decimal.

    :param sensors: Unique sensor frames
    :return: {"min", "max", "avg"}, or None if the device never sent a temperature
    """
    values = [row.temperature_c for row in sensors if row.temperature_c is not None]
    if not values:
        return None
    return {"min": round(min(values), 1), "max": round(max(values), 1),
            "avg": round(sum(values) / len(values), 1)}


def total_steps(sensors):
    """
    Helper method for the day's steps: steps restart at 0 after a reboot, so add up the last
    value of each boot. Within a boot, a drop means the 16-bit counter wrapped past 65535.

    :param sensors: Unique sensor frames
    :return: Total steps
    """
    total = 0
    for rows in group_by_boot(sensors).values():
        rows.sort(key=lambda row: row.seq)
        wraps = sum(after.steps < before.steps for before, after in zip(rows, rows[1:]))
        total += rows[-1].steps + wraps * STEPS_RANGE
    return total


def group_by_boot(rows):
    """
    Helper method for grouping frames by boot ID.

    :param rows: Audio or sensor rows
    :return: Dict of boot ID to a list of its rows
    """
    boots = defaultdict(list)
    for row in rows:
        boots[row.boot_id].append(row)
    return boots


def utc_day(timestamp_ms):
    """
    Helper method for the UTC calendar date a frame belongs to.

    :param timestamp_ms: Unix epoch milliseconds
    :return: datetime.date
    """
    # [2]
    return datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc).date()


def utc_date(timestamp_ms):
    """
    Helper method for the UTC calendar date a frame belongs to, as text.

    :param timestamp_ms: Unix epoch milliseconds
    :return: "YYYY-MM-DD"
    """
    return utc_day(timestamp_ms).isoformat()


def iso_time(timestamp_ms):
    """
    Helper method for formatting a time the way the contract does: UTC, milliseconds, "Z".

    :param timestamp_ms: Unix epoch milliseconds
    :return: e.g. "2026-03-14T07:05:00.000Z"
    """
    moment = datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")

### EOF
