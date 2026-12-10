# live.py
#
# The live architecture page: the practice day replayed through the services in the browser.
# simulation.html draws it; replay.json is the day's real data, read from Postgres by
# scripts/build-replay.py.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Custom HTML in an iframe: https://docs.streamlit.io/develop/api-reference/custom-components/st.components.v1.html

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

HERE = Path(__file__).resolve().parent.parent
PLACEHOLDER = "/*REPLAY*/null"
HEIGHT = 800

EXPLAINED = """
**What you are watching.** There is no real wearable here. This is the practice day (three synthetic
wearers, 07:00 to 23:00 UTC on 2026-03-14) as the backend saw it, played back at up to 30 minutes
a second. Every total, heart rate, step count, gap time and transcript is the real one from that
run; where in the day each corrupt or resent frame appears is drawn at random.

| Colour | What it is | Where it ends |
|---|---|---|
| 🔵 sensors | one frame a second: heart rate, steps, accelerometer, temperature | Postgres |
| 🟠 audio | 640 bytes per 20 ms, only while someone is talking | Postgres |
| 🔴 corrupt | the CRC-32 does not match the bytes | dropped by Ingest |
| 🟣 resent | the phone sent a frame again after a reconnect | dropped by the Processor: already saved |
| 🟢 event | conversation closed, transcript ready, chunks indexed | Transcription, Indexer, Summary |
| 🟡 day closed | every device has been quiet; the day's report is built | Summary, then the API |

**Things to notice.** Device 1 has partition 0 to itself; devices 2 and 3 share partition 2, so
partition 1 is empty and Processor 2 sits idle (Kafka assigns partitions by key, not by load).
*Crash processor 3* stops it: partition 2's frames wait in Kafka, move to Processor 2 from the
offsets saved in Postgres, and nothing is lost or saved twice. Device 2 runs firmware v1, which
sends no temperature. Step counts are counted since boot, so a reboot starts them from 0 again;
the panel adds them up.
"""


@st.cache_data
def load_simulation():
    """
    Helper method for building the page: simulation.html with the day's data filled in.

    :return: Either error message in case of failure or the HTML in case of success.
    """
    try:
        html = (HERE / "simulation.html").read_text(encoding="utf-8")
        replay = (HERE / "replay.json").read_text(encoding="utf-8")
    except OSError as e:
        return f"the simulation is not in this build: {e}", None
    return None, html.replace(PLACEHOLDER, replay)


def show():
    """
    The page: the simulation, then what it shows.
    """
    st.title("Live architecture")
    st.caption("From the wearable to the phone, the backend and the assistant: the practice day, replayed.")
    error, html = load_simulation()
    if error:
        st.error(error)
        return
    # [0] runs in its own iframe, with its own scripts
    components.html(html, height=HEIGHT)
    st.markdown(EXPLAINED)

### EOF
