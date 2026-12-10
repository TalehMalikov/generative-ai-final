# engineering.py
#
# The engineering page: the hard problems behind the simple picture, each with what was
# done, where the code is, and what proves it works. The full write-ups are at the bottom.
##

import streamlit as st

from views import style
from views.content import show_markdown

SECTIONS = {
    "1 · The stream from the phone is messy": [
        ("Bytes arrive broken", "Junk between frames, a wrong checksum, a frame cut off by a disconnect. The parser "
         "skips to the next frame marker, drops a frame whose CRC-32 fails, and counts it.",
         "backend/app/rules/frames.py", "52 corrupt frames found and counted on the practice day"),
        ("Frames arrive twice, late, or never", "After a reconnect the phone sends recent frames again, out of order. "
         "A frame's identity (device, boot, type, sequence number) decides what is a duplicate, never arrival order; "
         "lost frames are reported as gaps.",
         "backend/app/rules/repair.py", "97 resent frames dropped, 28 gaps reported, validator 151/151"),
        ("Devices reboot, counters wrap", "A reboot starts the sequence number and the step count from 0; the sequence "
         "number also wraps from 65535 to 0. Both are unwrapped, and each boot's steps are added up.",
         "backend/app/rules/repair.py · rules/report.py", "step totals match the validator for all 3 wearers"),
        ("Old firmware, empty readings", "Firmware v1 sends no temperature; heart rate 255 means no reading. They are "
         "left out of the averages instead of being counted as numbers.",
         "backend/app/rules/report.py", "unit tests"),
    ],
    "2 · It keeps working when parts crash": [
        ("Many copies, but one device stays in order", "Kafka splits frames by device, so one device's frames always "
         "land in the same partition and are read by one Processor, in order.",
         "backend/app/shared/kafka.py", "3 Processors share the work"),
        ("A Processor dies in the middle of a batch", "Where each partition was read up to (its offset) is saved in "
         "Postgres in the same transaction as the frames. A copy that lost its partition can't save a batch again: "
         "the save checks the offset first (an offset fence).",
         "backend/app/modules/processor.py · shared/store.py", "crash test: one Processor killed, still 151/151 and 27/27"),
        ("All Processors die at once", "The phones keep streaming into Kafka while they are down. After the restart "
         "they read on from the saved offsets.",
         "scripts/crash-test.sh processor", "Kafka and Postgres ended equal at 250,234 frames"),
        ("A transcription worker dies holding jobs", "A worker claims a job and renews the claim every 10 s. The "
         "Scheduler hands back a job not renewed for 60 s. A result is saved only if the job's attempt number is still "
         "the worker's own, so a late worker can't overwrite a newer result.",
         "backend/app/modules/transcription.py · modules/scheduler.py", "crash test: both jobs redone as attempt 2"),
    ],
    "3 · Voice becomes text": [
        ("When has a conversation ended?", "Any frame more than 5 s after the last audio closes it, while the stream is "
         "still coming in. Lost audio is filled with silence; anything over 300 s is split.",
         "backend/app/rules/conversations.py · rules/audio.py", "27 of 27 conversations, word error rate 0.058 or less (limit 0.25)"),
    ],
    "4 · The assistant can be checked": [
        ("One wearer can't see another's conversations", "The device filter is in the SQL query, not in the prompt, so "
         "no wording of a question can widen it.",
         "backend/app/shared/vectors.py", "cross-device questions answered \"couldn't find that\" in every run"),
        ("Answers show where they came from", "Every answer cites its excerpts. Code checks that each citation exists and "
         "each quote is word for word; a second model call checks the meaning; a failed answer is rewritten once or labeled.",
         "backend/app/rules/verify.py · modules/assistant.py", "evaluation: 48/48 with GPT-5.5; found a wrong answer that still passed"),
        ("Private data stays private", "Phone numbers and emails are removed before display, the question's text is never "
         "logged, and OpenAI is told not to keep a copy.",
         "backend/app/rules/redact.py · shared/llm.py", "unit tests"),
    ],
}

HOW_TO_SEE = """
- **Docker Desktop → Containers → `wearable`**: all 16 services, each its own container. Click one to see its log.
- **A terminal:** `docker compose ps` lists them; `docker compose logs -f processor` follows the Processors.
- **Break it on purpose:** `bash scripts/crash-test.sh processor 2` kills one Processor in the middle of the day,
  then checks every number is still right.
- **Every test:** `bash scripts/test.sh` runs 102 unit tests, then the whole day from an empty database.
"""

WRITEUPS = {"README": "README.md", "Design": "DESIGN.md", "Kafka": "KAFKA.md", "AI": "AI.md"}


def show():
    """
    The page: the problems, how to see it running, the full write-ups.
    """
    _, page, _ = st.columns([1, 6, 1])
    with page:
        style.page_title("Engineering", "What makes the simple picture work: each problem, what was done, where the code is, and the proof.")
        for title, items in SECTIONS.items():
            st.subheader(title)
            style.problems(items)
        st.subheader("See it running")
        st.markdown(HOW_TO_SEE)
        st.subheader("The full write-ups")
        for tab, name in zip(st.tabs(list(WRITEUPS)), WRITEUPS.values()):
            with tab:
                show_markdown(name)

### EOF
