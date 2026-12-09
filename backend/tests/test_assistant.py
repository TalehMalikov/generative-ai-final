# test_assistant.py
#
# Tests for the assistant: the answer checks, redaction, routing, and the
# ask-check-rewrite loop, with a fake model in place of Claude or OpenAI.
##

import asyncio

from fastapi.testclient import TestClient

from app.modules import assistant
from app.rules import prompts
from app.rules.redact import redact
from app.rules.verify import check_search_answer, check_stats_answer

SOURCES = [{"n": 1, "text": "Dad's been asking about his checkup. I thought that was scheduled for next month."},
           {"n": 2, "text": "I keep going over Mom's birthday dinner in my head. That's not until Saturday."}]
TABLE = "date | conversations | minutes in total\n2026-03-14 | 10 | 34.5"


def fake_model(*replies):
    """A stand-in for llm.ask that gives these replies in order and records each call."""
    calls = []

    async def ask(provider, system, turns, effort):
        calls.append((system, list(turns)))
        return None, replies[len(calls) - 1]
    return ask, calls


def test_an_answer_citing_given_excerpts_with_exact_quotes_passes():
    answer = 'The checkup is "scheduled for next month" [1]. The dinner is on Saturday [2].'
    assert check_search_answer(answer, SOURCES) == []


def test_a_citation_to_an_excerpt_that_was_not_given_fails():
    assert check_search_answer("It is next month [3].", SOURCES) == ["[3] is not one of the excerpts"]


def test_an_answer_without_citations_fails():
    assert check_search_answer("It is next month.", SOURCES) == ["no excerpt is cited"]


def test_a_quote_that_is_not_in_the_cited_excerpt_fails():
    # the words are in excerpt 1, but the answer cites 2
    problems = check_search_answer('He said "scheduled for next month" [2].', SOURCES)
    assert problems == ['the quote "scheduled for next month" is not in the excerpts it cites']
    # changed words fail too, while case and punctuation do not matter
    assert check_search_answer('"Scheduled for next week" [1].', SOURCES)
    assert check_search_answer('"DAD\u2019S been asking about his checkup!" [1].', SOURCES) == []


def test_not_found_needs_no_citations():
    assert check_search_answer(prompts.NOT_FOUND, SOURCES) == []


def test_a_stats_answer_may_only_use_numbers_from_the_table():
    assert check_stats_answer("You had 10 conversations, 34.5 minutes in all, on 2026-03-14.", TABLE) == []
    assert check_stats_answer("You had 12 conversations.", TABLE) == ["12 is not in the table"]


def test_contact_details_are_removed_but_dates_and_times_stay():
    text = "Call me on 312-555-0147 or +1 (773) 555 0199, or mail jo.doe@example.com on 2026-03-14 at 08:05."
    assert redact(text) == ("Call me on [number removed] or [number removed], "
                            "or mail [email removed] on 2026-03-14 at 08:05.")
    # found in the first eval: a date followed by a time looked like a phone number
    assert redact("From 2026-03-14 07:05 to 07:06.") == "From 2026-03-14 07:05 to 07:06."


def test_the_router_reply_is_read_leniently_and_defaults_to_search():
    assert prompts.parse_route("STATS.") == "STATS"
    assert prompts.parse_route("**other**") == "OTHER"
    assert prompts.parse_route("I think it is a search") == "SEARCH"
    assert prompts.parse_route("") == "SEARCH"


def test_a_failed_answer_is_rewritten_once_with_the_problems_listed(monkeypatch):
    ask, calls = fake_model("It is next month [3].", "It is next month [1].")
    monkeypatch.setattr(assistant.llm, "ask", ask)
    error, (answer, problems, attempts) = asyncio.run(assistant.generate_checked(
        "claude", prompts.SEARCH, "the prompt", lambda a: check_search_answer(a, SOURCES)))
    assert error is None and answer == "It is next month [1]." and problems == [] and attempts == 2
    # the rewrite saw its first answer and what was wrong with it
    assert calls[1][1][1:] == [("assistant", "It is next month [3]."),
                               ("user", prompts.fix_prompt(["[3] is not one of the excerpts"]))]


def test_an_answer_that_still_fails_is_returned_with_its_problems(monkeypatch):
    ask, _ = fake_model("No source.", "Still no source.")
    monkeypatch.setattr(assistant.llm, "ask", ask)
    _, (answer, problems, attempts) = asyncio.run(assistant.generate_checked(
        "claude", prompts.SEARCH, "the prompt", lambda a: check_search_answer(a, SOURCES)))
    assert answer == "Still no source." and problems == ["no excerpt is cited"] and attempts == 2


def test_an_off_topic_question_is_refused_without_searching(monkeypatch):
    ask, calls = fake_model("OTHER")
    monkeypatch.setattr(assistant.llm, "ask", ask)
    error, body = asyncio.run(assistant.answer_question(None, None, 1, "Write me a poem about Kafka", "claude"))
    assert error is None and body["route"] == "other" and body["answer"] == prompts.REFUSAL
    assert len(calls) == 1


def test_bad_requests_are_rejected_before_any_model_is_called():
    client = TestClient(assistant.app)
    for body in ({"device_id": "1", "question": "hi"}, {"device_id": 1, "question": "  "},
                 {"device_id": 1, "question": "x" * 501}, {"device_id": 1, "question": "hi", "provider": "gemini"},
                 {"device_id": True, "question": "hi"}):
        assert client.post("/v1/ask", json=body).status_code == 400

### EOF
