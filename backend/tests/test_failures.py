# test_failures.py
#
# Tests for what happens when something outside our code fails: the transcriber
# dying mid-answer, Postgres going away during a transcription, a device_id
# too big for any frame header, and a service's main loop failing.
##

import asyncio
import http.client
import json
from datetime import date
from types import SimpleNamespace

from app.__main__ import run_until_stopped
from app.modules import api, transcription
from app.shared.events import ConversationClosed


def fake_request():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=None)))


def test_cut_off_transcriber_answer_is_no_answer(monkeypatch):
    def cut_off(request, timeout):
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(transcription.urllib.request, "urlopen", cut_off)
    assert transcription.post_audio("http://transcriber", b"")[0] is None


def test_odd_transcriber_answer_is_no_answer(monkeypatch):
    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"[1, 2]"  # valid JSON, but not {"text": ...}
    monkeypatch.setattr(transcription.urllib.request, "urlopen", lambda request, timeout: Answer())
    assert transcription.post_audio("http://transcriber", b"")[0] is None


def test_database_outage_mid_job_is_waited_out(monkeypatch):
    calls = []

    def flaky(name, result):
        failed = []

        async def call(*args):
            calls.append(name)
            if not failed:
                failed.append(True)
                raise OSError("database is down")
            return result
        call.__name__ = name
        return call

    async def transcribe(url, pcm):
        return None, "hello"

    class Bus:
        def __init__(self):
            self.published = []

        async def publish(self, topic, event):
            self.published.append(topic)

    monkeypatch.setattr(transcription, "RETRY_SECONDS", 0)
    monkeypatch.setattr(transcription.store, "claim_conversation", flaky("claim", True))
    monkeypatch.setattr(transcription.store, "load_conversation_audio", flaky("load", []))
    monkeypatch.setattr(transcription.store, "finish_conversation", flaky("finish", None))
    monkeypatch.setattr(transcription, "transcribe_pcm", transcribe)

    bus = Bus()
    event = ConversationClosed(1, date(2026, 3, 14), 0, 1000)
    asyncio.run(transcription.transcribe_conversation(None, bus, "http://transcriber", event))

    # every step failed once, was retried, and the job still finished and was announced
    assert calls == ["claim", "claim", "load", "load", "finish", "finish"]
    assert bus.published == [transcription.TRANSCRIPT_READY]


def test_device_id_too_big_for_a_frame_is_not_found():
    response = asyncio.run(api.answer(fake_request(), 99_999_999_999, "2026-03-14"))
    assert response.status_code == 404
    assert json.loads(response.body) == {"error": "not_found"}


def test_database_down_is_unavailable(monkeypatch):
    async def down(pool, device_id, day):
        raise OSError("database is down")
    monkeypatch.setattr(api.store, "read_summary", down)
    response = asyncio.run(api.answer(fake_request(), 1, "2026-03-14"))
    assert response.status_code == 503


def test_failed_main_loop_stops_the_whole_service():
    cancelled = []

    async def fails():
        raise OSError("kafka is gone")

    async def runs_until_cancelled():
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    # the service exits, so Docker restarts it with every loop fresh
    failed = asyncio.run(run_until_stopped([("summary_days", fails()),
                                            ("summary_transcripts", runs_until_cancelled())]))
    assert failed == ["summary_days"]
    assert cancelled == [True]

### EOF
