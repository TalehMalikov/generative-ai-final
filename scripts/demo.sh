#!/usr/bin/env bash
# Brings up everything for a demo: the backend, the practice day (only if nothing is saved
# yet), the indexer, the assistant and the website, then opens the website.
# Usage: bash scripts/demo.sh          keeps what is already saved (about 1 minute)
#        bash scripts/demo.sh fresh    starts from an empty database (about 5 minutes)
set -euo pipefail

# Windows: stop Git Bash from turning "/opt/..." into Windows paths.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
URL="http://localhost:8501"

step() { printf '\n==> %s\n' "$1"; }
# conversations with a transcript, 0 while the database is not up
transcripts() { docker compose exec -T postgres psql -U backend -d backend -tAc \
  "SELECT count(*) FROM conversations WHERE transcript IS NOT NULL" 2> /dev/null || echo 0; }

# the assistant needs a model key; the key is only checked for, never printed
if ! grep -qE '^(OPENAI|ANTHROPIC)_API_KEY=.+' .env 2> /dev/null; then
  echo "Set OPENAI_API_KEY (or ANTHROPIC_API_KEY) in .env first: cp .env.example .env"
  exit 1
fi

if [ "${1:-}" = "fresh" ]; then
  step "Starting from empty"
  docker compose down -v
fi

step "Starting the backend"
docker compose up --build -d backend

if [ "$(transcripts)" -eq 0 ]; then
  step "Streaming the practice day (about 90 s)"
  docker compose run --rm emulator
  step "Checking every report and transcript (waits for the transcriber)"
  docker compose run --rm validator
fi

step "Starting the indexer, the assistant and the website"
docker compose up --build -d ui
until curl -sf localhost:8200/v1/devices | grep -q device_id; do sleep 2; done

step "Ready: $URL"
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) cmd.exe //c start "" "$URL" > /dev/null 2>&1 < /dev/null ;;
  Darwin) open "$URL" > /dev/null 2>&1 ;;
  *) xdg-open "$URL" > /dev/null 2>&1 || true ;;
esac
