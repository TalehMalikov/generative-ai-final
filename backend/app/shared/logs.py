# logs.py
#
# Writes every log line as one JSON object on stdout,
# so Docker (and later a log store) can search it.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] logging Formatter: https://docs.python.org/3/library/logging.html#formatter-objects

import json
import logging
import sys
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    """
    Turns a log record into one JSON line: time, level, module, event and any extra fields.
    """

    # [0]
    def format(self, record):
        line = {
            "ts": format_timestamp(record.created),
            "level": record.levelname,
            "module": record.name,
            "event": record.getMessage(),
        }
        line.update(getattr(record, "fields", {}))
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        # default=str keeps one odd value from breaking the whole line
        return json.dumps(line, default=str)


def format_timestamp(epoch_seconds):
    """
    Helper method for formatting a time like the contract does: UTC, milliseconds, "Z".

    :param epoch_seconds: Seconds since 1970-01-01 UTC
    :return: Time as an ISO 8601 string, e.g. 2026-03-14T07:05:00.000Z
    """
    moment = datetime.fromtimestamp(epoch_seconds, timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def setup_logging(level):
    """
    Helper method for sending every log line, ours and the libraries', through the JSON formatter.

    :param level: Log level name, e.g. "INFO"
    :return: None
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)


def log_event(logger, event, level=logging.INFO, **fields):
    """
    Helper method for logging one event with extra fields.

    :param logger: Logger of the module writing the line
    :param event: Short event name, e.g. "connection_closed"
    :param level: Log level, INFO by default
    :param fields: Extra fields, e.g. device_id=1
    :return: None
    """
    logger.log(level, event, extra={"fields": fields})

### EOF
