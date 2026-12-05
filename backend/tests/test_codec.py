# test_codec.py
#
# Tests for the Kafka codec: every event survives the trip to bytes and back,
# and bad bytes give an error instead of a crash.
# Run using: python -m pytest  (from backend/)
##

from datetime import date

import pytest

from app.rules.frames import AUDIO, Frame
from app.shared.codec import decode, encode, key_of
from app.shared.events import (CONVERSATION_CLOSED, DAY_CLOSED, FRAMES, TRANSCRIPT_READY,
                               ConversationClosed, DayClosed, TranscriptReady)

DAY = date(2026, 3, 14)


@pytest.mark.parametrize("topic, event", [
    (FRAMES, Frame(2, AUDIO, 3, 1, 65535, 1773446400000, b"\x01\x02" * 320, True)),
    (FRAMES, Frame(1, AUDIO, 3, 1, 7, 1773446400000, b"", False)),
    (CONVERSATION_CLOSED, ConversationClosed(3, DAY, 1773446400000, 1773446467120)),
    (TRANSCRIPT_READY, TranscriptReady(3, DAY)),
    (DAY_CLOSED, DayClosed(3, DAY, 21736)),
])
def test_round_trip(topic, event):
    error, decoded = decode(topic, encode(event))
    assert error is None
    assert decoded == event


def test_key_is_the_device():
    assert key_of(DayClosed(3, DAY, 1)) == b"3"


def test_bad_bytes_give_an_error():
    error, event = decode(DAY_CLOSED, b"\xff\xff\xff")
    assert error and event is None


def test_unknown_topic_gives_an_error():
    error, event = decode("nope", b"")
    assert error and event is None

### EOF
