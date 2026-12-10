# style.py
#
# The site's look beyond the theme in .streamlit/config.toml: spacing, the hero, the home
# page's steps and the page titles.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] st.html: https://docs.streamlit.io/develop/api-reference/text/st.html

import streamlit as st

CSS = """<style>
[data-testid="stMainBlockContainer"] { padding-top: 2.5rem; padding-bottom: 3rem; max-width: 1560px; }
h1, h2, h3 { letter-spacing: -0.02em; }
.hero { padding: 1.5rem 0 0.5rem; }
.hero h1 { font-size: 3.4rem; font-weight: 800; line-height: 1.08; margin: .5rem 0 1rem; padding: 0; }
.hero h1 span { background: linear-gradient(90deg, #4F46E5, #06B6D4); -webkit-background-clip: text; background-clip: text; color: transparent; }
.hero p { font-size: 1.35rem; color: #475569; max-width: 780px; line-height: 1.55; margin: 0; }
.flow { display: flex; align-items: stretch; gap: 10px; margin: 18px 0; }
.flow .step { flex: 1; border: 1px solid #E2E8F0; border-radius: 16px; padding: 20px 16px; text-align: center; background: #fff; }
.flow .step .icon { font-size: 44px; }
.flow .step h3 { font-size: 1.4rem; margin: 10px 0 0; padding: 0; }
.flow .arrow { align-self: center; color: #94A3B8; font-size: 26px; }
.page-title { font-size: 2.4rem; font-weight: 800; margin: 1rem 0 .2rem; padding: 0; line-height: 1.2; }
</style>"""


def apply():
    """
    Helper method for adding the site's CSS to the page, once per run.

    :return: None
    """
    st.html(CSS)


def flow(steps):
    """
    Helper method for a row of steps with arrows between them.

    :param steps: List of (icon, title) tuples
    :return: None
    """
    parts = [f'<div class="step"><div class="icon">{icon}</div><h3>{title}</h3></div>' for icon, title in steps]
    st.html('<div class="flow">' + '<div class="arrow">→</div>'.join(parts) + "</div>")


def page_title(title):
    """
    Helper method for a page's title.

    :param title: The page's name
    :return: None
    """
    st.html(f'<div class="page-title">{title}</div>')

### EOF
