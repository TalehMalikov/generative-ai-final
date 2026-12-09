# config.py
#
# Backend settings, read once from environment variables.
# Every default works offline.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] docs/challenge/CONTRACT.md, Ports: INGEST_PORT (default 9000) and API_PORT (default 8000)

import os
from dataclasses import dataclass

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


@dataclass(frozen=True)
class Config:
    ingest_port: int
    api_port: int
    assistant_port: int
    database_url: str
    kafka_url: str
    log_level: str
    quiet_seconds: int
    scheduler_interval_seconds: int
    transcriber_url: str
    transcript_wait_seconds: int


def read_int(name, default, low, high):
    """
    Helper method for reading a whole number from an environment variable.

    :param name: Environment variable name
    :param default: Value to use when the variable is not set
    :param low: Smallest allowed value
    :param high: Largest allowed value
    :return: Either error message in case of failure or the number in case of success.
    """
    raw = os.environ.get(name, str(default))
    try:
        value = int(raw)
    except ValueError:
        return f"{name} must be a number, got {raw!r}", None

    if not low <= value <= high:
        return f"{name} must be between {low} and {high}, got {value}", None
    return None, value


def load_config():
    """
    Helper method for reading all backend settings from environment variables.

    :return: Either error message in case of failure or Config in case of success.
    """
    values = {}
    # [0]
    for name, default, low, high in (("INGEST_PORT", 9000, 1, 65535),
                                     ("API_PORT", 8000, 1, 65535),
                                     ("ASSISTANT_PORT", 8200, 1, 65535),
                                     ("QUIET_SECONDS", 20, 5, 3600),
                                     ("SCHEDULER_INTERVAL_SECONDS", 30, 5, 3600),
                                     ("TRANSCRIPT_WAIT_SECONDS", 420, 0, 3600)):
        error, values[name] = read_int(name, default, low, high)
        if error:
            return error, None

    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
    if log_level not in LOG_LEVELS:
        return f"LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}, got {log_level!r}", None

    return None, Config(
        ingest_port=values["INGEST_PORT"],
        api_port=values["API_PORT"],
        assistant_port=values["ASSISTANT_PORT"],
        database_url=os.environ.get("DATABASE_URL", "postgresql://backend:backend@postgres:5432/backend"),
        kafka_url=os.environ.get("KAFKA_URL", "kafka:9092"),
        log_level=log_level,
        quiet_seconds=values["QUIET_SECONDS"],
        scheduler_interval_seconds=values["SCHEDULER_INTERVAL_SECONDS"],
        transcriber_url=os.environ.get("TRANSCRIBER_URL", "http://transcriber:8100").rstrip("/"),
        transcript_wait_seconds=values["TRANSCRIPT_WAIT_SECONDS"],
    )

### EOF
