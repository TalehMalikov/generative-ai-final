# run.py
#
# Asks the assistant every question in questions.json, once per model, and writes
# what each got right to results.md. Needs the stack running (docker compose up -d ui).
# Usage: python eval/run.py [claude|openai ...]
#   EVAL_NAME=x writes results-x.md; EVAL_REPEAT=3 asks every question 3 times (models vary)
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Lecture 1, "People are bad judges of AI intelligence": score against fixed answers

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASSISTANT_URL = "http://localhost:8200/v1/ask"


def ask(case, provider):
    """
    Helper method for asking one question.

    :return: Either error message in case of failure or (answer dict, seconds) in case of success.
    """
    body = json.dumps({"device_id": case["device_id"], "question": case["question"], "provider": provider}).encode()
    request = urllib.request.Request(ASSISTANT_URL, body, {"Content-Type": "application/json"})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return None, (json.load(response), time.monotonic() - started)
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}: {e.read().decode()[:200]}", None
    except (urllib.error.URLError, TimeoutError) as e:
        return f"not reachable: {e}", None


def score(case, answer):
    """
    Helper method for scoring one answer against the expected route, words and sources.

    :return: Dict of check name to True/False (None when the check does not apply)
    """
    text = answer["answer"].lower()
    cited = {s["time"] for s in answer["sources"] if s.get("cited") and "time" in s}
    return {"route": case["route"] in ("any", answer["route"]),
            "answer": any(word in text for word in case["any"]),
            "source": bool(cited & set(case["times"])) if case["times"] else None,
            "verified": answer["verified"]}


def main():
    """
    Main entry point: every question for every model, then the results table.
    """
    providers = sys.argv[1:] or ["claude", "openai"]
    repeat = int(os.environ.get("EVAL_REPEAT", "1"))
    cases = json.loads((HERE / "questions.json").read_text()) * repeat
    rows, totals = [], {p: {"route": 0, "answer": 0, "source": 0, "sources": 0, "verified": 0,
                            "rewritten": 0, "seconds": 0.0, "errors": 0} for p in providers}

    # ask everything
    for case in cases:
        for provider in providers:
            error, got = ask(case, provider)
            t = totals[provider]
            if error:
                t["errors"] += 1
                rows.append(f"| {case['id']} | {provider} | error | {error} |")
                print(case["id"], provider, "ERROR", error)
                continue
            answer, seconds = got
            checks = score(case, answer)
            t["route"] += checks["route"]
            t["answer"] += checks["answer"]
            t["verified"] += checks["verified"]
            t["rewritten"] += answer["attempts"] > 1
            t["seconds"] += seconds
            if checks["source"] is not None:
                t["sources"] += 1
                t["source"] += checks["source"]
            marks = " ".join(f"{k}:{'ok' if v else 'NO'}" for k, v in checks.items() if v is not None)
            why = f" (failed: {'; '.join(answer['problems'])})" if answer["problems"] else ""
            text = " ".join(f"{answer['answer']}{why}".split()).replace("|", "/")
            rows.append(f"| {case['id']} | {provider} | {marks} | {text} |")
            print(case["id"], provider, marks, f"{seconds:.1f}s")

    # write the table
    n = len(cases)
    lines = ["# Assistant evaluation", "",
             f"{n // repeat} questions (eval/questions.json), each asked {repeat} time(s) per model: {n} answers.", "",
             "| model | right route | right answer | right source cited | passed the checks | rewritten | errors | seconds per question |",
             "|---|---|---|---|---|---|---|---|"]
    for p, t in totals.items():
        done = max(n - t["errors"], 1)
        lines.append(f"| {p} | {t['route']}/{n} | {t['answer']}/{n} | {t['source']}/{t['sources']} | "
                     f"{t['verified']}/{n} | {t['rewritten']} | {t['errors']} | {t['seconds'] / done:.1f} |")
    lines += ["", "| question | model | checks | answer |", "|---|---|---|---|", *rows, ""]
    name = os.environ.get("EVAL_NAME")
    (HERE / (f"results-{name}.md" if name else "results.md")).write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("\n".join(lines[4:4 + 2 + len(providers)]))


if __name__ == "__main__":
    main()

### EOF
