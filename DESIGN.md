# Design (draft)

## 1. Architecture

![Implemented architecture](docs/diagrams/01-implemented-architecture.png)

**What we built:** one Python program in one container, plus Postgres.

The program has six parts (modules). They never call each other directly. Instead, a
module posts an event ("this just happened") on an in-memory event bus, and the modules
that care about it react. The topics are the same ones the Kafka version would use, so
this design can grow into the one in diagrams
[02](docs/diagrams/02-target-microservices-kafka.png),
[03](docs/diagrams/03-target-at-scale.png) and
[04](docs/diagrams/04-target-kafka-event-flow.png).

### How data flows

1. **Ingest** accepts the phones' TCP connections (port 9000). It cuts the incoming bytes
   into frames, checks each frame's CRC, and posts every good frame to `frames`.
2. **Processor** reads `frames`, drops duplicates, and saves the frames to Postgres in
   batches.
   - After 5 s without audio, it posts `conversation-closed`.
   - After `QUIET_SECONDS` (about 20 s) with no frames at all, it posts `day-closed`. A
     working phone sends a sensor reading every second, so only a phone that has really
     stopped goes quiet.
3. **Transcription** reads `conversation-closed`, sends that audio to the provided
   transcriber, saves the text, and posts `transcript-ready`.
4. **Summary** reads `day-closed` and `transcript-ready`. Once a day is closed and all its
   transcripts are in, it builds the report and saves it.
5. **Scheduler** runs every minute as a safety net. It finds work that got stuck (a day
   never closed, a lost event) and posts the event again. After a restart, it recreates the
   work that was only in memory.
6. **API** answers `GET`/`POST /v1/summary` over HTTPS (port 8000): `404` for an unknown
   device or date, `202` while the day is still being processed, and `200` with the report.

The event bus has a small interface: `publish(topic, event)` and
`subscribe(topic, handler)`. To move to Kafka, only that interface's code changes, and each
module becomes its own container.

### Events

| Topic | Posted by | Read by | Example |
|---|---|---|---|
| `frames` | Ingest | Processor | one audio or sensor frame, or "a corrupt frame was seen" |
| `conversation-closed` | Processor | Transcription | "device 1 talked 07:05:00 → 07:06:02" |
| `transcript-ready` | Transcription | Summary | "text saved for device 1, 07:05:00" |
| `day-closed` | Processor, Scheduler | Summary | "device 1, 2026-03-14, ended at version 42" |

### Data formats

| Where | Format | Who defined it |
|---|---|---|
| Phone → Ingest | Binary frames: 20-byte header, payload, CRC-32 | The challenge (`SPEC.md`) |
| Between modules | Python objects on the in-memory bus (protobuf once it is Kafka) | Us |
| API → validator | JSON summary | The challenge (`CONTRACT.md`) |

### Postgres tables

| Table | Holds | Unique key |
|---|---|---|
| `audio_frames` | identity, timestamp, date, 640 bytes of audio | (device, boot, seq) |
| `sensor_frames` | identity, timestamp, date, heart rate, steps, acceleration, temperature | (device, boot, seq) |
| `link_counters` | duplicates and corrupt frames per device per day | (device, date) |
| `device_days` | status (OPEN, CLOSED, REPORTED), version, time of the last frame | (device, date) |
| `conversations` | start, end, transcript, status (PENDING, IN_PROGRESS, DONE) | (device, start) |
| `reports` | the summary JSON, one row per version | (device, date, version) |

`seq` is always the unwrapped seq (see section 3). `date` is the UTC date of the frame's
own timestamp.

## 2. Choices

