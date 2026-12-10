# content.py
#
# Reads the repository's documents that the image copies into content/ (README, DESIGN,
# KAFKA, AI, PAPER, diagrams, eval results, prompts) and draws markdown with its images.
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


def show_markdown(name, wide_images=False):
    """
    Helper method for drawing a markdown document, with its images drawn by st.image.

    :param name: Path inside content/
    :param wide_images: Text at reading width and images across the whole page
    :return: None
    """
    error, text = read_text(name)
    if error:
        st.error(error)
        return
    # [0] split on image lines: text, alt, path, text, alt, path, ...
    parts = IMAGE.split(text)
    for i in range(0, len(parts), 3):
        if parts[i].strip():
            (column() if wide_images else st.container()).markdown(LOCAL_LINK.sub(r"**\1**", parts[i]))
        if i + 2 < len(parts):
            st.image(str(CONTENT / parts[i + 2]), caption=parts[i + 1])


def column():
    """
    Helper method for a reading-width column in the middle of a wide page.

    :return: The middle column
    """
    return st.columns([1, 5, 1])[1]

### EOF
