# paper.py
#
# The paper page: PAPER.md as a menu of section tiles, one section shown at a time, with a
# download of the whole paper.
##

import streamlit as st

from views import style
from views.content import column, read_text, render_markdown

# section number: (icon, short name for its tile)
TILES = {"1": ("💡", "The idea"), "2": ("📦", "The data"), "3": ("🖥️", "The backend"),
         "4": ("🔍", "How an answer is made"), "5": ("🌐", "Website and running it"),
         "6": ("📊", "Evaluation"), "7": ("🛡️", "Responsible AI"), "8": ("🎓", "What I took from the course"),
         "9": ("✨", "How AI was used"), "10": ("🙏", "Reflection and thanks"), "References": ("📚", "References")}


def sections(text):
    """
    Helper method for cutting the paper into its title part and its "## " sections.

    :param text: PAPER.md
    :return: (title part, list of (number, tile label, markdown))
    """
    head, *parts = text.split("\n## ")
    out = []
    for part in parts:
        heading = part.split("\n", 1)[0]
        number = heading.split(".", 1)[0] if heading[:1].isdigit() else heading
        icon, name = TILES.get(number, ("📄", heading))
        label = f"{icon}  {number}. {name}" if number.isdigit() else f"{icon}  {name}"
        out.append((number, label, "## " + part))
    return head, out


def pick(index):
    """
    Helper method for remembering which section is open.

    :param index: The section's place in the paper
    :return: None
    """
    st.session_state.paper_section = index


def menu(items, current):
    """
    Helper method for the tile menu: three tiles a row, the open one highlighted.

    :param items: The sections
    :param current: Index of the open section
    :return: None
    """
    with st.container(key="paper-menu"):
        for start in range(0, len(items), 3):
            cols = st.columns(3)
            for col, i in zip(cols, range(start, min(start + 3, len(items)))):
                col.button(items[i][1], key=f"section-{i}", width="stretch", on_click=pick, args=(i,),
                           type="primary" if i == current else "secondary")


def show():
    """
    The page: the tiles, the open section, and buttons to the sections before and after it.
    """
    error, text = read_text("PAPER.md")
    with column():
        if error:
            st.error(error)
            return
        style.page_title("Paper", note="Taleh Malikov · MPCS 57200 Generative AI · 2026-12-09")
        head, items = sections(text)
        current = min(st.session_state.get("paper_section", 0), len(items) - 1)
        menu(items, current)
        st.divider()
        if current == 0:
            render_markdown(head.replace("Taleh Malikov · MPCS 57200 Generative AI · final project · 2026-12-09", ""))
        render_markdown(items[current][2])
        st.divider()
        back, _, ahead = st.columns([2, 1, 2])
        if current > 0:
            back.button(f"← {items[current - 1][1]}", width="stretch", on_click=pick, args=(current - 1,))
        if current < len(items) - 1:
            ahead.button(f"{items[current + 1][1]} →", width="stretch", on_click=pick, args=(current + 1,))
        st.download_button("Download the whole paper (PAPER.md)", text, file_name="PAPER.md",
                           mime="text/markdown", icon=":material/download:")

### EOF
