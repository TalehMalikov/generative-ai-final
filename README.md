# Wearable Backend

Takes the phones' raw TCP streams, repairs them, transcribes the conversations, and serves
each device's day as JSON over HTTPS. How it works: [DESIGN.md](DESIGN.md).

This is the Kafka version, built after the submission: the same backend as Kafka
microservices, with several copies of the Processor and Transcription. How they share the work:
[KAFKA.md](KAFKA.md). The submitted version is on the `backend` branch.

On top of it is an AI assistant: ask about a wearer's day and get a short answer that cites the
transcript excerpts it used, checked before it is shown. How it works and how well it does:
[AI.md](AI.md).

## Requirements

- Git
- Docker with Compose 2.20 or later, 4 GB of memory and 8 GB of free disk for Docker
- On Windows: Docker Desktop (WSL 2) and Git Bash. Don't clone into OneDrive.

## Run

```
git clone https://github.com/TalehMalikov/wearable-platform.git
cd wearable-platform
docker compose up --build -d backend
```

This starts Kafka, Postgres, the transcriber and every service: the gateway, Ingest,
3 Processors, 2 Transcription workers, Summary, the Scheduler and the API. It returns once
Ingest and the API are healthy. The first build takes a few minutes, since it downloads
Kafka, Postgres and the transcriber's model.

Then, in a second terminal:

```
docker compose run --rm emulator     # streams the practice day, stops by itself (~90 s)
docker compose run --rm validator    # checks every summary and transcript
```

When you're done, run `docker compose down -v`. It deletes the database and Kafka's data, so
the next run starts empty.

## The AI assistant

Once the practice day has been streamed (above), so there are transcripts:

```
cp .env.example .env                 # then set OPENAI_API_KEY (and/or ANTHROPIC_API_KEY)
docker compose up --build -d ui      # the indexer, the assistant and the web UI
```

Open http://localhost:8501. To score it: `python eval/run.py openai` (writes `eval/results.md`).

No `.env` is needed for the backend itself. To change a setting, copy `.env.example` to `.env`. The certificates
are already in `certs/`.

## Try the API

```
curl --ssl-no-revoke --cacert certs/ca.pem "https://localhost:8000/v1/summary?device_id=1&date=2026-03-14"
```

`400` bad request, `404` unknown device or day, `202` still building, `200` the report.
`--ssl-no-revoke` is only needed on Windows.

## Tests

```
bash scripts/test.sh          # unit tests, then the full run above from an empty database
bash scripts/test.sh unit     # unit tests only
bash scripts/test.sh e2e      # full run only
bash scripts/crash-test.sh processor 2   # kills one Processor mid-stream, then checks the results
```

`crash-test.sh` takes any service, and optionally which copy (without one, it kills every copy).

## Troubleshooting

- Build fails with "invalid file request" on Windows: the folder is in OneDrive. Clone it
  somewhere else, like `C:\Projects`.
- Validator keeps waiting on transcripts: the transcriber is still loading. See
  `docker compose logs transcriber`.
- Linux, the unit tests can't write to `raw/`: run them as
  `HOST_UID=$(id -u) HOST_GID=$(id -g) bash scripts/test.sh`.
- Logs of one service: `docker compose logs -f processor` (or `ingest`, `transcription`, ...).

## Branches

- `main`: the latest version, now the Kafka one.
- `backend`: the submitted code.
- `kafka`: where the Kafka microservices version was built after the submission
  ([KAFKA.md](KAFKA.md)), then merged into `main`.
