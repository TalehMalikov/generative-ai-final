# app.py
#
# The website: the project at a glance, the live architecture, the assistant, the
# documentation, how AI was used, and the paper. Each page is in views/.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Multipage apps with st.navigation: https://docs.streamlit.io/develop/api-reference/navigation/st.navigation

import hmac
import os

import streamlit as st

from views import ai_usage, ask, engineering, home, live, paper, style

UI_PASSWORD = os.environ.get("UI_PASSWORD", "")      # set it whenever the site is reachable from outside


def check_password():
    """
    Helper method for the password gate, when UI_PASSWORD is set.

    :return: True once the right password was entered
    """
    if not UI_PASSWORD or st.session_state.get("signed_in"):
        return True
    st.title("Wearable platform")
    password = st.text_input("Password", type="password")
    if password and hmac.compare_digest(password, UI_PASSWORD):
        st.session_state.signed_in = True
        st.rerun()
    elif password:
        st.error("Wrong password")
    return False


def main():
    """
    Main entry point: the password gate, then the pages in a bar at the top.
    """
    st.set_page_config(page_title="Wearable platform", page_icon=":material/watch:", layout="wide")
    style.apply()
    if not check_password():
        return
    # [0] url_path is set because every page function is called show
    pages = {"home": st.Page(home.show, title="Home", icon=":material/home:", url_path="home", default=True),
             "live": st.Page(live.show, title="Live", icon=":material/sensors:", url_path="live"),
             "ask": st.Page(ask.show, title="Ask", icon=":material/forum:", url_path="ask"),
             "engineering": st.Page(engineering.show, title="Engineering", icon=":material/construction:", url_path="engineering"),
             "ai": st.Page(ai_usage.show, title="AI usage", icon=":material/smart_toy:", url_path="ai-usage"),
             "paper": st.Page(paper.show, title="Paper", icon=":material/description:", url_path="paper")}
    home.LINKS.update(pages)
    st.navigation(list(pages.values()), position="top").run()


if __name__ == "__main__":
    main()

### EOF
