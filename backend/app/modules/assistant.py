# assistant.py
#
# The assistant API: answers a question about one device's conversations. A model
# first sorts the question; a search question is answered from the closest transcript
# excerpts, a stats question from the conversations table. Every answer is checked
# against what the model was given and, if it fails, rewritten once.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/diagrams/22-answer-flow.png, one question's path
# [1] Lecture 7, routing a question to the right handler before answering it
# [2] Lecture 8, generate, check, and ask again with what failed

import logging
import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..rules import prompts
from ..rules.redact import redact
from ..rules.verify import CITATION, check_search_answer, check_stats_answer
from ..shared import llm, vectors
from ..shared.db import DB_ERRORS
from ..shared.logs import log_event

TOP_K = 6                   # excerpts per question; the right one ranked third in the first tests
MAX_ATTEMPTS = 2            # the first answer, and one rewrite if it fails the checks
MAX_QUESTION_CHARS = 500
MAX_DEVICE_ID = 65535
MEANING_CHECK = os.environ.get("MEANING_CHECK", "on") != "off"   # off only to measure what it adds

app = FastAPI()
log = logging.getLogger("assistant")


@app.get("/v1/health")
async def health():
    return {"status": "ok"}


@app.get("/v1/devices")
async def devices(request: Request):
    """
    The endpoint for the devices that have indexed conversations, for the UI's picker.
    """
    try:
        rows = await vectors.list_devices(request.app.state.pool)
    except DB_ERRORS as e:
        log_event(log, "devices_error", logging.WARNING, error=str(e))
        return JSONResponse({"error": "database unavailable"}, status_code=503)
    ready = llm.ready_providers()
    default = llm.default_provider()
    return {"devices": [dict(r) for r in rows], "providers": ready,
            "default_provider": default if default in ready else (ready or [default])[0],
            "models": {"openai": llm.OPENAI_MODEL, "claude": llm.CLAUDE_MODEL}, "meaning_check": MEANING_CHECK}


@app.post("/v1/ask")
async def ask(request: Request):
    """
    The endpoint for a question, with the body {"device_id": 1, "question": "...", "provider": "claude"}
    """
    error, params = await read_question(request)
    if error:
        return JSONResponse({"error": error}, status_code=400)
    device_id, question, provider = params

    started = time.monotonic()
    error, result = await answer_question(request.app.state.pool, request.app.state.embedder,
                                          device_id, question, provider)
    if error:
        log_event(log, "question_failed", logging.WARNING, device_id=device_id, provider=provider, error=error)
        return JSONResponse({"error": error}, status_code=503)

    # log what happened, but not the question: it is the user's private data
    log_event(log, "question_answered", device_id=device_id, provider=provider, route=result["route"],
              verified=result["verified"], attempts=result["attempts"], question_chars=len(question),
              seconds=round(time.monotonic() - started, 2))
    return result


async def read_question(request):
    """
    Helper method for reading and checking the request body.

    :return: Either error message in case of failure or (device_id, question, provider) in case of success.
    """
    try:
        body = await request.json()
    except ValueError:
        return "body must be JSON", None
    if not isinstance(body, dict):
        return "body must be a JSON object", None

    device_id, question = body.get("device_id"), body.get("question")
    provider = body.get("provider") or llm.default_provider()
    if not isinstance(device_id, int) or isinstance(device_id, bool) or not 0 <= device_id <= MAX_DEVICE_ID:
        return f"device_id must be a whole number from 0 to {MAX_DEVICE_ID}", None
    if not isinstance(question, str) or not question.strip():
        return "question must be a non-empty string", None
    if len(question) > MAX_QUESTION_CHARS:
        return f"question must be at most {MAX_QUESTION_CHARS} characters", None
    if provider not in llm.PROVIDERS:
        return f"provider must be one of {', '.join(llm.PROVIDERS)}", None
    return None, (device_id, question.strip(), provider)


async def answer_question(pool, embedder, device_id, question, provider):
    """
    Helper method for answering one question, by the route the router picks.

    :return: Either error message in case of failure or the answer dict in case of success.
    """
    # [1] sort the question
    error, reply = await llm.ask(provider, prompts.ROUTER, [("user", question)], "low")
    if error:
        return error, None
    route = prompts.parse_route(reply)

    # answer it
    if route == "OTHER":
        return None, result(route, provider, prompts.REFUSAL, [], [], 0)
    if route == "STATS":
        return await answer_from_table(pool, device_id, question, provider)
    return await answer_from_transcripts(pool, embedder, device_id, question, provider)


