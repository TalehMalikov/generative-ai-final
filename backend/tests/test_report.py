# test_report.py
#
# Tests for the repair and report rules: each rule on small hand-made data, then
# the whole practice day (parser → unwrap → dedup → report) against truth.json,
# with the validator's tolerances (TOOLS.md).
##

import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pytest

from app.rules.frames import AUDIO, Frame, FrameParser, HeaderCheck, decode_sensor
from app.rules.repair import SeqUnwrapper, unwrap_seq
from app.rules.report import (AudioRow, SensorRow, build_report, count_reboots, find_conversations,
                        find_gaps, heart_rate_stats, iso_time, temperature_stats, total_steps,
                        utc_day)

REPO = Path(__file__).resolve().parents[2]
T0 = 1_773_471_900_000  # 2026-03-14T07:05:00.000Z


def sensor(boot_id=1, seq=0, steps=0, heart_rate=70, temperature_c=20.0):
    return SensorRow(boot_id, seq, T0 + seq * 1000, heart_rate, steps, temperature_c)


def test_seq_keeps_counting_past_65535():
    assert unwrap_seq(0, last=65535) == 65536
    assert unwrap_seq(65535, last=65536) == 65535  # a late frame lands just before
    assert unwrap_seq(49732, last=None) == 49732


def test_seq_keeps_counting_through_many_wraps():
    last = None
    for n in range(40_000, 220_000):  # wraps at 65536, 131072 and 196608
        last = unwrap_seq(n % 65536, last)
        assert last == n


def test_unwrapper_keeps_each_stream_separate():
    frame = lambda boot_id, seq: Frame(2, AUDIO, 1, boot_id, seq, T0, b"", True)
    unwrapper = SeqUnwrapper()
    assert unwrapper.unwrap(frame(37, 65535))[3] == 65535
    assert unwrapper.unwrap(frame(37, 0))[3] == 65536
    assert unwrapper.unwrap(frame(38, 5))[3] == 5  # new boot: its own stream


def test_gaps_within_a_boot_only():
    audio = [AudioRow(1, 1, T0), AudioRow(1, 2, T0 + 20), AudioRow(1, 4, T0 + 60),
             AudioRow(2, 900, T0 + 100)]  # boot changes: never a gap
    assert find_gaps(audio) == [{"start": iso_time(T0 + 40), "end": iso_time(T0 + 60)}]


def test_conversation_splits_after_more_than_5_seconds():
    audio = [AudioRow(1, 1, T0), AudioRow(1, 2, T0 + 5000), AudioRow(1, 3, T0 + 10_001)]
    assert find_conversations(audio) == [
        {"start": iso_time(T0), "end": iso_time(T0 + 5020), "transcript": None},
        {"start": iso_time(T0 + 10_001), "end": iso_time(T0 + 10_021), "transcript": None},
    ]


def test_steps_add_the_last_value_of_each_boot():
    rows = [sensor(1, 0, 100), sensor(1, 1, 500), sensor(2, 0, 0), sensor(2, 1, 300)]
    assert total_steps(rows) == 800


def test_steps_counter_wrapping_within_a_boot():
    rows = [sensor(1, 0, 65530), sensor(1, 1, 65535), sensor(1, 2, 3), sensor(1, 3, 10)]
    assert total_steps(rows) == 65536 + 10


def test_no_reading_values_are_left_out():
    rows = [sensor(heart_rate=None, temperature_c=None), sensor(seq=1, heart_rate=60, temperature_c=None),
            sensor(seq=2, heart_rate=81, temperature_c=None)]
    assert heart_rate_stats(rows) == {"min": 60, "max": 81, "avg": 70.5}
    assert temperature_stats(rows) is None


def test_reboots_are_distinct_boots_minus_one():
    assert count_reboots([AudioRow(37, 1, T0)], [sensor(37), sensor(38)]) == 1
    assert count_reboots([], []) == 0


def test_time_format_matches_contract():
    assert iso_time(T0) == "2026-03-14T07:05:00.000Z"
    assert utc_day(T0).isoformat() == "2026-03-14"


def summarize_practice_day(device):
    """
    Helper method for running the whole chain offline on a raw dump, like the live backend:
    parse, check corrupt headers, unwrap, drop duplicates by identity, then build the report.

    :param device: Device ID
    :return: The report for the practice day
    """
    data = (REPO / "raw" / f"device-{device}.bin").read_bytes()
    parser, headers, unwrapper, seen = FrameParser(), HeaderCheck(), SeqUnwrapper(), set()
    audio, sensors, duplicates, corrupt = defaultdict(list), defaultdict(list), Counter(), Counter()

    frames = (frame for i in range(0, len(data), 64 * 1024)
              for parsed in parser.feed(data[i:i + 64 * 1024])
              for frame in headers.check(parsed))
    for frame in frames:
        date = utc_day(frame.timestamp_ms).isoformat()
        if not frame.crc_ok:
            corrupt[date] += 1
            continue
        identity = unwrapper.unwrap(frame)
        if identity in seen:
            duplicates[date] += frame.type == AUDIO
            continue
        seen.add(identity)
        if frame.type == AUDIO:
            audio[date].append(AudioRow(frame.boot_id, identity[3], frame.timestamp_ms))
        else:
            reading = decode_sensor(frame)
            sensors[date].append(SensorRow(frame.boot_id, identity[3], frame.timestamp_ms,
                                           reading.heart_rate, reading.steps, reading.temperature_c))

    date = "2026-03-14"
    return build_report(device, date, audio[date], sensors[date], duplicates[date], corrupt[date])


def to_ms(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000


def assert_times_close(observed, expected, tolerance_ms):
    assert len(observed) == len(expected)
    for got, want in zip(observed, expected):
        assert abs(to_ms(got["start"]) - to_ms(want["start"])) <= tolerance_ms
        assert abs(to_ms(got["end"]) - to_ms(want["end"])) <= tolerance_ms


@pytest.mark.parametrize("device", [1, 2, 3])
def test_practice_day_matches_truth(device):
    if not (REPO / "raw" / f"device-{device}.bin").exists():
        pytest.skip("run: docker compose run --rm emulator --out /raw")
    truth = next(d for d in json.loads((REPO / "data/practice/truth.json").read_text())["devices"]
                 if d["device_id"] == device)
    report = summarize_practice_day(device)

    for field in ("audio_frames_unique", "duplicates_dropped", "corrupt_dropped", "reboots"):
        assert report["link"][field] == truth["link"][field], field
    assert_times_close(report["link"]["gaps"], truth["link"]["gaps"], 25)
    assert_times_close(report["conversations"], truth["conversations"], 1000)

    sensors, expected = report["sensors"], truth["sensors"]
    assert sensors["steps"] == expected["steps"]
    hr, want_hr = sensors["heart_rate"], expected["heart_rate"]
    assert (hr["min"], hr["max"]) == (want_hr["min"], want_hr["max"])
    assert hr["avg"] == pytest.approx(want_hr["avg"], abs=0.1 + 1e-9)
    if expected["temperature_c"] is None:
        assert sensors["temperature_c"] is None
    else:
        for key in ("min", "max", "avg"):
            assert sensors["temperature_c"][key] == pytest.approx(expected["temperature_c"][key], abs=0.1 + 1e-9)

### EOF
