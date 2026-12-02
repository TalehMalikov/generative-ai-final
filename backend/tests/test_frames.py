# test_frames.py
#
# Tests for the frame parser: small hand-made streams for each kind of damage,
# then the real practice day checked against truth.json and faults.json.
# Run using: python -m pytest  (from backend/)
##

import dataclasses
import json
import zlib
from pathlib import Path

import pytest

from app.rules.frames import (AUDIO, CRC, HEADER, PAYLOAD_LEN, SENSOR, SENSOR_V1, SENSOR_V2,
                              FrameParser, HeaderCheck, decode_sensor)

REPO = Path(__file__).resolve().parents[2]


def encode(ftype=AUDIO, version=2, seq=100, payload=None):
    """
    Helper method for building one frame's bytes the way the device does (SPEC.md).

    :param ftype: AUDIO or SENSOR
    :param version: Firmware version, 1 or 2
    :param seq: Sequence number
    :param payload: Payload bytes; zeros of the right length by default
    :return: Frame bytes, CRC included
    """
    if payload is None:
        payload = bytes(PAYLOAD_LEN[(version, ftype)])
    body = HEADER.pack(0xA55A, version, ftype, 1, 37, 0, seq, 1_773_471_900_000, len(payload)) + payload
    return body + CRC.pack(zlib.crc32(body))


def parse(data, chunk_size=None):
    """
    Helper method for feeding a byte stream to a new parser, whole or in chunks.

    :param data: Bytes to parse
    :param chunk_size: Feed this many bytes at a time; None feeds everything at once
    :return: (frames found, the parser)
    """
    parser = FrameParser()
    size = chunk_size or max(len(data), 1)
    frames = []
    for i in range(0, len(data), size):
        frames += parser.feed(data[i:i + size])
    return frames, parser


def test_reads_audio_and_sensor_frames():
    frames, parser = parse(encode(AUDIO, seq=1) + encode(SENSOR, seq=2))
    assert [(f.type, f.seq, f.crc_ok) for f in frames] == [(AUDIO, 1, True), (SENSOR, 2, True)]
    assert parser.junk_bytes == 0 and parser.leftover_bytes() == 0


def test_frame_split_across_chunks():
    data = encode(AUDIO, seq=1) + encode(SENSOR, seq=2)
    whole, _ = parse(data)
    one_byte_at_a_time, _ = parse(data, chunk_size=1)
    assert one_byte_at_a_time == whole


def test_skips_junk_between_frames():
    junk = bytes.fromhex("99cbf6fd6afb75a8cfbf4eeb")
    frames, parser = parse(encode(seq=1) + junk + encode(seq=2))
    assert [f.seq for f in frames] == [1, 2]
    assert parser.junk_bytes == len(junk)


def test_skips_fake_magic_inside_junk():
    junk = b"\x5a\xa5" + bytes(30)
    frames, parser = parse(encode(seq=1) + junk + encode(seq=2))
    assert [f.seq for f in frames] == [1, 2]
    assert parser.junk_bytes == len(junk)


def test_corrupt_frame_is_reported_and_next_frame_still_read():
    bad = bytearray(encode(seq=1))
    bad[30] ^= 0x74  # flip bits in the payload, as faults.json does
    frames, _ = parse(bytes(bad) + encode(seq=2))
    assert [(f.seq, f.crc_ok) for f in frames] == [(1, False), (2, True)]


def test_cut_off_frame_waits_at_end_of_connection():
    partial = encode(seq=1)[:498]
    frames, parser = parse(partial)
    assert frames == []
    assert parser.leftover_bytes() == 498


def test_cut_off_frame_glued_to_next_bytes_is_not_corrupt():
    partial = encode(seq=1)[:498]
    frames, parser = parse(partial + encode(seq=2) + encode(seq=3))
    assert [(f.seq, f.crc_ok) for f in frames] == [(2, True), (3, True)]
    assert parser.cut_off_bytes == 498


def corrupt(frame, **changes):
    """
    Helper method for turning a valid frame into a corrupt one, optionally with header changes.

    :param frame: A valid Frame
    :param changes: Header fields to change, e.g. device_id=9
    :return: The corrupt Frame
    """
    return dataclasses.replace(frame, crc_ok=False, **changes)


def test_header_check_keeps_corrupt_frames_with_an_intact_header():
    valid = parse(encode(seq=1))[0][0]
    check = HeaderCheck()
    assert check.check(valid) == [valid]
    bad = corrupt(valid, seq=2)
    assert check.check(bad) == [bad]


def test_header_check_drops_corrupt_frames_with_a_damaged_header():
    valid = parse(encode(seq=1))[0][0]
    check = HeaderCheck()
    check.check(valid)
    assert check.check(corrupt(valid, device_id=9)) == []                        # wrong device
    assert check.check(corrupt(valid, timestamp_ms=valid.timestamp_ms + 2**40)) == []  # far-off time
    assert check.rejected == 2


def test_header_check_holds_a_corrupt_frame_until_the_first_valid_one():
    valid = parse(encode(seq=2))[0][0]
    early_good, early_bad = corrupt(valid, seq=1), corrupt(valid, device_id=9)
    check = HeaderCheck()
    assert check.check(early_good) == [] and check.check(early_bad) == []
    assert check.check(valid) == [early_good, valid]


def test_decodes_sensor_v1_and_v2():
    v1 = decode_sensor(parse(encode(SENSOR, version=1, payload=SENSOR_V1.pack(61, 120, 10, -20, 1005)))[0][0])
    v2 = decode_sensor(parse(encode(SENSOR, version=2, payload=SENSOR_V2.pack(61, 120, 10, -20, 1005, 2285)))[0][0])
    assert (v1.heart_rate, v1.steps, v1.accel_mg, v1.temperature_c) == (61, 120, (10, -20, 1005), None)
    assert (v2.heart_rate, v2.temperature_c) == (61, 22.85)


def test_no_reading_values_become_none():
    reading = decode_sensor(parse(encode(SENSOR, payload=SENSOR_V2.pack(255, 0, 0, 0, 0, -32768)))[0][0])
    assert reading.heart_rate is None and reading.temperature_c is None


@pytest.mark.parametrize("device", [1, 2, 3])
def test_practice_day_matches_truth(device):
    raw = REPO / "raw" / f"device-{device}.bin"
    if not raw.exists():
        pytest.skip("run: docker compose run --rm emulator --out /raw")

    truth = next(d["link"] for d in json.loads((REPO / "data/practice/truth.json").read_text())["devices"]
                 if d["device_id"] == device)
    faults = json.loads((REPO / "data/practice/faults.json").read_text())["devices"][str(device)]

    frames, parser = parse(raw.read_bytes(), chunk_size=64 * 1024)
    audio = [f for f in frames if f.crc_ok and f.type == AUDIO]
    unique_audio = {(f.boot_id, f.seq) for f in audio}

    assert sum(not f.crc_ok for f in frames) == truth["corrupt_dropped"]
    assert len(unique_audio) == truth["audio_frames_unique"]
    assert len(audio) - len(unique_audio) == truth["duplicates_dropped"]
    assert parser.junk_bytes == sum(len(op["bytes"]) // 2 for op in faults if op["op"] == "junk")
    assert parser.cut_off_bytes == sum(op["cut_bytes"] for op in faults if op["op"] == "disconnect")

### EOF
