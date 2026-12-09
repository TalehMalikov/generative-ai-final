# conversations.py
#
# Where conversations start and end (CONTRACT.md), both while the stream is
# still arriving (ConversationTracker, its state saved with the frames) and from a
# whole day's frames (conversation_spans), and how the two are matched up.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, conversations: a new one starts after more than 5000 ms of silence
# [1] docs/challenge/TOOLS.md, conversations: start and end are checked within 1 second

FRAME_MS = 20
SILENCE_MS = 5000
MATCH_TOLERANCE_MS = 1000


def conversation_spans(timestamps):
    """
    Helper method for splitting audio frame times into conversations.

    :param timestamps: Times of a day's unique audio frames, in any order
    :return: List of (start_ms, end_ms); a conversation ends 20 ms after its last frame
    """
    # [0]
    spans = []
    for ts in sorted(timestamps):
        if spans and ts - spans[-1][1] <= SILENCE_MS:
            spans[-1][1] = ts
        else:
            spans.append([ts, ts])
    return [(start, last + FRAME_MS) for start, last in spans]


class ConversationTracker:
    """
    Follows each device's stream as frames arrive and tells when a conversation has ended:
    once any frame (sensor frames come every second) is more than 5 s past its last audio.
    A late frame from a conversation already closed is ignored.
    """

    def __init__(self):
        self.open = {}    # device_id -> [start_ms, last_audio_ms]
        self.ended = {}   # device_id -> last audio time of the last closed conversation

    def add(self, device_id, timestamp_ms, is_audio):
        """
        Helper method for following one valid frame.

        :param device_id: Device ID
        :param timestamp_ms: The frame's time
        :param is_audio: True for an audio frame
        :return: (start_ms, end_ms) of a conversation that just ended, or None
        """
        closed = None
        span = self.open.get(device_id)
        if span and timestamp_ms - span[1] > SILENCE_MS:
            closed = (span[0], span[1] + FRAME_MS)
            self.ended[device_id] = span[1]
            del self.open[device_id]
            span = None

        if is_audio and timestamp_ms > self.ended.get(device_id, float("-inf")):
            if span is None:
                self.open[device_id] = [timestamp_ms, timestamp_ms]
            elif timestamp_ms > span[1]:
                span[1] = timestamp_ms
        return closed

    def state_of(self, device_ids):
        """
        Helper method for where some devices' conversations stand, to save with their frames.

        :param device_ids: Devices whose frames were just followed
        :return: List of (device_id, open start_ms, open last audio ms, last audio ms of the last
                 closed conversation), None where there is none
        """
        return [(device_id, *self.open.get(device_id, (None, None)), self.ended.get(device_id))
                for device_id in sorted(device_ids)]

    def restore(self, saved):
        """
        Helper method for going back to the saved state, e.g. when this Processor is handed
        devices another one was following. Replaces everything: reading goes on from the
        saved offsets, so anything followed past them is followed again.

        :param saved: List of (device_id, open start_ms, open last audio ms, last closed audio ms)
        :return: None
        """
        self.open = {d: [start, last] for d, start, last, _ in saved if start is not None}
        self.ended = {d: closed for d, _, _, closed in saved if closed is not None}


def match_spans(spans, rows):
    """
    Helper method for matching a day's conversations with the transcription jobs already
    saved. Times may differ slightly (a frame that arrived late), so a job matches when its
    start and end are both within 1 s [1].

    :param spans: (start_ms, end_ms) of the day's conversations
    :param rows: Saved jobs, each with start_ms, end_ms, status and transcript
    :return: (finished: dict of span to transcript or None, missing: spans without a job,
              waiting: number of jobs not finished yet)
    """
    finished, missing, waiting = {}, [], 0
    for span in spans:
        row = next((r for r in rows if abs(r["start_ms"] - span[0]) <= MATCH_TOLERANCE_MS
                    and abs(r["end_ms"] - span[1]) <= MATCH_TOLERANCE_MS), None)
        if row is None:
            missing.append(span)
        elif row["status"] in ("DONE", "FAILED"):
            finished[span] = row["transcript"]
        else:
            waiting += 1
    return finished, missing, waiting

### EOF
