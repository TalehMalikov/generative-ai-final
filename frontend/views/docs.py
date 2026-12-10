# docs.py
#
# The documentation page: the repository's own write-ups, one tab each.
##

import streamlit as st

from views import style
from views.content import column, show_markdown

TABS = {"Overview": "README.md", "Design": "DESIGN.md", "Kafka": "KAFKA.md", "AI layer": "AI.md"}


def show():
    """
    The page: README, DESIGN, KAFKA and AI, as they are in the repository.
    """
    with column():
        style.page_title("Documentation", "The repository's own write-ups: the backend, its Kafka services, and the AI layer.")
        for tab, name in zip(st.tabs(list(TABS)), TABS.values()):
            with tab:
                show_markdown(name)

### EOF
