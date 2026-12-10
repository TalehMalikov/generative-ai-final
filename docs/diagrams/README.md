# Scaling the backend

The submitted version is one Python program with an in-memory event bus (see
[DESIGN.md](../../DESIGN.md)). These diagrams were the next steps I'd take for many more phones.
The brief leaves scaling for the conversation after the challenge, so they are kept here instead
of in the write-up.

Steps 1 and 2 are now built on the `kafka` branch: see [KAFKA.md](../../KAFKA.md), with
diagrams 13 to 20 on how the copies of each service share the work. Step 3 is still a plan.

The modules, the four topics and the events stay the same in every step. Each event in
`backend/app/shared/events.py` becomes one protobuf message, so moving to Kafka changes how
events travel, not the logic.

## 1. The same modules as Kafka microservices

![Kafka microservices](02-target-microservices-kafka.png)

- Each module becomes its own service, and the in-memory bus becomes Kafka.
- A gateway ends TLS for the API and passes the phones' raw TCP on to Ingest.
- Events are kept on disk by Kafka, so a crash no longer depends on the phone resending.
- Each service can be restarted, deployed and scaled on its own.

## 2. How an event moves through the topics

![Kafka event flow](04-target-kafka-event-flow.png)

- `frames` is split into partitions by `device_id`. One device's frames always land in the
  same partition, so they stay in order and one Processor handles them.
- Processor publishes `conversation-closed` and `day-closed`, Transcription publishes
  `transcript-ready`, and Summary builds the report once all of them are in, as it does today.
- The Scheduler stays the backup: it re-sends `day-closed` for days stuck without a report.

## 3. At 10,000+ phones

![At scale](03-target-at-scale.png)

- Several copies of every service, sharing the work through Kafka's partitions.
- A Kafka cluster with replicated partitions, so losing one machine loses no events.
- Postgres with read replicas for the API, and audio moved to object storage (S3).
- Several transcribers, since one handles a single request at a time.
- Logs shipped to a central log store instead of `docker compose logs`.
