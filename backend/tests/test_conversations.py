# test_conversations.py
#
# Tests for stage 2's pure logic: conversation boundaries during the stream and
# at the end of the day, matching them up, and building the audio to transcribe.
##

from pathlib import Path

import pytest

from app.rules.audio import FRAME_BYTES, MAX_REQUEST_BYTES, build_pcm, split_pcm
from app.rules.conversations import ConversationTracker, conversation_spans, match_spans
from app.rules.frames import AUDIO, FrameParser, HeaderCheck

REPO = Path(__file__).resolve().parents[2]
T0 = 1_773_471_900_000


def job(start, end, status="DONE", transcript="hello"):
    return {"start_ms": start, "end_ms": end, "status": status, "transcript": transcript}


def test_spans_split_after_more_than_5_seconds():
    assert conversation_spans([T0 + 5000, T0, T0 + 10_001]) == [(T0, T0 + 5020), (T0 + 10_001, T0 + 10_021)]


def test_tracker_closes_a_conversation_when_time_moves_5_seconds_on():
    tracker = ConversationTracker()
    assert tracker.add(1, T0, is_audio=True) is None
    assert tracker.add(1, T0 + 20, is_audio=True) is None
    assert tracker.add(1, T0 + 5020, is_audio=False) is None           # exactly 5 s: still open
    assert tracker.add(1, T0 + 5021, is_audio=False) == (T0, T0 + 40)  # a sensor frame closes it


def test_tracker_ignores_late_frames_of_a_closed_conversation():
    tracker = ConversationTracker()
    tracker.add(1, T0, is_audio=True)
    tracker.add(1, T0 + 6000, is_audio=False)
    assert tracker.add(1, T0, is_audio=True) is None      # a resent frame: no new conversation
    assert tracker.add(1, T0 + 20_000, is_audio=False) is None


def test_tracker_handed_a_device_mid_conversation_keeps_its_real_start():
    # Processor A follows the start of device 1's conversation and saves its state
    before = ConversationTracker()
    before.add(1, T0, is_audio=True)
    before.add(1, T0 + 20, is_audio=True)
    before.add(2, T0, is_audio=True)
    before.add(2, T0 + 6000, is_audio=False)
    saved = before.state_of({1, 2})
    assert saved == [(1, T0, T0 + 20, None), (2, None, None, T0)]

    # Processor B takes over; its own stale state for device 1 is replaced
    after = ConversationTracker()
    after.open = {1: [T0 + 99_000, T0 + 99_000]}
    after.restore(saved)
    after.add(1, T0 + 40, is_audio=True)
    assert after.add(1, T0 + 6000, is_audio=False) == (T0, T0 + 60)
    # device 2's closed conversation stays closed: a resent frame starts nothing
    assert after.add(2, T0, is_audio=True) is None
    assert after.add(2, T0 + 20_000, is_audio=False) is None


def test_match_spans_with_tolerance_and_status():
    jobs = [job(T0 + 20, T0 + 5000), job(T0 + 60_000, T0 + 70_000, "IN_PROGRESS", None)]
    finished, missing, waiting = match_spans([(T0, T0 + 5020), (T0 + 60_000, T0 + 70_000), (T0 + 90_000, T0 + 95_000)], jobs)
    assert finished == {(T0, T0 + 5020): "hello"}
    assert missing == [(T0 + 90_000, T0 + 95_000)]
    assert waiting == 1


def test_build_pcm_fills_lost_frames_with_silence():
    one = b"\x01" * FRAME_BYTES
    pcm = build_pcm([(T0 + 60, one), (T0, one)])  # out of order, two frames lost between
    assert pcm == one + bytes(2 * FRAME_BYTES) + one


def test_split_pcm_keeps_each_request_under_300_seconds():
    pieces = split_pcm(bytes(MAX_REQUEST_BYTES + FRAME_BYTES))
    assert [len(p) for p in pieces] == [MAX_REQUEST_BYTES, FRAME_BYTES]


@pytest.mark.parametrize("device", [1, 2, 3])
def test_practice_day_stream_hints_match_the_days_conversations(device):
    raw = REPO / "raw" / f"device-{device}.bin"
    if not raw.exists():
        pytest.skip("run: docker compose run --rm emulator --out /raw")
    data = raw.read_bytes()
    parser, headers, tracker = FrameParser(), HeaderCheck(), ConversationTracker()
    hints, seen, audio_times = [], set(), []

    for i in range(0, len(data), 64 * 1024):
        for parsed in parser.feed(data[i:i + 64 * 1024]):
            for frame in headers.check(parsed):
                if not frame.crc_ok:
                    continue
                ended = tracker.add(frame.device_id, frame.timestamp_ms, frame.type == AUDIO)
                if ended:
                    hints.append(job(*ended))
                identity = (frame.boot_id, frame.type, frame.seq)
                if frame.type == AUDIO and identity not in seen:
                    audio_times.append(frame.timestamp_ms)
                seen.add(identity)

    # every conversation was already found while streaming, with matching times
    finished, missing, _ = match_spans(conversation_spans(audio_times), hints)
    assert len(finished) == 9 and missing == []

### EOF