| We chose | Because | Instead of |
|---|---|---|
| One program with event-driven modules now, Kafka microservices later | Correct numbers on an unseen day matter most, and time is short. The modules and events already match the Kafka design, so the upgrade changes only how events travel | Full microservices now (no time left for stage 2); memory only (lost on a crash); a plain program without events (no clean way to split it later) |
| Postgres as the source of truth; events are only notifications | Events in memory are lost on a crash. Since every fact is in Postgres, the Scheduler can rebuild lost work from it | Trusting the in-memory bus to keep events |
| A queue with a size limit between Ingest and Processor | If Processor falls behind, Ingest stops reading and TCP slows the phone down. Nothing is lost and memory stays small | A queue without a limit (memory grows until it runs out) |
| Close a day when the phone goes quiet, with the Scheduler as backup | Each phone finishes at its own time, and the validator waits only 10 minutes after the stream ends | A job at midnight (hours too late, and one time does not fit every phone) |
| One byte buffer per connection | A frame cut off by a disconnect must not be glued to the next connection's bytes | One buffer per device |
| Duplicates found by frame identity `(device, boot, type, seq)` | Resends and reordering make arrival order meaningless | Comparing arrival order or raw bytes |
| The program serves HTTPS itself | The validator reaches one container, so no separate gateway is needed | A gateway (useful only once there are several services, see 02) |