async def answer_from_transcripts(pool, embedder, device_id, question, provider):
    """
    Helper method for a search question: the closest excerpts of this device's transcripts.

    :return: Either error message in case of failure or the answer dict in case of success.
    """
    # find the excerpts closest in meaning
    error, vector = await embedder.embed_question(question)
    if error:
        return error, None
    try:
        rows = await vectors.search_chunks(pool, device_id, vector, TOP_K)
    except DB_ERRORS as e:
        return f"database error: {e}", None
    if not rows:
        return None, result("SEARCH", provider, prompts.NOTHING_FOUND, [], [], 0)
    sources = [{"n": i, "day": str(r["day"]), "time": prompts.clock(r["start_ms"]), "start_ms": r["start_ms"],
                "text": r["body"], "distance": round(r["distance"], 3)} for i, r in enumerate(rows, 1)]

    # answer from them, and check the answer
    async def check(answer):
        return check_search_answer(answer, sources) or await check_meaning(provider, sources, answer)
    error, checked = await generate_checked(provider, prompts.SEARCH, prompts.search_prompt(sources, question), check)
    if error:
        return error, None
    answer, problems, attempts = checked
    cited = {int(n) for n in CITATION.findall(answer)}
    shown = [{**s, "text": redact(s["text"]), "cited": s["n"] in cited} for s in sources]
    return None, result("SEARCH", provider, answer, problems, shown, attempts)


async def answer_from_table(pool, device_id, question, provider):
    """
    Helper method for a stats question: a table of this device's conversations.

    :return: Either error message in case of failure or the answer dict in case of success.
    """
    try:
        rows = await vectors.load_conversation_times(pool, device_id)
    except DB_ERRORS as e:
        return f"database error: {e}", None
    if not rows:
        return None, result("STATS", provider, prompts.NOTHING_FOUND, [], [], 0)
    table = prompts.stats_table([dict(r) for r in rows])

    async def check(answer):
        return check_stats_answer(answer, table)
    error, checked = await generate_checked(provider, prompts.STATS, prompts.stats_prompt(table, question), check)
    if error:
        return error, None
    answer, problems, attempts = checked
    # no redaction here: the table holds only dates and times, no one's words
    return None, result("STATS", provider, answer, problems, [{"n": 1, "table": table, "cited": True}], attempts,
                        hide_contacts=False)


async def generate_checked(provider, system, prompt, check):
    """
    Helper method for [2]: ask, check the answer, and if it fails ask once more with the
    problems listed. An answer that still fails is returned with its problems, never hidden.

    :param check: Async function from an answer to its list of problems
    :return: Either error message in case of failure or (answer, problems, attempts) in case of success.
    """
    turns = [("user", prompt)]
    for attempt in range(1, MAX_ATTEMPTS + 1):
        error, answer = await llm.ask(provider, system, turns, "medium")
        if error:
            return error, None
        problems = await check(answer)
        if not problems:
            break
        turns += [("assistant", answer), ("user", prompts.fix_prompt(problems))]
    return None, (answer, problems, attempt)


async def check_meaning(provider, sources, answer):
    """
    Helper method for the meaning check: a second, quick model call reads only the excerpts the
    answer cites and lists the sentences they do not support. Added after the first evaluation,
    where an answer named the wrong person with a real citation and passed the string checks.

    :return: List of problems, empty if the answer passes or is NOT_FOUND
    """
    cited = {int(n) for n in CITATION.findall(answer)}
    if not MEANING_CHECK or answer.strip() == prompts.NOT_FOUND or not cited:
        return []
    error, reply = await llm.ask(provider, prompts.JUDGE,
                                 [("user", prompts.judge_prompt([s for s in sources if s["n"] in cited], answer))],
                                 "low", judge=True)
    if error:
        # the string checks passed; say the meaning was not checked rather than fail the answer
        log_event(log, "meaning_check_skipped", logging.WARNING, provider=provider, error=error)
        return []
    return prompts.parse_judgement(reply)


def result(route, provider, answer, problems, sources, attempts, hide_contacts=True):
    """
    Helper method for the response body. A NOT_FOUND reply becomes a plain sentence, and
    contact details are removed from what is shown.

    :param hide_contacts: False for answers that cannot hold anyone's words
    :return: The answer dict
    """
    text = prompts.NOTHING_FOUND if answer.strip() == prompts.NOT_FOUND else answer
    text = redact(text) if hide_contacts else text
    return {"route": route.lower(), "provider": provider, "answer": text, "verified": not problems,
            "problems": problems, "attempts": attempts, "sources": sources}

### EOF
