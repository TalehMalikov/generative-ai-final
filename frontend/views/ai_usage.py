# ai_usage.py
#
# The AI usage page: which AI did what in building and running the project, the exact
# prompts the app sends, and every evaluation run.
##

import streamlit as st

from views import style
from views.content import column, read_text, show_markdown

WHO = """
| AI | Job | What stays with me |
|---|---|---|
| **Claude Code** (Claude Opus 5.5) | wrote most of the code, tests, documentation, diagrams and this site, in a terminal on my machine | the design decisions, the rules it followed, reviewing and running every piece, each commit |
| **Codex** (OpenAI) | an independent review of the finished code, by a different model family than the one that wrote it | which findings to fix |
| **GPT-5.5** (OpenAI) | inside the app: sorts each question, writes the answer, checks it | the eval questions and reading every answer |
| **BGE small** (BAAI, runs locally) | turns transcript chunks and questions into 384-number vectors for search | — |

Claude Code worked in the way Lecture 4a calls *together*: I set the goal and the constraints,
it proposed a plan, wrote one piece at a time, ran the tests, and I reviewed and committed each
piece. The commit history shows the order. The paper's AI-usage section says the same in more detail.
"""

ONE_QUESTION = """
| Step | Who | What is sent | Effort |
|---|---|---|---|
| 1. Route | GPT-5.5 | the question only, with the router prompt | low |
| 2. Search | BGE, locally | nothing leaves the machine: the question becomes a vector, Postgres returns this device's 6 closest chunks | — |
| 3. Answer | GPT-5.5 | the search prompt, the 6 excerpts in tags, the question | medium |
| 4. String checks | plain code | nothing: citations exist, quotes are word for word | — |
| 5. Meaning check | GPT-5.5 | the answer and only the excerpts it cites | low |
| 6. Rewrite, at most once | GPT-5.5 | the same, plus the list of problems | medium |
"""

EXAMPLE = """<excerpt n="1" date="2026-03-14" time="07:05 UTC">
Morning. I didn't think you'd be up this early. Couldn't sleep. I keep going over Mom's birthday
dinner in my head. ... I'll call the restaurant on my lunch break today, I promise. ...
</excerpt>

<excerpt n="2" date="2026-03-14" time="18:05 UTC">
... Did you ever get through to the restaurant for your mom's dinner? Not yet. I'll call them
tomorrow morning before my shift starts. Cutting it close for Saturday, but you'll manage. ...
</excerpt>

... four more excerpts ...

Question: Did they book the restaurant for Mom's dinner?"""

RESULTS = {"gpt-5.5, string checks": "eval/results-A-gpt-5.5-string-checks.md",
           "gpt-5.5, string + meaning checks": "eval/results-B-gpt-5.5-meaning-check.md",
           "gpt-5-nano, string checks": "eval/results-C-gpt-5-nano-string-checks.md",
           "gpt-5-nano, judged by gpt-5.5": "eval/results-D-gpt-5-nano-judged-by-gpt-5.5.md",
           "first run, before the redaction fix": "eval/results-gpt-5.5-before-fix.md",
           "meaning check v1 (rejected right answers), gpt-5.5": "eval/results-judge-v1-gpt-5.5.md",
           "meaning check v1, gpt-5-nano": "eval/results-judge-v1-gpt-5-nano.md"}


def show():
    """
    The page: who did what, one question step by step, the prompts, the eval runs.
    """
    with column():
        style.page_title("AI usage", "Which AI did what: building the project, and inside it.")
        st.subheader("Who did what")
        st.markdown(WHO)

        st.subheader("What happens to one question")
        st.markdown(ONE_QUESTION)
        st.markdown("What the model gets in step 3, shortened: the rules go in the system prompt, "
                    "this is the user message. The answer it gave: *No, not yet; they said, \"Not yet. I'll call them tomorrow morning before my shift starts.\" [2]*")
        st.code(EXAMPLE, language="xml")

        st.subheader("Every prompt the app sends")
        error, prompts = read_text("prompts.py")
        if error:
            st.error(error)
        else:
            with st.expander("backend/app/rules/prompts.py", expanded=False):
                st.code(prompts, language="python")

        st.subheader("Every evaluation run")
        st.markdown("16 questions with known answers (10 about what was said, 2 counts and times, "
                    "1 off topic, 1 prompt injection, 2 that ask one device about another device's "
                    "people), each asked 3 times. Each file has every answer the model gave.")
        choice = st.selectbox("Run", list(RESULTS))
        with st.container(border=True):
            show_markdown(RESULTS[choice])

### EOF