**Certificates:** we create our own certificate authority (CA) and use it to sign a
certificate for the name `backend`. We commit `certs/ca.pem`, `certs/server.pem` and
`certs/server-key.pem`, but never the CA's private key. TLS 1.2 is the minimum. A public CA
(such as Let's Encrypt) cannot be used, because `backend` is a private name that exists only
inside Docker; companies use a private CA for internal services in the same way.

![Private CA](docs/diagrams/06-private-ca.png)

| File | Like | Made from | Secret? | Goes to | Used |
|---|---|---|---|---|---|
| `ca-key.pem` | stamp machine | random numbers | yes | deleted | once, to stamp |
| `ca.pem` | picture of the stamp | `ca-key.pem`'s public half, stamped by itself | no | validator | every connection, to check |
| `server-key.pem` | fingerprint | random numbers | yes | backend | every connection, to prove |
| `server.pem` | passport | `server-key.pem`'s public half + "backend", stamped by `ca-key.pem` | no | backend | every connection, shown |

`scripts/gen-certs.sh` makes these in one go and deletes the CA's key at the end.

- **Keys:** a private half is made from random numbers, and the public half is calculated
  from it. You cannot work back from the public half to the private one.
- **Stamp:** the document's fingerprint (SHA-256), signed with a private half.
- **Check:** the matching public half turns the stamp back into the fingerprint. If it equals
  the document's own fingerprint, the stamp is genuine.
- **On every connection** the validator makes two checks: the stamp on `server.pem` is checked
  with `ca.pem` (is the passport genuine?), and the backend signs fresh random data with
  `server-key.pem`, checked with `server.pem` (is it the real owner?).

## 3. Inconsistencies in the stream

TODO: confirm each one against the real stream once the parser runs.

| Problem | How we spot it | What we do |
|---|---|---|
| Junk bytes between frames | No valid header at that spot | Skip ahead to the next `5A A5` with a sensible header |
| Corrupt frame (flipped bits) | Header looks fine, CRC does not match | Drop it, count it in `corrupt_dropped` |
| Frame cut off by a disconnect | The connection ends mid-frame | Drop it, do not count it |
| Frame sent twice after a reconnect | Its identity is already stored | Drop it, count it in `duplicates_dropped` |
| Frames out of order | Timestamps and seq go backwards | Sort by identity and timestamp, never by arrival |
| Lost frames | seq jumps within one boot | Report the jump as a gap |
| Reboot | New `boot_id`, seq restarts, steps reset to 0 | Count it in `reboots`; add up the last step value of each boot |
| seq wraps from 65535 to 0 | seq suddenly drops | Unwrap it: count on to 65536, 65537 and so on |
| "No reading" values | Heart rate `255`, temperature `-32768` | Leave them out of min, max and average |
| Firmware v1 has no temperature | Version byte is 1, sensor payload is 9 bytes | Return `temperature_c: null` |
| A new connection before the old one is fully read | Two connections from one device at once | Separate buffers per connection, then order by identity |

## 4. Failure recovery and observability

### When something breaks

- **The program crashes or restarts.** Docker starts it again. Phones reconnect and resend
  their last frames, and duplicates are dropped. Everything saved is still in Postgres. Only
  the events in memory are lost, so on startup the Scheduler rebuilds them from Postgres.
- **What a crash can lose.** Frames that arrived but were not saved yet: one batch, under a
  second of data. The phones' resend covers part of it. We never close a phone connection
  ourselves, because every reconnect resends data and would inflate the duplicate count.
- **Postgres restarts.** Its data is on a Docker volume. The program reconnects and retries.
- **A day never gets closed** (say, a crash while its timer was running). The Scheduler finds
  it and posts `day-closed`. A second `day-closed` for the same day does nothing.
- **The Scheduler itself stays cheap and safe.** Each run is a few small, indexed queries
  that usually find nothing. It only acts on work stuck far longer than normal, never touches
  a transcription that is still running (each one records when it was picked up), and
  handles at most a fixed number of items per run.

### Days, versions and late data

- **A day can be reopened.** If frames arrive for a day that is already closed, Processor
  opens it again, the API answers `202` again, and when the phone goes quiet the report is
  rebuilt. A rebuild takes well under a second, and existing transcripts are reused.
- **Data that arrives while the report is being built.** Every save of new frames raises the
  day's version number, and `day-closed` carries the version it saw. Summary saves the report
  only if the version has not changed; otherwise it throws the report away and waits for the
  next `day-closed`. (This is called optimistic concurrency control.) The API answers `200`
  only when the report's version matches the day's version.
- **The end of a day comes from the data, not the clock.** The test replays 2026-03-14 at 768×
  speed, so a timer at real midnight would make no sense. The 20 s quiet time is longer than
  the 5 s that ends a conversation, so a day never closes in the middle of one.
- **Assumption about midnight:** each frame belongs to the UTC date of its own timestamp. A
  conversation that crosses midnight is split between the two days.

### Logging

![Logging](docs/diagrams/05-logging.png)

- **Format:** every module writes one JSON object per line to stdout. The level comes from
  `LOG_LEVEL`.
- **Where it goes:** Docker collects it. Read it with `docker compose logs -f backend`. At
  scale, a log shipper (such as Fluent Bit) sends the same lines to a central store (such as
  Loki or ELK), with no code change.
- **What we log:** summaries only, never one line per frame. That means connections opened
  and closed, batches saved, duplicates found, events posted, days closed, transcription
  requests and retries, and API requests with the reason for every `202`.
- **Finding a wrong number:** every line has the module, `device_id` and `date`. Follow the
  device through the logs, check its rows in Postgres, and rebuild its report.

## 5. Stage 2: transcription

- **How audio gets there:** when `conversation-closed` arrives, Transcription loads that
  conversation's audio frames in order, fills gaps with silence, and sends the audio with a
  `Content-Length` header. Anything longer than 300 s is split.
- **When the transcriber is busy:** we send only a few requests at a time (its queue holds 8).
  On a `503`, we wait for the time in `Retry-After` and try again.
- **When the transcriber restarts:** the request fails, the conversation is still marked as
  not done in Postgres, and it is sent again. That is safe, because the same audio always
  gives the same text.
- **Before answering 200:** Summary waits until every conversation of the day has its
  transcript, because the validator scores the first `200` it gets.

## 6. Limits

TODO, once built. Known so far:

- **One program on one machine.** A crash stops everything until Docker restarts it. Next
  step: the Kafka version in [02](docs/diagrams/02-target-microservices-kafka.png), then
  [03](docs/diagrams/03-target-at-scale.png) for 10,000+ phones.
- **Events live in memory.** After a crash they are rebuilt from Postgres, which takes a
  little time.
- **Audio is stored in Postgres.** At scale it would move to object storage, or be deleted
  once transcribed to keep less personal data.
- **`QUIET_SECONDS` is tuned for the fast test replay.** With real phones, a day would close at
  midnight UTC plus a grace period, with the quiet timer as a fallback.

## 7. Tools

TODO. Claude Code (an AI assistant) for reading the challenge code, discussing the design,
drawing the diagrams and drafting code. Every part was reviewed and can be explained.
