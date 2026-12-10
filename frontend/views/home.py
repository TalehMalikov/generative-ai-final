# home.py
#
# The home page: one headline, one sentence, two buttons, the five steps.
##

import streamlit as st

from views import style

LINKS = {}                 # app.py fills in the pages the buttons open

HERO = """<div class="hero">
  <h1>Ask about your day,<br><span>see where the answer came from</span></h1>
  <p>A wearable hears your conversations. This turns them into text you can ask about.</p>
</div>"""

STEPS = [("⌚", "Wearable"), ("📱", "Phone"), ("🖥️", "Backend"), ("🗄️", "Database"), ("💬", "Assistant")]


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

### EOF
