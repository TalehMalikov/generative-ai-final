# Wearable Backend

Reads the raw TCP streams of the wearers' phones, repairs them, transcribes every
conversation, and serves each wearer's day as JSON over HTTPS. How it works and why:
[DESIGN.md](DESIGN.md). The challenge brief: [docs/challenge/](docs/challenge/README.md).

## Run

Needs Docker with Compose 2.20 or later, at least 4 GB of memory for Docker, and 8 GB of free
disk. On Windows, use WSL 2.

```
docker compose up --build backend     # backend + Postgres + transcriber
docker compose run --rm emulator      # in a second terminal: streams the practice day (~90 s)
docker compose run --rm validator     # checks every number and transcript
docker compose down -v                # start from empty before the next run
```

The first build downloads the transcriber's model (about 800 MB). Settings are in
[.env.example](.env.example); copy it to `.env` to change any of them. Logs:
`docker compose logs -f backend`.

## Tests

```
bash scripts/test.sh          # unit tests, then the whole practice day through the validator
bash scripts/test.sh unit     # only the unit tests (about 6 s)
bash scripts/test.sh e2e      # only the emulator and validator run
```

The unit tests run in the backend's own Python image, so nothing is installed locally. On
Windows, run the script from Git Bash or WSL.

![Test run](docs/diagrams/10-test-run.png)

## Certificates

`certs/` holds our certificate authority (`ca.pem`) and the backend's certificate for the name
`backend` (`server.pem`, `server-key.pem`). To make new ones: `bash scripts/gen-certs.sh`.
