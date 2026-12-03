# Design

## 1. Architecture

![Implemented architecture](docs/diagrams/01-implemented-architecture.png)

The backend is one Python program in one container, next to a Postgres database. Inside it
are six modules. They don't call each other: each one publishes events to an in-memory event
bus and listens to the events it needs.

1. Ingest accepts the phones' TCP connections on port 9000. It cuts the bytes into frames,
   checks each CRC and publishes the frames on `frames`.
2. Processor drops duplicates and saves frames to Postgres in batches. When audio stops for
   more than 5 s, it publishes `conversation-closed`. When a phone sends nothing for
   `QUIET_SECONDS` (20 s), it publishes `day-closed`. A running phone sends a sensor frame
   every second, so only a phone that has finished goes quiet.
3. Transcription sends each finished conversation to the transcriber and publishes
   `transcript-ready`.
4. Summary builds the day's report once the day is closed and every transcript is in.
5. Scheduler runs every 30 s and publishes again any event that got lost.
6. API serves `/v1/summary` over HTTPS on port 8000. It answers 404 for an unknown device or
   day, 202 while the report is being built, and 200 with the report.

The same thing as one run, from the wearable to the report:

![Big picture](docs/diagrams/11-big-picture.png)

Frames come in as described in [`SPEC.md`](docs/challenge/SPEC.md) and reports go out as
described in [`CONTRACT.md`](docs/challenge/CONTRACT.md). Postgres keeps the frames, one row
per device and day (status, version, duplicate and corrupt counts), and the reports.

![Docker setup](docs/diagrams/07-docker-setup.png)

## 2. Choices

I built a modular monolith and kept Kafka microservices as the next step. With the deadline,
getting the numbers right on an unseen day mattered more than splitting the code into
services. The modules and topics are the same as in the Kafka design
([02](docs/diagrams/02-target-microservices-kafka.png),
[04](docs/diagrams/04-target-kafka-event-flow.png)), so moving to Kafka changes how events
travel, not the logic. I didn't build microservices now because there would have been no time
left for stage 2. I didn't keep the data only in memory because a crash would lose it.

Postgres is the source of truth and events are only notifications. If an event is lost, the
Scheduler rebuilds it from the tables.

The queue between Ingest and Processor has a fixed size. If Processor falls behind, Ingest
stops reading and TCP makes the phone wait. Nothing is lost and memory stays small.

A day closes when the phone goes quiet, with the Scheduler as a backup. I didn't use a job at
midnight because the validator only waits 10 minutes, and one fixed time doesn't fit every
phone.

Each connection has its own byte buffer, so a frame cut off by a disconnect is never glued to
the bytes of the next connection.

A duplicate is a frame whose identity (device, boot, type, seq) is already saved. Arrival
order is never used for this.

I made my own certificate authority, because `backend` is a private name that no public CA
would sign. The script deletes the CA's private key right after it signs the server
certificate.

![Private CA](docs/diagrams/06-private-ca.png)

## 3. Inconsistencies in the stream

![Frame parser](docs/diagrams/08-frame-parser.png)

I checked every rule against the practice day. All stage 1 numbers match `truth.json` within
the validator's tolerances (`backend/tests/test_frames.py`, `backend/tests/test_report.py`).

![Test run](docs/diagrams/10-test-run.png)

| What I found | How I detect it | What I do |
|---|---|---|
| Junk bytes | No valid header | Skip to the next `5A A5` with a sensible header |
| Corrupt frame | Header fine, CRC wrong | Drop it and count it in `corrupt_dropped` |
| Corrupt frame with a damaged header | Its device or time doesn't match the valid frames on the same connection | Drop it without counting (the contract only counts intact headers) |
| Frame cut off by a disconnect | The connection ends in the middle of it | Drop it without counting |
| Resent frame | Its identity is already saved | Drop it and count it in `duplicates_dropped` |
| Out of order | Timestamps or seq go backwards | Sort by identity and timestamp |
| Lost frames | seq jumps within a boot | Report a gap |
| Reboot | New `boot_id`, seq and steps start again | Count it, and add up each boot's last step count |
| seq wraps 65535 → 0 | seq suddenly drops | Unwrap it |
| "No reading" values | Heart rate `255`, temperature `-32768` | Leave them out of the stats |
| Firmware v1 | 9-byte sensor payload | `temperature_c: null` |

