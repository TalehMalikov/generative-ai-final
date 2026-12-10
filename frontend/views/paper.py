# paper.py
#
# The paper page: PAPER.md, and a download of it.
##

import streamlit as st

from views.content import column, read_text, show_markdown


def show():
    """
    The page: the paper, as in the repository.
    """
    with column():
        error, text = read_text("PAPER.md")
        if text:
            st.download_button("Download PAPER.md", text, file_name="PAPER.md", mime="text/markdown")
        show_markdown("PAPER.md")

### EOF
