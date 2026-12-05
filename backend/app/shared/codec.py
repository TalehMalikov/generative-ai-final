# codec.py
#
# Turns events into protobuf bytes for Kafka and back (backend/proto/events.proto).
# The modules keep using the dataclasses in events.py; only Kafka sees the bytes.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Protocol Buffers, Python generated code: https://protobuf.dev/reference/python/python-generated/
# [1] Kafka message keys and partitions: https://kafka.apache.org/documentation/#intro_concepts_and_terms

from datetime import date

from google.protobuf.message import DecodeError

from ..rules.frames import Frame
from . import events_pb2
from .events import (CONVERSATION_CLOSED, DAY_CLOSED, FRAMES, TRANSCRIPT_READY,
                     ConversationClosed, DayClosed, TranscriptReady)


def encode(event):
    """
    Helper method for turning one event into the bytes sent to Kafka.

    :param event: Frame, ConversationClosed, TranscriptReady or DayClosed
    :return: Protobuf bytes
    """
    # [0]
    if isinstance(event, Frame):
        message = events_pb2.Frame(
            version=event.version, type=event.type, device_id=event.device_id, boot_id=event.boot_id,
            seq=event.seq, timestamp_ms=event.timestamp_ms, payload=event.payload, crc_ok=event.crc_ok)
    elif isinstance(event, ConversationClosed):
        message = events_pb2.ConversationClosed(
            device_id=event.device_id, day=event.day.isoformat(), start_ms=event.start_ms, end_ms=event.end_ms)
    elif isinstance(event, TranscriptReady):
        message = events_pb2.TranscriptReady(device_id=event.device_id, day=event.day.isoformat())
    elif isinstance(event, DayClosed):
        message = events_pb2.DayClosed(device_id=event.device_id, day=event.day.isoformat(), version=event.version)
    else:
        raise TypeError(f"not an event: {type(event).__name__}")
    return message.SerializeToString()


def decode(topic, data):
    """
    Helper method for turning bytes read from a Kafka topic back into its event.

    :param topic: Topic the bytes came from, e.g. events.FRAMES
    :param data: Protobuf bytes
    :return: Either error message in case of failure or None, and the event
    """
    try:
        if topic == FRAMES:
            m = events_pb2.Frame.FromString(data)
            return None, Frame(m.version, m.type, m.device_id, m.boot_id, m.seq, m.timestamp_ms, m.payload, m.crc_ok)
        if topic == CONVERSATION_CLOSED:
            m = events_pb2.ConversationClosed.FromString(data)
            return None, ConversationClosed(m.device_id, date.fromisoformat(m.day), m.start_ms, m.end_ms)
        if topic == TRANSCRIPT_READY:
            m = events_pb2.TranscriptReady.FromString(data)
            return None, TranscriptReady(m.device_id, date.fromisoformat(m.day))
        if topic == DAY_CLOSED:
            m = events_pb2.DayClosed.FromString(data)
            return None, DayClosed(m.device_id, date.fromisoformat(m.day), m.version)
        return f"unknown topic: {topic}", None
    except (DecodeError, ValueError) as e:
        return f"bad {topic} message: {e}", None


def key_of(event):
    """
    Helper method for the Kafka key of an event: its device, so one device's events
    always go to the same partition and stay in order.

    :param event: Any event
    :return: Key bytes
    """
    # [1]
    return str(event.device_id).encode()

### EOF
