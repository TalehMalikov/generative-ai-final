# audio.py
#
# Builds a conversation's audio for the transcriber from its saved frames:
# 16 kHz mono 16-bit PCM, with silence where frames were lost, so the timing stays right.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/SPEC.md, audio payload: 640 bytes = 320 samples, 20 ms
# [1] docs/challenge/TRANSCRIBER.md, POST /v1/transcribe: raw PCM, up to 300 seconds per request

FRAME_MS = 20
FRAME_BYTES = 640                                    # [0]
MAX_REQUEST_BYTES = 300 * 1000 // FRAME_MS * FRAME_BYTES  # [1] 300 s of audio


def build_pcm(frames):
    """
    Helper method for joining a conversation's frames into one recording.

    :param frames: (timestamp_ms, pcm) of the conversation's unique audio frames
    :return: PCM bytes, with 20 ms of silence for every lost frame
    """
    parts, last = [], None
    for ts, pcm in sorted(frames):
        if last is not None:
            lost = round((ts - last) / FRAME_MS) - 1
            parts.append(bytes(FRAME_BYTES * max(lost, 0)))
        parts.append(pcm)
        last = ts
    return b"".join(parts)


def split_pcm(pcm):
    """
    Helper method for splitting audio longer than one request allows, at frame boundaries.

    :param pcm: PCM bytes
    :return: List of PCM pieces, each at most 300 s
    """
    return [pcm[i:i + MAX_REQUEST_BYTES] for i in range(0, len(pcm), MAX_REQUEST_BYTES)]

### EOF
