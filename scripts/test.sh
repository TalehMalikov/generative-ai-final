#!/usr/bin/env bash
# Runs the tests: the unit tests, then the whole practice day through the real
# emulator and validator, from an empty database.
# Usage: bash scripts/test.sh [unit|e2e]   (no argument runs both)
set -euo pipefail

# Windows: stop Git Bash from turning "/raw" and "/repo" into Windows paths.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
PYTHON_IMAGE="python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d"

step() { printf '\n==> %s\n' "$1"; }

unit_tests() {
    step "Unit tests"
    # The practice day's raw bytes, saved once, for the tests against truth.json.
    [ -f raw/device-1.bin ] || docker compose run --rm emulator --out /raw

    # Run in the backend's own pinned Python image, so nothing is installed on this machine.
    docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -v "$(pwd -W 2>/dev/null || pwd):/repo" -w /repo/backend \
        "$PYTHON_IMAGE" sh -c "pip install -q --no-cache-dir -r requirements-dev.txt && python -m pytest -q -p no:cacheprovider"
}

end_to_end() {
    # Start from empty, as the graders do. With nothing left from a last run, this only warns.
    step "Removing the last run's containers and database"
    docker compose down -v

    step "Starting the backend (the first build downloads about 800 MB)"
    docker compose up --build -d backend

    step "Streaming the practice day"
    docker compose run --rm emulator

    step "Checking the results"
    docker compose run --rm validator

    step "Done. The backend is still running: docker compose logs (one service: docker compose logs processor). Stop it: docker compose down -v"
}

case "${1:-all}" in
    unit) unit_tests ;;
    e2e) end_to_end ;;
    all) unit_tests && end_to_end ;;
    *) echo "usage: bash scripts/test.sh [unit|e2e]" >&2; exit 2 ;;
esac
