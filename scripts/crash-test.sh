#!/usr/bin/env bash
# Crashes one service in the middle of the practice day (SIGKILL, no clean shutdown),
# starts it again, and checks the results are still exactly right.
# Usage: bash scripts/crash-test.sh [service]   (default: processor)
set -euo pipefail

# Windows: stop Git Bash from turning "/opt/..." into Windows paths.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
SERVICE="${1:-processor}"

step() { printf '\n==> %s\n' "$1"; }
# frames Ingest has put in Kafka, and frames the Processor has saved
in_kafka() { docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic frames | awk -F: '{ s += $3 } END { print s + 0 }'; }
saved() { docker compose exec -T postgres psql -U backend -d backend -tAc "SELECT coalesce(sum(next_offset), 0) FROM kafka_offsets"; }

step "Starting from empty"
docker compose down -v
docker compose up --build -d backend

step "Streaming the practice day in the background"
docker compose run --rm emulator > /dev/null &
EMULATOR=$!

step "Waiting until 50,000 frames are saved"
until [ "$(saved)" -ge 50000 ]; do sleep 1; done

step "Crashing $SERVICE"
docker compose kill -s SIGKILL "$SERVICE"
kill -0 "$EMULATOR" 2> /dev/null && echo "phones still streaming"
echo "in Kafka: $(in_kafka), saved: $(saved)"
sleep 15
echo "15 s later, in Kafka: $(in_kafka), saved: $(saved)"

step "Starting $SERVICE again"
docker compose start "$SERVICE"

step "Waiting for the phones to finish"
wait "$EMULATOR"

step "Checking the results"
docker compose run --rm validator
echo "in Kafka: $(in_kafka), saved: $(saved)"
