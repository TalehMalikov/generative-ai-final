# api.py
#
# The API: the health check and the summary, by GET and POST. Plain HTTP here;
# callers reach it over HTTPS through the gateway, which ends TLS.
# Both forms of the summary give the same status codes and the same body.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, GET /v1/health: 200 with {"status": "ok"} once ready for phones
# [1] docs/challenge/CONTRACT.md, Summary: 200 report, 202 processing, 400 bad_request, 404 not_found
# [2] FastAPI, using the Request directly: https://fastapi.tiangolo.com/advanced/using-request-directly/
# [3] docs/challenge/SPEC.md, Frame format: device_id is a u16

import logging
import re
from datetime import date

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from ..shared import store
from ..shared.db import DB_ERRORS
from ..shared.logs import log_event

DATE_FORMAT = re.compile(r"\d{4}-\d{2}-\d{2}")
DEVICE_FORMAT = re.compile(r"\d+")
MAX_DEVICE_ID = 65535  # [3]

app = FastAPI()
log = logging.getLogger("api")


@app.get("/v1/health")
async def health():
    """
    The endpoint for the health check.
    The gateway opens only once Ingest and the API are healthy, so "ok" through it means ready.
    """
    # [0]
    return {"status": "ok"}


@app.get("/v1/summary")
async def get_summary(request: Request):
    """
    The endpoint for a summary by GET: /v1/summary?device_id=3&date=2026-03-14
    """
    # [2]
    params = request.query_params
    return await answer(request, params.get("device_id"), params.get("date"))


@app.post("/v1/summary")
async def post_summary(request: Request):
    """
    The endpoint for a summary by POST, with the body {"device_id": 3, "date": "2026-03-14"}
    """
    try:
        body = await request.json()
    except ValueError:
        return bad_request("body is not valid JSON")
    if not isinstance(body, dict):
        return bad_request("body must be a JSON object")
    return await answer(request, body.get("device_id"), body.get("date"))


async def answer(request, device_id, day):
    """
    Helper method for answering a summary request, whichever method it came by.

    :param request: The request, for the connection pool
    :param device_id: device_id as received: a JSON number or query-string text
    :param day: date as received
    :return: The response
    """
    error, device_id, day = read_params(device_id, day)
    if error:
        return bad_request(error)

    # a number no frame header can hold is never a device, and too big for the database column
    row = None
    if 0 <= device_id <= MAX_DEVICE_ID:
        try:
            row = await store.read_summary(request.app.state.pool, device_id, day)
        except DB_ERRORS as e:
            log_event(log, "summary_error", logging.WARNING, device_id=device_id, date=day, error=str(e))
            return JSONResponse({"error": "unavailable"}, status_code=503)

    # [1]
    if row is None:
        log_event(log, "summary_request", device_id=device_id, date=day, status=404)
        return JSONResponse({"error": "not_found"}, status_code=404)
    if row["status"] != "REPORTED" or row["report_version"] != row["version"]:
        log_event(log, "summary_request", device_id=device_id, date=day, status=202,
                  reason=f"day is {row['status']}")
        return JSONResponse({"status": "processing"}, status_code=202)
    log_event(log, "summary_request", device_id=device_id, date=day, status=200)
    return Response(row["body"], media_type="application/json")


def read_params(device_id, day):
    """
    Helper method for checking the two parameters.

    :param device_id: An integer, or digits as text (query string)
    :param day: "YYYY-MM-DD"
    :return: Either error message in case of failure or None, with the device ID and date.
    """
    if device_id is None:
        return "device_id is missing", None, None
    if day is None:
        return "date is missing", None, None

    if isinstance(device_id, str) and DEVICE_FORMAT.fullmatch(device_id):
        device_id = int(device_id)
    if isinstance(device_id, bool) or not isinstance(device_id, int):
        return "device_id must be an integer", None, None

    if not isinstance(day, str) or not DATE_FORMAT.fullmatch(day):
        return "date must be YYYY-MM-DD", None, None
    try:
        return None, device_id, date.fromisoformat(day)
    except ValueError:
        return f"date {day} does not exist", None, None


def bad_request(detail):
    log_event(log, "summary_request", status=400, reason=detail)
    return JSONResponse({"error": "bad_request", "detail": detail}, status_code=400)

### EOF
