# The Kafka version

After the submission I rebuilt the backend on the `kafka` branch as the Kafka microservices
from the target diagrams ([02](docs/diagrams/02-target-microservices-kafka.png),
[04](docs/diagrams/04-target-kafka-event-flow.png)). The modules, the stream repair rules, the
report and the tables are the ones in [DESIGN.md](DESIGN.md). What changed is how events travel,
and how several copies of a service share the work without counting anything twice.

## 1. Services

![Services](docs/diagrams/16-services-architecture.png)

Every service runs in its own container, from one image (`python -m app <service>`):

| Service | Copies | What it does |
|---|---|---|
| `backend` | 1 | nginx gateway: ends TLS for the API, passes the phones' raw TCP on to Ingest |
| `ingest` | 1 | cuts each connection's bytes into frames, posts them to `frames` |
| `processor` | 3 | saves frames in batches, closes conversations and quiet days |
| `transcription` | 2 | sends finished conversations to the transcriber |
| `summary` | 1 | builds a day's report once it is closed and every transcript is in |
| `scheduler` | 1 | re-posts lost events, hands back abandoned transcription jobs |
| `api` | 1 | `/v1/summary` and `/v1/health`, plain HTTP behind the gateway |
| `migrate` | once | creates the tables, then exits |

Next to them: Kafka 4.4 (one broker, KRaft, no ZooKeeper), Postgres 17 and the transcriber.
The services don't call each other. They talk through Kafka and Postgres only.

## 2. Topics

| Topic | Posted by | Read by (consumer group) |
|---|---|---|
| `frames` | Ingest | Processor (`processor`) |
| `conversation-closed` | Processor, Summary, Scheduler | Transcription (`transcription`) |
| `transcript-ready` | Transcription | Summary (`summary-transcripts`) |
| `day-closed` | Processor, Scheduler | Summary (`summary-days`) |

Each topic has 3 partitions and is keyed by `device_id`, so one device's events stay in order
in one partition. Events are protobuf (`backend/proto/events.proto`). The producer waits for
the broker to store each batch (`acks=all`) and never stores a retried send twice
(idempotence). If Kafka can't take frames, Ingest closes the phone's connection, and the phone
sends them again.

## 3. Offsets: where each reader remembers how far it got

![Offsets per topic](docs/diagrams/14-offsets-per-topic.png)

- **`frames`: offsets in Postgres.** The Processor saves each batch's offsets in the same
  transaction as its frames and counters (table `kafka_offsets`). If the offsets were
  committed to Kafka after the save, a crash in between would read the batch again and count
  its duplicates and corrupt frames twice. After a restart, the Processor seeks to the saved
  offsets.

  ![Offsets in Postgres](docs/diagrams/13-kafka-offsets.png)

- **The other three: offsets in Kafka**, committed after the work. Doing that work twice is
  harmless: a transcription job is claimed by one worker at a time, Summary checks the day's
  status and version, and the Scheduler re-posts anything lost.

## 4. Three Processors

Kafka splits the `frames` partitions between the Processor copies. When a copy starts, stops
or crashes, Kafka moves partitions between them (a rebalance). Four things keep that handover
exact:

1. **Offset fence.** A batch's offsets are saved only if nobody has saved past the batch's
   first offset yet (a compare-and-set, run first in the transaction, so its row lock also
   orders two saves). A copy that still holds a batch after its partition moved gets
   `AlreadySaved`, rolls back, and reads on from the saved offsets.

   ![Offset fence](docs/diagrams/17-offset-fence.png)

2. **The old owner finishes its save.** When Kafka takes partitions away, the copy waits up to
   5 s for the batch it is saving. Kafka only hands the partitions on after that, so the new
   owner starts after the batch instead of throwing a batch away.
3. **Nothing read before the seek.** aiokafka starts fetching a new partition *before* our
   callback has loaded its saved offset from Postgres, so the first reads come from offset 0.
   Until every partition is moved to its saved offset, the reader drops what it reads. In the
   crash test that was 7,700 and 10,000 old frames in two handovers. Without this, they reached
   the seq counters before the fence refused the batch.

   ![Handover](docs/diagrams/18-handover.png)

4. **Conversation state moves with the device.** Where each device's conversation stands
   (open since when, last audio, last closed conversation) is saved with the frames, in table
   `conversation_state`. The new owner loads it, so a conversation that spans a handover keeps
   its real start. Before this, a handover in the middle of one created a 33 s partial job that
   was transcribed for nothing.

   ![Conversation state](docs/diagrams/19-conversation-state.png)

