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

from views import style

HERE = Path(__file__).resolve().parent.parent
PLACEHOLDER = "/*REPLAY*/null"
HEIGHT = 760

EXPLAINED = """
- **No wearable needed.** This is the practice day as the backend saw it: three synthetic wearers,
  07:00 to 23:00 UTC. Heart rates, steps, gap times, totals and transcripts are the real ones;
  only where in the day each bad frame appears is random.
- **Partitions follow the device, not the load.** Device 1 has partition 0; devices 2 and 3 share
  partition 2, so partition 1 is empty and Processor 2 waits.
- **Crash a processor.** Its partition's frames wait in Kafka, then Processor 2 takes them from
  the offsets saved in Postgres. Nothing is lost or saved twice.
- **After each conversation** it is closed, transcribed, split into chunks and embedded into
  pgvector, which is what the assistant searches.
- **Firmware v1** (the bike courier) sends no temperature, and step counts restart after a reboot.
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
    The page: the simulation, then what to look for.
    """
    style.page_title("Live architecture", "The practice day, replayed through every service: wearable → phone → backend → assistant.")
    error, html = load_simulation()
    if error:
        st.error(error)
        return
    # [0] runs in its own iframe, with its own scripts
    components.html(html, height=HEIGHT)
    with st.expander("What am I looking at?", icon=":material/help:"):
        st.markdown(EXPLAINED)

### EOF
