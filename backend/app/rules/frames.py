# frames.py
#
# Turns one connection's byte stream into frames (SPEC.md): finds where each
# frame starts, checks its header and CRC, and decodes sensor payloads.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/SPEC.md, Frame format: 20-byte header, payload, CRC-32 over header and payload
# [1] docs/challenge/CONTRACT.md, corrupt_dropped: header intact, CRC wrong; cut-off frames and junk not counted
# [2] struct format strings: https://docs.python.org/3/library/struct.html#format-characters
# [3] zlib.crc32: https://docs.python.org/3/library/zlib.html#zlib.crc32

import struct
import zlib
from dataclasses import dataclass

# [0], [2]
MAGIC = b"\x5a\xa5"
HEADER = struct.Struct("<HBBHBBHQH")  # magic, version, type, device_id, boot_id, flags, seq, timestamp_ms, payload_len
CRC = struct.Struct("<I")
AUDIO = 0x01
SENSOR = 0x02
PAYLOAD_LEN = {(1, AUDIO): 640, (2, AUDIO): 640, (1, SENSOR): 9, (2, SENSOR): 11}

SENSOR_V1 = struct.Struct("<BHhhh")   # heart_rate, steps, accel x, y, z
SENSOR_V2 = struct.Struct("<BHhhhh")  # the same, plus temperature
NO_HEART_RATE = 255
NO_TEMPERATURE = -32768
MAX_HEADER_SKEW_MS = 60_000  # a corrupt frame further than this from its neighbours has a damaged header

# What read_frame found at a position in the buffer
NEED_MORE = "need_more"      # a frame may start here, but not all of it has arrived
NOT_A_FRAME = "not_a_frame"  # junk, or a "5A A5" that is not a real header
VALID = "valid"
CORRUPT = "corrupt"
CUT_OFF = "cut_off"          # the start of a frame, followed by another frame's bytes


@dataclass(frozen=True, slots=True)
class Frame:
    version: int
    type: int
    device_id: int
    boot_id: int
    seq: int
    timestamp_ms: int
    payload: bytes
    crc_ok: bool


@dataclass(frozen=True, slots=True)
class SensorReading:
    heart_rate: int | None
    steps: int
    accel_mg: tuple
    temperature_c: float | None


class FrameParser:
    """
    Parses one connection's bytes. Feed it chunks as they arrive; a frame split
    across two chunks is kept until the rest of it comes.
    """

    def __init__(self):
        self.buffer = bytearray()
        self.junk_bytes = 0
        self.cut_off_bytes = 0

    def feed(self, chunk):
        """
        Helper method for adding newly received bytes and taking out every complete frame.

        :param chunk: Bytes just read from the connection
        :return: List of frames found, valid and corrupt
        """
        self.buffer += chunk
        frames = []
        pos = 0
        while True:
            # find where the next frame could start
            start = self.buffer.find(MAGIC, pos)
            if start < 0:
                # keep a trailing 0x5A: it may be the first half of the next magic
                keep = 1 if self.buffer.endswith(MAGIC[:1]) else 0
                self.junk_bytes += len(self.buffer) - pos - keep
                pos = len(self.buffer) - keep
                break
            self.junk_bytes += start - pos
            pos = start

            status, frame, size = read_frame(self.buffer, pos)
            if status == NEED_MORE:
                break
            if status == NOT_A_FRAME:
                self.junk_bytes += 1
                pos += 1
                continue
            if status == CUT_OFF:
                self.cut_off_bytes += size
            else:
                frames.append(frame)
            pos += size

        del self.buffer[:pos]
        return frames

    def leftover_bytes(self):
        """
        Helper method for reading how many bytes are still waiting for the rest of a frame.
        When the connection closes, these are a frame cut off by the disconnect.

        :return: Number of bytes in the buffer
        """
        return len(self.buffer)


class HeaderCheck:
    """
    Decides, per connection, whether a corrupt frame's header is intact. Only those count as
    corrupt_dropped [1]; the rest are damage that also hit the header. One connection carries
    one device in time order, so an intact header matches its valid neighbours' device and time.
    """

    def __init__(self):
        self.reference = None   # the last valid frame on this connection
        self.pending = []       # corrupt frames seen before any valid frame
        self.rejected = 0

    def check(self, frame):
        """
        Helper method for passing a frame through the check.

        :param frame: A frame from the parser, valid or corrupt
        :return: List of frames to pass on, in order (empty while a corrupt frame waits)
        """
        if frame.crc_ok:
            self.reference = frame
            waiting, self.pending = self.pending, []
            return [c for c in waiting if self.keep(c)] + [frame]
        if self.reference is None:
            self.pending.append(frame)
            return []
        return [frame] if self.keep(frame) else []

    def keep(self, corrupt):
        """
        Helper method for comparing a corrupt frame's header with the last valid frame.

        :param corrupt: A corrupt frame
        :return: True if its device and time match, so its header is intact
        """
        intact = (corrupt.device_id == self.reference.device_id
                  and abs(corrupt.timestamp_ms - self.reference.timestamp_ms) <= MAX_HEADER_SKEW_MS)
        self.rejected += not intact
        return intact


