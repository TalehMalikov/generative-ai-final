# test_failures.py
#
# Tests for what happens when something outside our code fails: the transcriber
# dying mid-answer, Postgres going away during a transcription, a worker's claim
# running out while it works, a device_id too big for any frame header, and a
# service's main loop failing.
##

import asyncio
import http.client
import json
from datetime import date
from types import SimpleNamespace

from app.__main__ import run_until_stopped
from app.modules import api, scheduler, transcription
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
    monkeypatch.setattr(transcription.store, "claim_conversation", flaky("claim", 1))
    monkeypatch.setattr(transcription.store, "load_conversation_audio", flaky("load", []))
    monkeypatch.setattr(transcription.store, "finish_conversation", flaky("finish", True))
    monkeypatch.setattr(transcription, "transcribe_pcm", transcribe)

    bus = Bus()
    event = ConversationClosed(1, date(2026, 3, 14), 0, 1000)
    asyncio.run(transcription.transcribe_conversation(None, bus, "http://transcriber", event))

    # every step failed once, was retried, and the job still finished and was announced
    assert calls == ["claim", "claim", "load", "load", "finish", "finish"]
    assert bus.published == [transcription.TRANSCRIPT_READY]


class Jobs:
    """
    Stands in for the conversations table with one job: notes every call, and lets the
    test hand the job to another worker partway through.
    """

    def __init__(self, attempt):
        self.attempt = attempt
        self.calls = []

    async def claim(self, pool, *key):
        self.calls.append("claim")
        return self.attempt

    async def load(self, pool, *key):
        return []

    async def renew(self, pool, *key_and_attempt):
        self.calls.append("renew")
        return key_and_attempt[-1] == self.attempt

    async def finish(self, pool, *args):
        self.calls.append("finish")
        return args[4] == self.attempt


def use_jobs(monkeypatch, jobs, transcribe):
    monkeypatch.setattr(transcription.store, "CLAIM_HEARTBEAT_SECONDS", 0.01)
    monkeypatch.setattr(transcription.store, "claim_conversation", jobs.claim)
    monkeypatch.setattr(transcription.store, "load_conversation_audio", jobs.load)
    monkeypatch.setattr(transcription.store, "renew_claim", jobs.renew)
    monkeypatch.setattr(transcription.store, "finish_conversation", jobs.finish)
    monkeypatch.setattr(transcription, "transcribe_pcm", transcribe)


def test_long_job_renews_its_claim_until_it_is_done(monkeypatch):
    jobs = Jobs(attempt=1)

    async def slow_transcribe(url, pcm):
        await asyncio.sleep(0.05)
        return None, "hello"

    published = []

    async def publish(topic, event):
        published.append(topic)

    use_jobs(monkeypatch, jobs, slow_transcribe)
    event = ConversationClosed(1, date(2026, 3, 14), 0, 1000)
    asyncio.run(transcription.transcribe_conversation(None, SimpleNamespace(publish=publish), "http://t", event))
    # heartbeats while the transcriber works, none after the result is saved
    assert jobs.calls[0] == "claim" and jobs.calls[-1] == "finish"
    assert jobs.calls.count("renew") >= 2
    assert published == [transcription.TRANSCRIPT_READY]


def test_worker_whose_claim_ran_out_does_not_save_over_the_new_owner(monkeypatch, caplog):
    jobs = Jobs(attempt=1)

    async def cut_off_transcribe(url, pcm):
        # meanwhile the claim ran out, and the Scheduler handed the job to another worker
        jobs.attempt = 2
        await asyncio.sleep(0.05)
        return None, "hello"

    published = []

    async def publish(topic, event):
        published.append(topic)

    use_jobs(monkeypatch, jobs, cut_off_transcribe)
    event = ConversationClosed(1, date(2026, 3, 14), 0, 1000)
    asyncio.run(transcription.transcribe_conversation(None, SimpleNamespace(publish=publish), "http://t", event))
    # the heartbeat finds out, and the result is thrown away instead of announced
    assert "claim_lost" in caplog.text and "transcript_discarded" in caplog.text
    assert published == []


class Row(tuple):
    """
    Stands in for an asyncpg Record of a job: read by position or by column name.
    """
    names = ("device_id", "day", "start_ms", "end_ms")

    def __getitem__(self, key):
        return super().__getitem__(self.names.index(key) if isinstance(key, str) else key)


def test_scheduler_posts_jobs_it_hands_back_from_gone_workers(monkeypatch):
    waiting = Row((1, date(2026, 3, 14), 0, 1000))     # its event was lost
    abandoned = Row((3, date(2026, 3, 14), 5000, 9000))  # its worker stopped renewing the claim
    asked = []

    async def none(pool, *args):
        return []

    async def stuck(pool, *args):
        return [waiting]

    async def release(pool, older_than_seconds, limit):
        asked.append(older_than_seconds)
        return [abandoned]

    async def stop(seconds):
        raise asyncio.CancelledError

    published = []

    async def publish(topic, event):
        published.append(event)

    monkeypatch.setattr(scheduler.store, "find_stuck_days", none)
    monkeypatch.setattr(scheduler.store, "find_stuck_conversations", stuck)
    monkeypatch.setattr(scheduler.store, "release_abandoned_conversations", release)
    monkeypatch.setattr(scheduler.asyncio, "sleep", stop)
    try:
        asyncio.run(scheduler.run_scheduler(None, SimpleNamespace(publish=publish), 30))
    except asyncio.CancelledError:
        pass
    assert asked == [scheduler.store.CLAIM_LEASE_SECONDS]
    assert published == [ConversationClosed(*waiting), ConversationClosed(*abandoned)]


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
