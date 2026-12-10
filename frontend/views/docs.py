# docs.py
#
# The documentation page: the repository's own write-ups, one tab each.
##

import streamlit as st

from views.content import column, show_markdown

TABS = {"Overview": "README.md", "Design": "DESIGN.md", "Kafka": "KAFKA.md", "AI layer": "AI.md"}


def show():
    """
    The page: README, DESIGN, KAFKA and AI, as they are in the repository.
    """
    with column():
        st.title("Documentation")
        st.caption("The same documents as in the repository. DESIGN describes the first version, "
                   "one program; KAFKA how it was split into services; AI the assistant on top.")
        for tab, name in zip(st.tabs(list(TABS)), TABS.values()):
            with tab:
                show_markdown(name)

### EOF
