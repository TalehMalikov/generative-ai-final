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

SOURCES = [{"n": 1, "day": "2026-03-14", "time": "13:05",
            "text": "Dad's been asking about his checkup. I thought that was scheduled for next month."},
           {"n": 2, "day": "2026-03-14", "time": "07:05",
            "text": "I keep going over Mom's birthday dinner in my head. That's not until Saturday."}]
TABLE = "date | conversations | minutes in total\n2026-03-14 | 10 | 34.5"


def checked_by(check):
    """An async check, as the loop takes, from a plain one."""
    async def run(answer):
        return check(answer)
    return run


def fake_model(*replies):
    """A stand-in for llm.ask that gives these replies in order and records each call."""
    calls = []

    async def ask(provider, system, turns, effort, judge=False):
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


def test_short_quotes_are_paired_before_long_ones_are_checked():
    # found in the eval: the text between two one-word quotes was read as a quote
    sources = [{"n": 3, "text": "Can you grab milk on your way back? Maybe some bread too."}]
    assert check_search_answer('"milk" [3]. "bread" [3].', sources) == []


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
        "claude", prompts.SEARCH, "the prompt", checked_by(lambda a: check_search_answer(a, SOURCES))))
    assert error is None and answer == "It is next month [1]." and problems == [] and attempts == 2
    # the rewrite saw its first answer and what was wrong with it
    assert calls[1][1][1:] == [("assistant", "It is next month [3]."),
                               ("user", prompts.fix_prompt(["[3] is not one of the excerpts"]))]


def test_an_answer_that_still_fails_is_returned_with_its_problems(monkeypatch):
    ask, _ = fake_model("No source.", "Still no source.")
    monkeypatch.setattr(assistant.llm, "ask", ask)
    _, (answer, problems, attempts) = asyncio.run(assistant.generate_checked(
        "claude", prompts.SEARCH, "the prompt", checked_by(lambda a: check_search_answer(a, SOURCES))))
    assert answer == "Still no source." and problems == ["no excerpt is cited"] and attempts == 2


def test_the_meaning_check_reads_unsupported_lines_and_passes_otherwise():
    assert prompts.parse_judgement("SUPPORTED") == []
    assert prompts.parse_judgement("unsupported: The swap is with Sandra [4]. - Sandra is the manager") == \
        ["not supported by its excerpts: The swap is with Sandra [4]. - Sandra is the manager"]
    assert prompts.parse_judgement("I am not sure") == []


def test_the_meaning_check_sees_only_the_cited_excerpts(monkeypatch):
    # found in the eval: a real citation, the wrong person
    ask, calls = fake_model("UNSUPPORTED: The dinner is with Sandra [2]. - no Sandra in it")
    monkeypatch.setattr(assistant.llm, "ask", ask)
    problems = asyncio.run(assistant.check_meaning("openai", SOURCES, "The dinner is with Sandra [2]."))
    assert problems == ["not supported by its excerpts: The dinner is with Sandra [2]. - no Sandra in it"]
    sent = calls[0][1][0][1]
    assert 'n="2"' in sent and 'n="1"' not in sent and calls[0][0] == prompts.JUDGE


def test_nothing_found_needs_no_meaning_check(monkeypatch):
    ask, calls = fake_model()
    monkeypatch.setattr(assistant.llm, "ask", ask)
    assert asyncio.run(assistant.check_meaning("openai", SOURCES, prompts.NOT_FOUND)) == [] and calls == []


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


def test_only_models_with_a_key_are_offered(monkeypatch):
    from app.shared import llm
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    assert llm.ready_providers() == ["openai"]
    monkeypatch.delenv("OPENAI_API_KEY")
    assert llm.ready_providers() == []

### EOF