The seq counters work the same way: on every handover, each copy reloads the highest saved seq
of every stream.

## 5. Two Transcription workers

![Transcription lease](docs/diagrams/20-transcription-lease.png)

- A worker claims a job (`PENDING` → `IN_PROGRESS`), which adds 1 to the job's `attempt`.
- While it works, it renews the claim every 10 s (a heartbeat).
- The Scheduler hands back jobs not renewed for 60 s (the lease) and posts them again, so a
  crashed worker's job is picked up within about 90 s.
- The result is saved only if `attempt` is still the worker's own (a fencing token). A worker
  that was cut off from Postgres, and lost its job to another, can't overwrite the new result.

Each copy has one reader with two workers, not a reader per worker. Partitions are skewed (see
section 7), and one reader per worker would leave one of them idle.

## 6. Crash tests

`bash scripts/crash-test.sh [service] [copy]` streams the practice day, kills the service with
SIGKILL once 50,000 frames are saved, starts it again 15 s later, and runs the validator.
`[copy]` kills only one copy, e.g. `processor 2`.

| Killed | Stage 1 | Stage 2 | Jobs |
|---|---|---|---|
| one Processor (`processor 2`) | 151/151 | 27/27 | 27 |
| all 3 Processors | 151/151 | 27/27 | 27 |
| one Transcription worker (`transcription 1`) | 151/151 | 27/27 | 27 |
| Summary | 151/151 | 27/27 | 27 |
| Ingest | 145/151 | 27/27 | 30 |

- **One Processor:** the other two took over its partition. The new owners dropped thousands
  of early reads (section 4), and no batch was refused by the fence.
- **All 3 Processors:** while they were down, the phones kept streaming into Kafka (76,064 →
  144,327 frames in 15 s) while the saved count stayed at 56,432. After the restart they read
  on from the saved offsets, and Kafka and Postgres ended equal at 250,234 frames.
- **One Transcription worker:** it held 2 jobs. The Scheduler handed both back after the lease
  ran out, and the other worker did them as attempt 2.
- **Ingest:** only `duplicates_dropped` and `corrupt_dropped` are off (device 1: 11,358 instead
  of 40). When its connection drops, a phone sends at least its last 8 MB again, and by the
  contract those frames really did arrive twice. The submitted version has the same result,
  and Kafka can't help, since the resend happens before Ingest. The 3 extra jobs are explained
  in section 7.

## 7. Limits

- **One Kafka broker.** Its topics have one replica, so losing its disk loses whatever was not
  read yet. Next: 3 brokers, replication factor 3, `min.insync.replicas=2`.
- **Partition skew.** Devices 2 and 3 hash to the same `frames` partition and partition 1 is
  empty, so one Processor sits idle. With many devices it evens out. Kafka scales readers by
  partitions, so the topic needs more partitions than readers.
- **Every copy pauses during a rebalance.** In aiokafka's rebalance, every copy gives up all
  its partitions before any are handed out, so a handover stops the whole group for a moment.
- **Ingest, Summary, Scheduler and API run one copy each.** Summary locks the day's row while
  it builds a report, and a second Scheduler would only post some events twice, so both should
  take more copies, but I haven't tested that. More Ingest copies behind the gateway would work
  for new connections, but I haven't tested a phone that reconnects to a different copy.
- **An Ingest outage closes the days early.** Ingest was down for more than `QUIET_SECONDS`
  (20 s), so every phone's day closed. Summary then gave the conversation the outage cut off
  its own job (e.g. 6.2 s of a 48.3 s one), and once the phones were back, the day reopened and
  the whole conversation got another. The reports were right, but the transcriber did up to 3
  extra jobs. With real phones, a day would close at midnight UTC plus a grace period
  ([DESIGN.md](DESIGN.md), section 6), which a short outage doesn't reach.
- **Waiting jobs are re-posted every 30 s.** The transcriber handles one request at a time, so
  jobs wait as `PENDING` for minutes, and the Scheduler posts them again each run. It is
  harmless, since a job is claimed once, but it is noise in the logs.
- The limits in [DESIGN.md](DESIGN.md) (section 6) about authentication, audio in Postgres and
  the single transcriber still apply.
