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
HEIGHT = 690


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
    The page: the simulation.
    """
    style.page_title("Live", "How a wearer's day travels from the wearable to the assistant. A real (synthetic) day, replayed.")
    error, html = load_simulation()
    if error:
        st.error(error)
        return
    # [0] runs in its own iframe, with its own scripts
    components.html(html, height=HEIGHT)

### EOF
