# content.py
#
# Reads the repository's documents that the image copies into content/ (README, AI, PAPER,
# diagrams, eval results, prompts) and draws markdown with its images.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] st.image: https://docs.streamlit.io/develop/api-reference/media/st.image

import os
import re
from pathlib import Path

import streamlit as st

CONTENT = Path(os.environ.get("CONTENT_DIR", Path(__file__).resolve().parent.parent / "content"))
IMAGE = re.compile(r"^[ \t]*!\[([^\]]*)\]\(([^)\s]+)\)[ \t]*$", re.M)
LOCAL_LINK = re.compile(r"\[([^\]]+)\]\((?!https?:|#)[^)]+\)")     # links to repo files go nowhere here


def read_text(name):
    """
    Helper method for reading one document from content/.

    :param name: Path inside content/, like "PAPER.md"
    :return: Either error message in case of failure or the text in case of success.
    """
    try:
        return None, (CONTENT / name).read_text(encoding="utf-8")
    except OSError as e:
        return f"{name} is not in this build: {e}", None


def show_markdown(name):
    """
    Helper method for drawing one markdown document from content/.

    :param name: Path inside content/
    :return: None
    """
    error, text = read_text(name)
    if error:
        st.error(error)
        return
    render_markdown(text)


def render_markdown(text):
    """
    Helper method for drawing markdown text, with its images drawn by st.image [0].

    :param text: The markdown
    :return: None
    """
    # split on image lines: text, alt, path, text, alt, path, ...
    parts = IMAGE.split(text)
    for i in range(0, len(parts), 3):
        if parts[i].strip():
            st.markdown(LOCAL_LINK.sub(r"**\1**", parts[i]))
        if i + 2 < len(parts):
            st.image(str(CONTENT / parts[i + 2]), width="stretch")


def column():
    """
    Helper method for a reading-width column in the middle of a wide page.

    :return: The middle column
    """
    return st.columns([1, 5, 1])[1]

### EOF
