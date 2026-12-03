# transcription.py
#
# Reads conversation-closed events, sends each conversation's audio to the
# provided transcriber, saves the text, and posts transcript-ready.
# A few workers at a time; busy or restarting transcribers are waited out.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/TRANSCRIBER.md, API: POST /v1/transcribe with raw PCM and a Content-Length
# [1] docs/challenge/TRANSCRIBER.md, Capacity: one at a time, 8 queued, 503 with Retry-After when full
# [2] urllib.request: https://docs.python.org/3/library/urllib.request.html
# [3] asyncio.to_thread: https://docs.python.org/3/library/asyncio-task.html#asyncio.to_thread

import asyncio
import http.client
import json
import logging
import urllib.error
import urllib.request

from ..rules.audio import build_pcm, split_pcm
from ..shared import store
from ..shared.db import DB_ERRORS
from ..shared.events import TRANSCRIPT_READY, TranscriptReady
from ..shared.logs import log_event

WORKERS = 2                     # keeps the transcriber busy, well under its queue of 8 [1]
REQUEST_TIMEOUT_SECONDS = 900   # an accepted request is always answered, but may wait minutes
RETRY_SECONDS = 2
MAX_MODEL_FAILURES = 3

log = logging.getLogger("transcription")


async def run_transcription(pool, queue, bus, url):
    """
    Main loop: runs a few workers that take conversation-closed events from one queue.

    :param pool: Connection pool
    :param queue: This module's queue on the conversation-closed topic
    :param bus: EventBus, for transcript-ready
    :param url: The transcriber's address, e.g. http://transcriber:8100
    :return: None, runs until stopped
    """
    await asyncio.gather(*(run_worker(pool, queue, bus, url) for _ in range(WORKERS)))


async def run_worker(pool, queue, bus, url):
    """
    One worker: transcribes one conversation at a time, forever.
    """
    while True:
        await transcribe_conversation(pool, bus, url, await queue.get())


async def transcribe_conversation(pool, bus, url, event):
    """
    Helper method for transcribing one conversation from start to end.

    :param pool: Connection pool
    :param bus: EventBus
    :param url: The transcriber's address
    :param event: ConversationClosed
    :return: None, once the job is finished or another worker has it
    """
    key = (event.device_id, event.day, event.start_ms, event.end_ms)
    # take the job, unless another worker has it or it is already done
    if not await retry_db(store.claim_conversation, pool, *key):
        return None
    frames = await retry_db(store.load_conversation_audio, pool, *key)

    # build the audio and send it, piece by piece if it is over 300 s
    pcm = build_pcm(frames)
    error, text = await transcribe_pcm(url, pcm)
    status = "FAILED" if error else "DONE"

    await retry_db(store.finish_conversation, pool, *key, status, text)
    log_event(log, "transcript_saved", device_id=event.device_id, date=event.day, start_ms=event.start_ms,
              seconds=round(len(pcm) / 32000, 1), status=status, error=error)
    await bus.publish(TRANSCRIPT_READY, TranscriptReady(event.device_id, event.day))
    return None


async def retry_db(call, *args):
    """
    Helper method for running one database call, retrying until Postgres answers.
    A claimed job is only put back to PENDING at startup, so giving up here would
    leave it IN_PROGRESS for good.

    :param call: A store function
    :param args: Its arguments
    :return: What the call returns
    """
    while True:
        try:
            return await call(*args)
        except DB_ERRORS as e:
            log_event(log, "db_retry", logging.WARNING, call=call.__name__, error=str(e))
            await asyncio.sleep(RETRY_SECONDS)


async def transcribe_pcm(url, pcm):
    """
    Helper method for transcribing audio of any length.

    :param url: The transcriber's address
    :param pcm: PCM bytes
    :return: Either error message in case of failure or None, and the text
    """
    texts = []
    for piece in split_pcm(pcm):
        error, text = await post_with_retries(url, piece)
        if error:
            return error, None
        texts.append(text)
    return None, " ".join(t for t in texts if t)


async def post_with_retries(url, pcm):
    """
    Helper method for sending one piece of audio until it is transcribed.
    Busy, loading or restarting transcribers (503, dropped connections) are always waited
    out; the model failing on the audio (500) is tried a few times before giving up.

    :param url: The transcriber's address
    :param pcm: PCM bytes, at most 300 s
    :return: Either error message in case of failure or None, and the text
    """
    failures = 0
    while True:
        # [3] the blocking request runs in a thread, so the event loop keeps going
        status, retry_after, text, error = await asyncio.to_thread(post_audio, url, pcm)
        if status == 200:
            return None, text
        if status in (None, 503):
            await asyncio.sleep(retry_after or RETRY_SECONDS)
            continue
        failures += 1
        if status != 500 or failures >= MAX_MODEL_FAILURES:
            return f"transcriber answered {status}: {error}", None
        await asyncio.sleep(RETRY_SECONDS)


def post_audio(url, pcm):
    """
    Helper method for one POST /v1/transcribe. urllib sends the Content-Length the
    transcriber requires, never a chunked body.

    :param url: The transcriber's address
    :param pcm: PCM bytes
    :return: (status or None if there was no answer, Retry-After seconds or None, text, error)
    """
    # [0], [2]
    request = urllib.request.Request(f"{url}/v1/transcribe", data=pcm, method="POST",
                                     headers={"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return 200, None, json.loads(response.read())["text"], None
    except urllib.error.HTTPError as e:
        # [1] the body is not read: a transcriber dying mid-answer would raise again here
        retry_after = e.headers.get("Retry-After")
        return e.code, int(retry_after) if retry_after and retry_after.isdigit() else None, None, str(e.reason)
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
        # no answer, a cut-off answer or one that isn't {"text": ...}: treated as not answered
        return None, None, None, str(e)

### EOF
