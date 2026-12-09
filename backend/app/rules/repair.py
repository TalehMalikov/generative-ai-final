# repair.py
#
# Gives every frame its identity (CONTRACT.md): (device, boot, type, seq),
# with seq unwrapped so it keeps counting past 65535 instead of going back to 0.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, Counting rules: identity is (device_id, boot_id, type, seq), seq unwrapped
# [1] docs/challenge/SPEC.md, seq: per device, per boot and per type; wraps from 65535 to 0

SEQ_RANGE = 65536


def unwrap_seq(seq, last):
    """
    Helper method for unwrapping a 16-bit seq, given the last unwrapped seq of the same stream.
    It picks the value closest to the last one, so 65535 → 0 becomes 65535 → 65536, and a
    frame arriving slightly out of order still lands just before the last one.

    :param seq: The frame's seq as sent, 0 to 65535
    :param last: The last unwrapped seq of this device, boot and type, or None for the first frame
    :return: The unwrapped seq
    """
    if last is None:
        return seq
    # [1] step from last to seq, folded into -32768 .. 32767
    step = (seq - last + SEQ_RANGE // 2) % SEQ_RANGE - SEQ_RANGE // 2
    return last + step


class SeqUnwrapper:
    """
    Remembers the last unwrapped seq of every (device, boot, type), so each new
    frame can be unwrapped against its own stream.
    """

    def __init__(self):
        self.last = {}

    def unwrap(self, frame):
        """
        Helper method for unwrapping one frame's seq and remembering it.

        :param frame: A valid frame from the parser
        :return: The frame's identity: (device_id, boot_id, type, unwrapped seq)
        """
        # [0]
        stream = (frame.device_id, frame.boot_id, frame.type)
        seq = unwrap_seq(frame.seq, self.last.get(stream))
        # keep the furthest point reached, so one late frame does not pull the stream back
        self.last[stream] = max(seq, self.last.get(stream, seq))
        return stream + (seq,)

    def catch_up(self, saved):
        """
        Helper method for taking in the last seqs saved in Postgres, e.g. by another
        Processor that had these devices before, keeping whichever is further along.

        :param saved: Dict of (device_id, boot_id, type) to the highest saved unwrapped seq
        :return: None
        """
        for stream, seq in saved.items():
            self.last[stream] = max(seq, self.last.get(stream, seq))

### EOF
