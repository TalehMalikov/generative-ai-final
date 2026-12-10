# style.py
#
# The site's look beyond the theme in .streamlit/config.toml: spacing, the hero, and the
# step and number cards on the home page.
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
.eyebrow { color: #4F46E5; font-weight: 600; font-size: 0.8rem; letter-spacing: .1em; text-transform: uppercase; }
.hero h1 { font-size: 3.4rem; font-weight: 800; line-height: 1.08; margin: .5rem 0 1rem; padding: 0; }
.hero h1 span { background: linear-gradient(90deg, #4F46E5, #06B6D4); -webkit-background-clip: text; background-clip: text; color: transparent; }
.hero p { font-size: 1.2rem; color: #475569; max-width: 780px; line-height: 1.55; margin: 0; }
.cards { display: grid; grid-template-columns: repeat(var(--n), 1fr); gap: 16px; margin: 6px 0 10px; }
.card { border: 1px solid #E2E8F0; border-radius: 16px; padding: 18px 20px; background: #FFFFFF; }
.card .k { color: #4F46E5; font-weight: 700; font-size: 0.8rem; letter-spacing: .08em; text-transform: uppercase; }
.card h3 { margin: 6px 0 6px; font-size: 1.25rem; padding: 0; }
.card p { margin: 0; color: #475569; line-height: 1.5; }
.card b.big { display: block; font-size: 2.1rem; font-weight: 800; color: #0F172A; line-height: 1.1; }
.card span.small { color: #64748B; font-size: 0.9rem; }
.flow { display: flex; align-items: stretch; gap: 10px; margin: 18px 0; }
.flow .step { flex: 1; border: 1px solid #E2E8F0; border-radius: 16px; padding: 20px 16px; text-align: center; background: #fff; }
.flow .step .icon { font-size: 34px; }
.flow .step h3 { font-size: 1.2rem; margin: 8px 0 4px; padding: 0; }
.flow .step p { margin: 0; color: #64748B; line-height: 1.4; }
.flow .arrow { align-self: center; color: #94A3B8; font-size: 26px; }
.probs { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin: 4px 0 22px; }
.prob { border: 1px solid #E2E8F0; border-radius: 14px; padding: 16px 18px; background: #fff; }
.prob h4 { margin: 0 0 6px; font-size: 1.1rem; padding: 0; }
.prob p { margin: 0 0 10px; color: #334155; line-height: 1.5; }
.prob code { font-size: .82rem; color: #475569; background: #F1F5F9; padding: 2px 7px; border-radius: 6px; }
.prob .proof { margin-top: 8px; color: #15803D; font-size: .93rem; }
.page-title { font-size: 2.4rem; font-weight: 800; margin: 1rem 0 .2rem; padding: 0; line-height: 1.2; }
.page-sub { color: #64748B; font-size: 1.05rem; margin: 0 0 1rem; }
</style>"""


def apply():
    """
    Helper method for adding the site's CSS to the page, once per run.

    :return: None
    """
    st.html(CSS)


def cards(items, columns=None):
    """
    Helper method for a row of cards: each is (label, title, text) or (label, big number, text).

    :param items: List of (k, title, text) tuples; a title starting with a digit is drawn big
    :param columns: How many per row (default: all in one row)
    :return: None
    """
    html = "".join(
        f'<div class="card"><div class="k">{k}</div>'
        + (f'<b class="big">{title}</b><span class="small">{text}</span>' if title[:1].isdigit()
           else f"<h3>{title}</h3><p>{text}</p>")
        + "</div>" for k, title, text in items)
    st.html(f'<div class="cards" style="--n:{columns or len(items)}">{html}</div>')


def flow(steps):
    """
    Helper method for a row of steps with arrows between them.

    :param steps: List of (icon, title, text) tuples
    :return: None
    """
    parts = [f'<div class="step"><div class="icon">{icon}</div><h3>{title}</h3><p>{text}</p></div>' for icon, title, text in steps]
    st.html('<div class="flow">' + '<div class="arrow">→</div>'.join(parts) + "</div>")


def problems(items):
    """
    Helper method for a grid of problem cards: the problem, what was done, the code, the proof.

    :param items: List of (problem, fix, code path, proof) tuples
    :return: None
    """
    cards = [f'<div class="prob"><h4>{problem}</h4><p>{fix}</p><code>{code}</code><div class="proof">✓ {proof}</div></div>'
             for problem, fix, code, proof in items]
    st.html('<div class="probs">' + "".join(cards) + "</div>")


def page_title(title, subtitle=""):
    """
    Helper method for a page's title and one line under it.

    :return: None
    """
    st.html(f'<div class="page-title">{title}</div>' + (f'<div class="page-sub">{subtitle}</div>' if subtitle else ""))

### EOF
