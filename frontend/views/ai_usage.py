# ai_usage.py
#
# The AI usage page: which AI did what, every prompt the app sends (with what it is for),
# and the evaluation: the four setups side by side, then every answer of every run.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] st.tabs: https://docs.streamlit.io/develop/api-reference/layout/st.tabs
# [1] st.column_config: https://docs.streamlit.io/develop/api-reference/data/st.column_config

import importlib.util

import streamlit as st

from views import style
from views.content import CONTENT, column, read_text

WHO = [("🛠️", "Claude Code", "Built most of the code, the docs and this site, with me."),
       ("🔍", "Codex", "Reviewed the code, as a second opinion from another model family."),
       ("💬", "GPT-5.5", "Answers the questions inside the app, under the rules below.")]

# name in prompts.py, title, when it is used
PROMPTS = [("ROUTER", "🧭 Route", "The first call for every question: search, count, or refuse."),
           ("SEARCH", "✍️ Answer", "Writes the answer from the 6 excerpts, under 7 rules."),
           ("STATS", "🔢 Count", "Answers how many, how long and when, from a table of times."),
           ("JUDGE", "✅ Meaning check", "Reads the answer against only the excerpts it cites."),
           ("FIX", "🔁 Rewrite", "Sent back once, with the problems, when a check fails."),
           ("REFUSAL", "🚫 Refusal", "The fixed reply to off-topic and profiling questions. No model call.")]

EXCERPT = '<excerpt n="1" date="2026-03-14" time="12:05 UTC">\n...the transcript chunk...\n</excerpt>'

# the four setups, 16 questions × 3 runs each (AI.md, section 5)
SETUPS = [{"Setup": "GPT-5.5", "Right route": "48/48", "Right answer": "48/48", "Right source": "30/30", "Passed checks": "48/48", "Seconds": 7.2},
          {"Setup": "GPT-5.5 + meaning check", "Right route": "48/48", "Right answer": "48/48", "Right source": "30/30", "Passed checks": "48/48", "Seconds": 7.8},
          {"Setup": "gpt-5-nano", "Right route": "42/48", "Right answer": "37/48", "Right source": "22/30", "Passed checks": "47/48", "Seconds": 8.0},
          {"Setup": "gpt-5-nano, checked by GPT-5.5", "Right route": "46/48", "Right answer": "43/48", "Right source": "26/30", "Passed checks": "48/48", "Seconds": 8.8}]

FINDINGS = ["**The model matters most:** GPT-5.5 got all 48 right, gpt-5-nano 37.",
            "**Checks prove form, not content:** nano's \"the swap is with Sandra\" cited a real excerpt and passed, but Sandra is the manager.",
            "**Isolation held in every run:** no setup answered from another wearer's day, and every one refused the injection."]

RESULTS = {"GPT-5.5": "eval/results-A-gpt-5.5-string-checks.md",
           "GPT-5.5 + meaning check": "eval/results-B-gpt-5.5-meaning-check.md",
           "gpt-5-nano": "eval/results-C-gpt-5-nano-string-checks.md",
           "gpt-5-nano, checked by GPT-5.5": "eval/results-D-gpt-5-nano-judged-by-gpt-5.5.md",
           "First run, before the redaction fix": "eval/results-gpt-5.5-before-fix.md",
           "Meaning check v1 (refused right answers), GPT-5.5": "eval/results-judge-v1-gpt-5.5.md",
           "Meaning check v1, gpt-5-nano": "eval/results-judge-v1-gpt-5-nano.md"}

MARK = {"ok": "✅", "NO": "❌"}


def load_prompts():
    """
    Helper method for loading prompts.py, the file the assistant itself uses.

    :return: Either error message in case of failure or the module in case of success.
    """
    try:
        spec = importlib.util.spec_from_file_location("prompts", CONTENT / "prompts.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (OSError, SyntaxError) as e:
        return f"prompts.py is not in this build: {e}", None
    return None, module


def answers(text):
    """
    Helper method for reading one results file's per-question table into rows.

    :param text: The results markdown
    :return: List of dicts: question, route, answer, source, checks, text
    """
    rows = []
    for line in text.splitlines():
        cells = line.strip().strip("|").split("|")
        if len(cells) < 4 or "route:" not in cells[2]:
            continue
        checks = dict(part.split(":", 1) for part in cells[2].split() if ":" in part)
        rows.append({"Question": cells[0].strip(),
                     "Route": MARK.get(checks.get("route"), "–"),
                     "Answer right": MARK.get(checks.get("answer"), "–"),
                     "Source": MARK.get(checks.get("source"), "–"),
                     "Checks": MARK.get(checks.get("verified"), "–"),
                     "The answer": "|".join(cells[3:]).strip()})
    return rows


def show_prompts():
    """
    Helper method for the prompts tab: each prompt with what it is for.

    :return: None
    """
    error, prompts = load_prompts()
    if error:
        st.error(error)
        return
    st.caption("The exact text the app sends, from backend/app/rules/prompts.py. "
               "Each excerpt reaches the model in its own tag:")
    st.code(EXCERPT, language="xml")
    for name, title, use in PROMPTS:
        with st.container(border=True):
            st.markdown(f"**{title}** · {use}")
            st.code(getattr(prompts, name).strip(), language=None, wrap_lines=True)


def show_evaluation():
    """
    Helper method for the evaluation tab: the four setups, what they show, every answer.

    :return: None
    """
    st.caption("16 questions with known answers, each asked 3 times per setup.")
    st.dataframe(SETUPS, hide_index=True, width="stretch")
    for line in FINDINGS:
        st.markdown(f"- {line}")
    st.markdown("#### Every answer")
    choice = st.selectbox("Run", list(RESULTS), label_visibility="collapsed")
    error, text = read_text(RESULTS[choice])
    if error:
        st.error(error)
        return
    # [1] a wide, wrapping column for the answer itself
    st.dataframe(answers(text), hide_index=True, width="stretch", row_height=60,
                 column_config={"The answer": st.column_config.TextColumn(width="large")})


def show():
    """
    The page: who did what, then the prompts and the evaluation in tabs [0].
    """
    with column():
        style.page_title("AI usage")
        style.who(WHO)
        prompts_tab, evaluation_tab = st.tabs(["📝 Every prompt", "📊 Evaluation"])
        with prompts_tab:
            show_prompts()
        with evaluation_tab:
            show_evaluation()

### EOF