def read_frame(buffer, pos):
    """
    Helper method for reading the frame that may start at pos.

    :param buffer: Received bytes
    :param pos: Position of a "5A A5" in the buffer
    :return: (status, frame or None, bytes to skip)
    """
    header = read_header(buffer, pos)
    if header is None:
        return (NEED_MORE if len(buffer) - pos < HEADER.size else NOT_A_FRAME), None, 0

    size = HEADER.size + header[8] + CRC.size
    if len(buffer) - pos < size:
        return NEED_MORE, None, 0

    if crc_matches(buffer, pos, size):
        return VALID, build_frame(buffer, pos, header, crc_ok=True), size

    # [1] a full valid frame starting inside means this one was cut off, not corrupted
    inner = find_valid_frame(buffer, pos + 1, pos + size)
    if inner == NEED_MORE:
        return NEED_MORE, None, 0
    if inner is not None:
        return CUT_OFF, None, inner - pos
    return CORRUPT, build_frame(buffer, pos, header, crc_ok=False), size


def read_header(buffer, pos):
    """
    Helper method for reading and sanity-checking a frame header.
    A real header has version 1 or 2, type audio or sensor, flags 0, and the
    payload length that type has; a "5A A5" found by chance almost never does.

    :param buffer: Received bytes
    :param pos: Position of a "5A A5" in the buffer
    :return: Header fields if the header is sane, otherwise None
    """
    if len(buffer) - pos < HEADER.size:
        return None
    header = HEADER.unpack_from(buffer, pos)
    _, version, ftype, _, _, flags, _, _, payload_len = header
    if flags != 0 or PAYLOAD_LEN.get((version, ftype)) != payload_len:
        return None
    return header


def crc_matches(buffer, pos, size):
    """
    Helper method for checking a frame's CRC-32 against the one stored at its end.

    :param buffer: Received bytes
    :param pos: Where the frame starts
    :param size: Frame size, header to CRC
    :return: True if they match
    """
    end = pos + size - CRC.size
    # [3]
    return zlib.crc32(buffer[pos:end]) == CRC.unpack_from(buffer, end)[0]


def find_valid_frame(buffer, start, end):
    """
    Helper method for finding a complete, valid frame that starts between start and end.

    :param buffer: Received bytes
    :param start: First position to check
    :param end: Position to stop at
    :return: Its position, None if there is none, or NEED_MORE if one may still be arriving
    """
    pos = buffer.find(MAGIC, start, end)
    while pos >= 0:
        header = read_header(buffer, pos)
        if header is not None:
            size = HEADER.size + header[8] + CRC.size
            if len(buffer) - pos < size:
                return NEED_MORE
            if crc_matches(buffer, pos, size):
                return pos
        pos = buffer.find(MAGIC, pos + 1, end)
    return None


def build_frame(buffer, pos, header, crc_ok):
    """
    Helper method for turning header fields and payload bytes into a Frame.

    :param buffer: Received bytes
    :param pos: Where the frame starts
    :param header: Header fields from read_header
    :param crc_ok: Whether the CRC matched
    :return: Frame
    """
    _, version, ftype, device_id, boot_id, _, seq, timestamp_ms, payload_len = header
    payload_start = pos + HEADER.size
    return Frame(version, ftype, device_id, boot_id, seq, timestamp_ms,
                 bytes(buffer[payload_start:payload_start + payload_len]), crc_ok)


def decode_sensor(frame):
    """
    Helper method for decoding a sensor frame's payload (SPEC.md, sensor payload).
    "No valid reading" values become None.

    :param frame: A valid sensor frame
    :return: SensorReading
    """
    if frame.version == 1:
        heart_rate, steps, ax, ay, az = SENSOR_V1.unpack(frame.payload)
        temperature = NO_TEMPERATURE
    else:
        heart_rate, steps, ax, ay, az, temperature = SENSOR_V2.unpack(frame.payload)

    return SensorReading(
        heart_rate=None if heart_rate == NO_HEART_RATE else heart_rate,
        steps=steps,
        accel_mg=(ax, ay, az),
        temperature_c=None if temperature == NO_TEMPERATURE else temperature / 100,
    )

### EOF
