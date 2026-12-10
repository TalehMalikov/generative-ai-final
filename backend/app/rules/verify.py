# verify.py
#
# Checks an answer against what the model was given, before anyone sees it: every
# citation must name an excerpt it got, every quote must be in an excerpt it cites,
# and every number in a stats answer must be in the table. No model is asked: these
# are plain string checks, so they cannot be talked out of a failure.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Lecture 8, "Generation You Can Verify": check generated output instead of trusting it

import re

from .prompts import NOT_FOUND

CITATION = re.compile(r"\[(\d+)\]")
QUOTE = re.compile(r"[\"“]([^\"“”]*)[\"”]")     # every pair, short ones too, so marks pair up right
MIN_QUOTE_CHARS = 6                               # shorter quotes are single words, not checked
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def normalize(text):
    """
    Helper method for comparing words only: lowercase, no punctuation, single spaces.

    :param text: Any text
    :return: The normalized text
    """
    text = text.lower().replace("’", "'")
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", text).split())


def check_search_answer(answer, sources):
    """
    Helper method for checking an answer built from transcript excerpts.

    :param answer: The model's answer
    :param sources: List of dicts with n and text, as given to the model
    :return: List of problems, empty if the answer passes
    """
    if answer.strip() == NOT_FOUND:
        return []
    by_number = {s["n"]: normalize(s["text"]) for s in sources}

    # citations: at least one, each naming an excerpt that was given
    cited = {int(n) for n in CITATION.findall(answer)}
    problems = [] if cited else ["no excerpt is cited"]
    problems += [f"[{n}] is not one of the excerpts" for n in sorted(cited - by_number.keys())]

    # quotes: each must be word for word in an excerpt the answer cites
    for quote in [q for q in QUOTE.findall(answer) if len(q.strip()) >= MIN_QUOTE_CHARS]:
        if not any(normalize(quote) in by_number[n] for n in cited & by_number.keys()):
            problems.append(f'the quote "{quote}" is not in the excerpts it cites')
    return problems


def check_stats_answer(answer, table):
    """
    Helper method for checking an answer built from the conversations table.

    :param answer: The model's answer
    :param table: The table text the model was given
    :return: List of problems, empty if the answer passes
    """
    if answer.strip() == NOT_FOUND:
        return []
    known = {float(n) for n in NUMBER.findall(table)}
    return [f"{n} is not in the table" for n in NUMBER.findall(answer) if float(n) not in known]

### EOF
