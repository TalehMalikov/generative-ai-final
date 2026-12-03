# Wearable Backend

Takes the phones' raw TCP streams, repairs them, transcribes the conversations, and serves
each device's day as JSON over HTTPS. How it works: [DESIGN.md](DESIGN.md). The scaled
architecture (Kafka, 10,000+ phones): [docs/diagrams](docs/diagrams/README.md).

## Requirements

- Git
- Docker with Compose 2.20 or later, 4 GB of memory and 8 GB of free disk for Docker
- On Windows: Docker Desktop (WSL 2) and Git Bash. Don't clone into OneDrive.

## Run

```
git clone -b backend https://github.com/NodeGlobe/backend-challenge-v2-talehmalikov.git
cd backend-challenge-v2-talehmalikov
docker compose up --build backend
```

This starts the backend, Postgres and the transcriber. The first build downloads about
800 MB. The backend is ready when the logs show `ingest_listening`.

Then, in a second terminal:

```
docker compose run --rm emulator     # streams the practice day, stops by itself (~90 s)
docker compose run --rm validator    # checks every summary and transcript
```

When you're done, press `Ctrl+C` and run `docker compose down -v`. It deletes the database,
so the next run starts empty.

No `.env` is needed. To change a setting, copy `.env.example` to `.env`. The certificates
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
```

## Troubleshooting

- Build fails with "invalid file request" on Windows: the folder is in OneDrive. Clone it
  somewhere else, like `C:\Projects`.
- Validator keeps waiting on transcripts: the transcriber is still loading. See
  `docker compose logs transcriber`.
- Linux, the unit tests can't write to `raw/`: run them as
  `HOST_UID=$(id -u) HOST_GID=$(id -g) bash scripts/test.sh`.
- Backend logs: `docker compose logs -f backend`.

## Branches

- `backend`: the submitted code, also merged into `main`.
- `kafka`: work in progress after the submission, building the distributed version
  ([docs/diagrams](docs/diagrams/README.md)). It isn't part of the submission.
