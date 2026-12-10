# home.py
#
# The home page: one line on what this is, two ways in, three steps, four numbers, the big picture.
##

import streamlit as st

from views import style
from views.content import CONTENT

LINKS = {}                 # app.py fills in the pages the buttons open

HERO = """<div class="hero">
  <div class="eyebrow">MPCS 57200 Generative AI · final project</div>
  <h1>From a wearable's raw bytes<br>to <span>answers you can check</span></h1>
  <p>A backend that repairs what wearables send and transcribes each conversation, and an
  assistant that answers questions about a wearer's day, citing the words it used.</p>
</div>"""

STEPS = [("1 · Collect", "Wearable → phone", "Voice in 20 ms frames while someone talks, and one sensor reading a second: heart rate, steps, temperature."),
         ("2 · Process", "Repair and save", "Bad and resent frames are dropped, every frame is saved once, each conversation is transcribed."),
         ("3 · Understand", "Ask, and check", "Search finds the right excerpts, GPT-5.5 answers citing them, and code checks the answer before you see it.")]

NUMBERS = [("Practice day", "3", "synthetic wearers, 16 hours"),
           ("Frames", "77,321", "audio frames repaired and saved"),
           ("Validator", "151/151", "report rows right · 27/27 transcripts"),
           ("Assistant", "48/48", "evaluation answers right (GPT-5.5)")]


def show():
    """
    The page.
    """
    st.html(HERO)
    left, right, _ = st.columns([1, 1, 3])
    if left.button("Watch it live", icon=":material/play_circle:", type="primary", width="stretch"):
        st.switch_page(LINKS["live"])
    if right.button("Ask the assistant", icon=":material/forum:", width="stretch"):
        st.switch_page(LINKS["ask"])
    st.write("")
    style.cards(STEPS)
    style.cards(NUMBERS)
    st.write("")
    st.subheader("The big picture")
    st.image(str(CONTENT / "architecture.png"), width="stretch")
    st.caption("Every box is its own container. The wearers and their conversations are synthetic; "
               "the system still treats them as private: one wearer's data per question, contact details removed, "
               "no question text in the logs.")

### EOF