## 4. Failure recovery and observability

If the backend crashes, Docker restarts it. The phones reconnect and send their recent data
again, and the duplicates are dropped. Everything already saved is in Postgres, and on startup
the Scheduler publishes again any event that was lost.

I tested three crashes on the practice day:

- Backend restarted after the stream: the reports were still there, validator 151/151.
- Postgres restarted in the middle of the stream: one batch was retried, validator 151/151.
- Backend restarted in the middle of the stream: no data was lost, validator 146/151. Every
  unique count, gap, conversation and sensor value was right. Only `duplicates_dropped` and
  `corrupt_dropped` came out higher, because each phone sends at least its last 8 MB again
  after a disconnect. By the contract, those frames really did arrive twice.

Late data reopens the day, and the API answers 202 until the new report is built. If data
arrives while a report is being built, the day's version goes up, and the report is only saved
if the version didn't change.

The end of a day comes from the data, not the clock. Each frame belongs to the UTC date of its
own timestamp, so a conversation that crosses midnight is split in two. That is my assumption,
since the contract doesn't say.

![Logging](docs/diagrams/05-logging.png)

Every log line is JSON with the module, `device_id` and `date`. To debug a wrong number, I
filter the logs for that device (`docker compose logs backend`), look at its rows in Postgres,
and rebuild its report.

## 5. Stage 2: transcription

![Transcription](docs/diagrams/09-transcription.png)

How audio reaches the transcriber: Processor notices a conversation ending while the stream is
still coming in (any frame more than 5 s after the last audio). It saves a PENDING job and
publishes `conversation-closed`. Transcription takes the job, loads its audio frames, fills
lost frames with silence, and sends the PCM with a `Content-Length`. Anything longer than
300 s is split.

When the transcriber is busy or restarting: there are two workers, well under its queue of 8.
On 503 they wait for `Retry-After`. If the connection drops, they wait and send again. After a
backend restart, unfinished jobs go back to PENDING. Sending the same audio twice is safe,
because it always gives the same text.

At the end of the day, Summary works out the conversations again from all the day's frames and
matches them to the jobs (start and end within 1 s). A conversation without a job gets one.

The validator scores the first 200 it gets, so the API answers 202 until every transcript is
in. Summary waits at most `TRANSCRIPT_WAIT_SECONDS` (7 min) after the day closes, then saves
the report with the missing transcripts as `null`. The backend only needs the transcriber to be
started, not healthy, so stage 2 can never block stage 1.

On the practice day, all 27 conversations were found while streaming. Both stages passed 31 s
after the stream ended, with a word error rate of at most 0.058 (the limit is 0.25).

## 6. Limits

- It runs as one program on one machine. Next I'd move to the Kafka version
  ([02](docs/diagrams/02-target-microservices-kafka.png)), then
  [03](docs/diagrams/03-target-at-scale.png) for 10,000+ phones.
- A backend crash in the middle of the stream inflates the duplicate and corrupt counts
  (section 4). Fixing it needs the phones to wait for an acknowledgement before they forget
  data, which is a protocol change.
- Whether a corrupt frame's header is damaged is decided by a rule of thumb: same device, and
  within 60 s of the connection's valid frames. It works on the practice day but could miscount
  on other data.
- There is one transcriber and it handles one request at a time. More phones would need more
  transcribers.
- There is no authentication. Anyone on the network can send frames or read a summary. Next: a
  certificate per phone, and API keys.
- Audio stays in Postgres forever. Next: move it to object storage, or delete it once it's
  transcribed.
- `QUIET_SECONDS` is tuned for the fast replay. With real phones, a day would close at midnight
  UTC plus a grace period.
- I only tested with the practice day, and there are no load tests yet.

## 7. Tools

- Python 3.12, with FastAPI and uvicorn for the API, asyncpg for Postgres and pytest for the
  tests.
- Postgres 17, Docker Compose, OpenSSL for the certificates, and matplotlib for the diagrams.
- Claude Code, an AI coding assistant. I used it to explain the challenge code, argue through
  the design options, and draft the code, tests and diagrams. I made the design decisions,
  reviewed everything, and checked it with the tests and the validator.
