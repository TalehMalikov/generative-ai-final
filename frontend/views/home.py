# home.py
#
# The home page: what this is in one sentence, the five steps in plain words, two ways in.
##

import streamlit as st

from views import style
from views.content import CONTENT

LINKS = {}                 # app.py fills in the pages the buttons open

HERO = """<div class="hero">
  <div class="eyebrow">MPCS 57200 Generative AI · final project</div>
  <h1>Ask about your day,<br><span>see where the answer came from</span></h1>
  <p>A wearable hears your conversations. This turns them into text you can ask questions
  about, and every answer shows the words it came from.</p>
</div>"""

STEPS = [("⌚", "Wearable", "records voice, plus heart rate, steps, movement and temperature"),
         ("📱", "Phone", "passes it on"),
         ("🖥️", "Backend", "fixes what broke on the way, saves it"),
         ("🗄️", "Database", "keeps each conversation as text"),
         ("💬", "Assistant", "answers questions, and shows its source")]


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
    style.flow(STEPS)
    st.write("")
    st.subheader("Where each part lives")
    st.image(str(CONTENT / "architecture.png"), width="stretch")

### EOF
