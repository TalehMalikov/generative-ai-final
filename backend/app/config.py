# config.py
#
# Backend settings, read once from environment variables.
# Every default works offline.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] CONTRACT.md, Ports: INGEST_PORT (default 9000) and API_PORT (default 8000)

import os
from dataclasses import dataclass

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

# compose.yaml mounts certs/ here
CERT_FILE = "/certs/server.pem"
KEY_FILE = "/certs/server-key.pem"


@dataclass(frozen=True)
class Config:
    ingest_port: int
    api_port: int
    database_url: str
    log_level: str


def read_port(name, default):
    """
    Helper method for reading a TCP port number from an environment variable.

    :param name: Environment variable name
    :param default: Port to use when the variable is not set
    :return: Either error message in case of failure or the port in case of success.
    """
    raw = os.environ.get(name, str(default))
    try:
        port = int(raw)
    except ValueError:
        return f"{name} must be a number, got {raw!r}", None

    if not 1 <= port <= 65535:
        return f"{name} must be between 1 and 65535, got {port}", None
    return None, port


def load_config():
    """
    Helper method for reading all backend settings from environment variables.

    :return: Either error message in case of failure or Config in case of success.
    """
    # [0]
    error, ingest_port = read_port("INGEST_PORT", 9000)
    if error:
        return error, None

    error, api_port = read_port("API_PORT", 8000)
    if error:
        return error, None

    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
    if log_level not in LOG_LEVELS:
        return f"LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}, got {log_level!r}", None

    return None, Config(
        ingest_port=ingest_port,
        api_port=api_port,
        database_url=os.environ.get("DATABASE_URL", "postgresql://backend:backend@postgres:5432/backend"),
        log_level=log_level,
    )

### EOF
