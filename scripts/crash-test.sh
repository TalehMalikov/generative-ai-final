#!/usr/bin/env bash
# Crashes one service in the middle of the practice day (SIGKILL, no clean shutdown),
# starts it again, and checks the results are still exactly right.
# Usage: bash scripts/crash-test.sh [service] [copy]   (default: processor, every copy)
#   e.g. bash scripts/crash-test.sh processor 2   crashes only the second of the Processors
set -euo pipefail

# Windows: stop Git Bash from turning "/opt/..." into Windows paths.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
SERVICE="${1:-processor}"
COPY="${2:-}"
# one copy is its own container; without a copy, every copy of the service
TARGET="${COPY:+wearable-$SERVICE-$COPY}"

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

step "Crashing ${TARGET:-$SERVICE}"
[ -n "$TARGET" ] && echo "it holds $(docker logs "$TARGET" 2>&1 | grep -o '"partitions": \[[0-9, ]*\]' | tail -1)"
if [ -n "$TARGET" ]; then docker kill -s SIGKILL "$TARGET" > /dev/null; else docker compose kill -s SIGKILL "$SERVICE"; fi
kill -0 "$EMULATOR" 2> /dev/null && echo "phones still streaming"
echo "in Kafka: $(in_kafka), saved: $(saved)"
sleep 15
echo "15 s later, in Kafka: $(in_kafka), saved: $(saved)"

step "Starting ${TARGET:-$SERVICE} again"
if [ -n "$TARGET" ]; then docker start "$TARGET" > /dev/null; else docker compose start "$SERVICE"; fi

step "Waiting for the phones to finish"
wait "$EMULATOR"

step "Checking the results"
docker compose run --rm validator
echo "in Kafka: $(in_kafka), saved: $(saved)"
