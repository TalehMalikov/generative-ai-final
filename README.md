# Wearable Backend

Reads the raw TCP streams of the wearers' phones, repairs them, and serves each wearer's day
as JSON over HTTPS. How it works and why: [DESIGN.md](DESIGN.md). The challenge brief:
[docs/challenge/](docs/challenge/README.md).

## Run

Needs Docker with Compose 2.20 or later and at least 4 GB of memory for Docker. On Windows,
use WSL 2.

```
docker compose up --build backend     # backend + Postgres
docker compose run --rm emulator      # in a second terminal: streams the practice day (~90 s)
docker compose run --rm validator     # checks every number
docker compose down -v                # start from empty before the next run
```

Settings are in [.env.example](.env.example); copy it to `.env` to change any of them.
Logs: `docker compose logs -f backend`.

## Certificates

`certs/` holds our certificate authority (`ca.pem`) and the backend's certificate for the name
`backend` (`server.pem`, `server-key.pem`). To make new ones: `bash scripts/gen-certs.sh`.

## Tests

```
docker compose run --rm emulator --out /raw    # once: saves the practice day's bytes to raw/
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

In Git Bash on Windows, start the first command with `MSYS_NO_PATHCONV=1` so `/raw` is not
turned into a Windows path. Without `raw/`, the tests against the practice day are skipped.
