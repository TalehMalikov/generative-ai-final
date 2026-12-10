# style.py
#
# The site's look beyond the theme in .streamlit/config.toml: spacing, the top menu, the
# hero, the home page's steps, the page titles, the paper's menu and the AI usage cards.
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
.title-row { display: flex; justify-content: space-between; align-items: baseline; gap: 16px; margin: 1rem 0 .4rem; }
.page-title { font-size: 2.4rem; font-weight: 800; padding: 0; line-height: 1.2; }
.page-note { font-size: .78rem; color: #94A3B8; text-align: right; }
[data-testid="stTopNav"] { gap: 6px; }
[data-testid="stTopNavLink"] { padding: 8px 16px !important; border-radius: 12px !important; gap: 8px !important; }
[data-testid="stTopNavLink"] p { font-size: 1.12rem !important; font-weight: 650 !important; }
[data-testid="stTopNavLink"] > span:first-child, [data-testid="stTopNavLink"] > span:first-child > span { width: auto !important; height: auto !important; }
[data-testid="stTopNavLink"] [data-testid="stIconEmoji"] { font-size: 1.55rem !important; line-height: 1 !important; }
.st-key-paper-menu button { min-height: 64px; justify-content: flex-start; border-radius: 14px; padding: 10px 16px; }
.st-key-paper-menu button p { font-size: 1.05rem; font-weight: 600; text-align: left; }
.st-key-paper-menu button * { white-space: normal !important; overflow: visible !important; text-overflow: clip !important; }
.who { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin: 4px 0 18px; }
.who .card { border: 1px solid #E2E8F0; border-radius: 16px; padding: 18px 20px; background: #fff; }
.who .card .e { font-size: 34px; }
.who .card h3 { font-size: 1.25rem; margin: 6px 0 4px; padding: 0; }
.who .card p { margin: 0; color: #475569; line-height: 1.45; }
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


def page_title(title, note=""):
    """
    Helper method for a page's title, with a small note on the right.

    :param title: The page's name
    :param note: Small grey text in the top right corner
    :return: None
    """
    st.html(f'<div class="title-row"><div class="page-title">{title}</div><div class="page-note">{note}</div></div>')


def who(items):
    """
    Helper method for a row of cards: an emoji, a name and one sentence each.

    :param items: List of (emoji, name, text) tuples
    :return: None
    """
    cards = "".join(f'<div class="card"><div class="e">{e}</div><h3>{name}</h3><p>{text}</p></div>' for e, name, text in items)
    st.html(f'<div class="who">{cards}</div>')

### EOF
