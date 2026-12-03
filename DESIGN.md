# Design (draft)

## 1. Architecture

![Implemented architecture](docs/diagrams/01-implemented-architecture.png)

One Python program in one container, plus Postgres. Its six modules never call each other:
they post events on an in-memory event bus and react to the ones they need.

1. **Ingest** reads the phones' bytes (port 9000), cuts them into frames, checks each CRC,
   and posts them to `frames`.
2. **Processor** drops duplicates and saves frames to Postgres in batches. It posts
   `conversation-closed` after 5 s without audio, and `day-closed` after `QUIET_SECONDS`
   (about 20 s) with no frames at all. A working phone sends a sensor frame every second, so
   only a finished phone goes quiet.
3. **Transcription** sends each finished conversation to the transcriber and posts
   `transcript-ready`.
4. **Summary** builds the day's report once the day is closed and every transcript is in.
5. **Scheduler** runs every minute and re-posts any event that got lost.
6. **API** serves `/v1/summary` over HTTPS (port 8000): `404` unknown, `202` still working,
   `200` with the report.

Data comes in as the binary frames of [`SPEC.md`](docs/challenge/SPEC.md) and goes out as the JSON of [`CONTRACT.md`](docs/challenge/CONTRACT.md).
Between modules, events are plain Python objects. Postgres holds the frames, the device-days
(status, version, duplicate and corrupt counters) and the reports.

![Docker setup](docs/diagrams/07-docker-setup.png)

## 2. Choices

- **A modular monolith now, Kafka microservices later.** Correct numbers on an unseen day
  matter most. The modules and events already match the Kafka design
  ([02](docs/diagrams/02-target-microservices-kafka.png),
  [04](docs/diagrams/04-target-kafka-event-flow.png)), so the upgrade only changes how events
  travel. *Rejected:* full microservices now (no time left for stage 2); memory only (lost on
  a crash).
- **Postgres is the source of truth; events are only notifications.** Lost events can always
  be rebuilt from it.
- **A size-limited queue between Ingest and Processor.** If Processor falls behind, Ingest
  stops reading and TCP slows the phone down; nothing is lost and memory stays small.
- **A day closes when the phone goes quiet,** with the Scheduler as backup. *Rejected:* a job
  at midnight (too late for the 10-minute validator, and one time does not fit every phone).
- **One byte buffer per connection,** so a frame cut off by a disconnect is never glued to the
  next connection's bytes.
- **Duplicates are found by identity** `(device, boot, type, seq)`, never by arrival order.
- **Our own certificate authority,** because `backend` is a private name no public CA would
  sign. The CA's key is deleted after use.

![Private CA](docs/diagrams/06-private-ca.png)

## 3. Inconsistencies in the stream

![Frame parser](docs/diagrams/08-frame-parser.png)

All confirmed on the practice day: every Stage 1 number matches `truth.json` within the
validator's tolerances (`backend/tests/test_frames.py`, `backend/tests/test_report.py`).

| Problem | How we spot it | What we do |
|---|---|---|
| Junk bytes | No valid header there | Skip to the next `5A A5` with a sensible header |
| Corrupt frame | Header fine, CRC wrong | Drop it, count in `corrupt_dropped` |
| Corrupt frame whose header was hit too | Its device or time does not match the valid frames on its connection | Drop it, not counted (the contract counts only intact headers) |
| Frame cut off by a disconnect | Connection ends mid-frame | Drop it, not counted |
| Resent frame | Identity already stored | Drop it, count in `duplicates_dropped` |
| Out of order | Timestamps or seq go backwards | Sort by identity and timestamp |
| Lost frames | seq jumps within a boot | Report as a gap |
| Reboot | New `boot_id`, seq and steps restart | Count it; add each boot's last steps |
| seq wraps 65535 → 0 | seq suddenly drops | Unwrap it |
| "No reading" values | Heart rate `255`, temperature `-32768` | Leave out of the stats |
| Firmware v1 | 9-byte sensor payload | `temperature_c: null` |

## 4. Failure recovery and observability

- **A crash:** Docker restarts the backend. Phones reconnect and resend, and duplicates are
  dropped. Saved data is in Postgres; on startup the Scheduler rebuilds lost events from it.
- **Tested** on the practice day:
  - backend restarted after the stream: reports intact, validator 151/151;
  - Postgres restarted mid-stream: one batch retried, validator 151/151;
  - backend restarted mid-stream: nothing lost (every unique count, gap, conversation and
    sensor value exact, 146/151), but `duplicates_dropped` and `corrupt_dropped` come out higher,
    because each phone resends at least its last 8 MB when its connection drops. By the
    contract those frames really were received twice.
- **Late data:** reopens the day; the API answers `202` until the report is rebuilt.
- **Data arriving while a report is built:** every save raises the day's version, and a report
  is kept only if the version did not change in the meantime.
- **End of day comes from the data,** not the clock. Each frame belongs to the UTC date of its
  own timestamp, so a conversation crossing midnight is split (our assumption).

![Logging](docs/diagrams/05-logging.png)

Every line is JSON with the module, `device_id` and `date`. To find a wrong number, follow
the device through `docker compose logs -f backend`, check its rows in Postgres, and rebuild
its report.

## 5. Stage 2: transcription

![Transcription](docs/diagrams/09-transcription.png)

- **How audio gets there:** Processor spots a conversation ending (any frame more than 5 s past
  the last audio) while the stream is still arriving, saves a PENDING job, and posts
  `conversation-closed`. Transcription claims the job, loads its frames, fills lost frames with
  silence, and sends the PCM with a `Content-Length`; anything over 300 s is split.
- **Busy or restarting transcriber:** two workers, well under its queue of 8. On `503` they
  wait `Retry-After`; on a dropped connection they wait and send again. The job stays claimed
  meanwhile, and after a backend restart unfinished jobs go back to PENDING. Sending twice is
  safe: the same audio always gives the same text.
- **Conversations decided at day end:** Summary recomputes the conversations from all the day's
  frames and matches them to the jobs (start and end within 1 s); any without a job gets one.
- **Waiting for every transcript:** the validator scores the first `200`, so Summary answers
  `202` until all are in. It never waits more than `TRANSCRIPT_WAIT_SECONDS` (7 min) after the
  day closes; then the report is served with the missing transcripts as `null`. The backend only
  needs the transcriber started, not healthy, so stage 2 can never stop stage 1.
- **Tested** on the practice day: all 27 conversations were found while streaming; the validator
  passed both stages 31 s after the stream ended (word error rate at most 0.058, limit 0.25).

## 6. Limits

TODO, once built. Known so far:

- One program on one machine. Next step: the Kafka version
  ([02](docs/diagrams/02-target-microservices-kafka.png)), then
  [03](docs/diagrams/03-target-at-scale.png) for 10,000+ phones.
- A backend crash mid-stream inflates the duplicate and corrupt counts (section 4). Fixing it
  needs the phones to wait for an acknowledgement before forgetting data, a protocol change.
- Audio is stored in Postgres; at scale it moves to object storage, or is deleted once
  transcribed.
- `QUIET_SECONDS` is tuned for the fast test replay; with real phones, days would close at
  midnight UTC plus a grace period.

## 7. Tools

TODO. Claude Code (an AI assistant) for reading the challenge code, discussing the design,
drawing the diagrams and drafting code. Every part was reviewed and can be explained.
