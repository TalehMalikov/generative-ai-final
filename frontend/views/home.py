# home.py
#
# The home page: what the platform is, the big picture, and what each page shows.
##

import streamlit as st

from views.content import CONTENT, column

NUMBERS = [("Wearers", "3", "synthetic, one practice day"),
           ("Audio frames", "77,321", "repaired, ordered, saved"),
           ("Conversations", "27", "transcribed and indexed"),
           ("Validator", "151/151", "report rows right, 27/27 transcripts"),
           ("Assistant", "48/48", "eval answers right, gpt-5.5")]

PAGES = """
| Page | What is there |
|---|---|
| **Live architecture** | the practice day replayed through every service, in the browser: frames, repairs, a processor crash, transcripts, reports |
| **Ask** | the assistant: ask about one wearer's day; each answer cites the excerpts it used and shows whether it passed the checks |
| **Documentation** | how the backend, the Kafka services and the AI layer work |
| **AI usage** | which AI did what: Claude Code built it with me, GPT-5.5 runs inside it, Codex reviewed it; every prompt and every eval run |
| **Paper** | the project write-up: course ideas used, responsible AI, what the model does behind the search, what failed |
"""

DATA = """
**About the data.** A wearable records the voice of everyone nearby, and its sensors are health
data: heart rate, steps, movement, skin temperature. The three wearers here are synthetic (a nurse,
a bike courier and a gardener, made up for a backend challenge), so nobody real was recorded.
The assistant still treats the data as if it were real: one device's data per question, the
device filter in the database query, contact details removed, no question text in the logs.
"""


def show():
    """
    The page: a short introduction, the numbers, the big picture, the pages.
    """
    with column():
        st.title("Wearable platform")
        st.markdown("Phones stream raw bytes from wearables. The backend repairs the streams, saves "
                    "the frames, transcribes each conversation and builds a daily report per wearer. "
                    "On top, an assistant answers questions about a wearer's day and shows the "
                    "transcript excerpts it used, checked before they are shown.")
    for col, (label, value, help_text) in zip(st.columns(len(NUMBERS)), NUMBERS):
        col.metric(label, value, help=help_text, border=True)
    st.image(str(CONTENT / "architecture.png"),
             caption="Collect, process, understand: every box is its own container")
    with column():
        st.markdown(PAGES)
        st.info(DATA)

### EOF
