# Wearable platform

A wearable records voice and body sensors all day. This platform takes the phones' raw TCP
streams, repairs them, turns every conversation into text, and puts an AI assistant on top: ask
about a wearer's day and get a short answer that quotes and cites the transcript, checked before
it is shown.

- How it works, start to end, and what was learned: [PAPER.md](PAPER.md) (MPCS 57200 Generative AI).
- The assistant in detail, with its evaluation: [AI.md](AI.md).
- The final project report (PDF): [docs/final-project/report.pdf](docs/final-project/report.pdf).
- The website, running: http://wearable.tmalikov.com

![Architecture](architecture.png)

## Requirements

- Git
- Docker with Compose 2.20 or later, 4 GB of memory and 8 GB of free disk for Docker
- On Windows: Docker Desktop (WSL 2) and Git Bash. Don't clone into OneDrive.

## Demo in one command

```
cp .env.example .env       # then set OPENAI_API_KEY
bash scripts/demo.sh       # the backend, the sample day, the assistant and the website
```

It opens http://localhost:8501 when everything is ready. The first time it streams the sample
day and checks it (about 5 minutes); after that it keeps what is saved (under a minute).
`bash scripts/demo.sh fresh` starts again from an empty database. The steps it runs are below.

## Public link

A Cloudflare quick tunnel puts the website on the internet, so a visitor needs only a browser.
It runs as one more container, needs no account or domain, and opens no port on this machine.
The site stays up only while this machine and Docker run, and the address changes each time
the tunnel starts; http://wearable.tmalikov.com forwards to the current address. Setting
`UI_PASSWORD` in `.env` adds a password screen:

```
bash scripts/publish.sh        # start the link and print its address
bash scripts/publish.sh stop   # take it down
```

## Run

The emulator, the transcriber and the sample day (`tools/` and `data/`) come from a hiring
challenge and are not in this repository. With them in place:

```
git clone https://github.com/TalehMalikov/generative-ai-final.git
cd generative-ai-final
docker compose up --build -d backend
```

This starts Kafka, Postgres, the transcriber and every service: the gateway, Ingest,
3 Processors, 2 Transcription workers, Summary, the Scheduler and the API. It returns once
Ingest and the API are healthy. The first build takes a few minutes, since it downloads
Kafka, Postgres and the transcriber's model.

Then, in a second terminal:

```
docker compose run --rm emulator     # streams the sample day, stops by itself (~90 s)
docker compose run --rm validator    # checks every summary and transcript
```

When you're done, run `docker compose down -v`. It deletes the database and Kafka's data, so
the next run starts empty.

## The website and the AI assistant

Once the sample day has been streamed (above), so there are transcripts:

```
cp .env.example .env                 # then set OPENAI_API_KEY (and/or ANTHROPIC_API_KEY)
docker compose up --build -d ui      # the indexer, the assistant and the website
```

Open http://localhost:8501. Its pages: the project at a glance, **Live** (the sample day
replayed in the browser, no wearable needed), **Ask** (the assistant), how AI was used, and the paper. To score the assistant:
`python eval/run.py openai` (writes `eval/results.md`).

The live page plays `frontend/replay.json`, the sample day's real numbers. After a new run,
`python scripts/build-replay.py` reads them from Postgres again.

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

- `platform` (the latest; `main` is the same): the backend with the AI assistant and the website.
- `kafka`: the backend alone, as Kafka services.
- `backend`: the first version, one Python program.
