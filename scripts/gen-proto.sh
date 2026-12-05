#!/usr/bin/env bash
# Generates the Python code for the Kafka events from backend/proto/events.proto.
# Output: backend/app/shared/events_pb2.py. Run it after every change to the .proto file.
set -euo pipefail

# Windows: stop Git Bash from turning "/repo" into a Windows path.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
PYTHON_IMAGE="python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d"

# Run the protobuf compiler in the backend's own pinned Python image, so nothing is installed here.
docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -v "$(pwd -W 2>/dev/null || pwd):/repo" -w /repo \
    "$PYTHON_IMAGE" sh -c "pip install -q --no-cache-dir grpcio-tools==1.86.0 && \
    python -m grpc_tools.protoc -I backend/proto --python_out=backend/app/shared backend/proto/events.proto"

echo "Generated backend/app/shared/events_pb2.py"
