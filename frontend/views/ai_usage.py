# ai_usage.py
#
# The AI usage page: which AI did what in building and running the project, the exact
# prompts the app sends, and every evaluation run.
##

import streamlit as st

from views import style
from views.content import column, read_text, show_markdown

WHO = """
| | What it did |
|---|---|
| **Claude Code** | built most of the code, the docs and this site with me |
| **Codex** | reviewed the code |
| **GPT-5.5** | answers the questions inside the app |
"""

RESULTS = {"gpt-5.5, string checks": "eval/results-A-gpt-5.5-string-checks.md",
           "gpt-5.5, string + meaning checks": "eval/results-B-gpt-5.5-meaning-check.md",
           "gpt-5-nano, string checks": "eval/results-C-gpt-5-nano-string-checks.md",
           "gpt-5-nano, judged by gpt-5.5": "eval/results-D-gpt-5-nano-judged-by-gpt-5.5.md",
           "first run, before the redaction fix": "eval/results-gpt-5.5-before-fix.md",
           "meaning check v1 (rejected right answers), gpt-5.5": "eval/results-judge-v1-gpt-5.5.md",
           "meaning check v1, gpt-5-nano": "eval/results-judge-v1-gpt-5-nano.md"}


def show():
    """
    The page: who did what, the prompts, the evaluation runs.
    """
    with column():
        style.page_title("AI usage")
        st.markdown(WHO)
        error, prompts = read_text("prompts.py")
        if not error:
            with st.expander("Every prompt the app sends", icon=":material/code:"):
                st.code(prompts, language="python")
        with st.expander("Every evaluation run, every answer", icon=":material/fact_check:"):
            choice = st.selectbox("Run", list(RESULTS), label_visibility="collapsed")
            show_markdown(RESULTS[choice])

### EOF
