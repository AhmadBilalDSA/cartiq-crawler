"""Single place to configure logging for every CartIQ process.

Entry points (API, worker runner, FastQueue worker, scheduler) call
``configure_logging()`` once at startup. Library modules only do
``logging.getLogger(__name__)`` and never configure handlers themselves,
so the format no longer depends on which module is imported first.

Environment variables:
    LOG_LEVEL:  standard level name (default ``INFO``).
    LOG_FORMAT: ``text`` (default) or ``json`` for one JSON object per line,
                suitable for Loki / Elasticsearch / CloudWatch / Datadog.
"""

import json
import logging
import os
import sys
from datetime import datetime, timezone

TEXT_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

# Loggers that ship with their own handlers/formats; point them at the
# same handler so access and error logs match the application logs.
_SERVER_LOGGERS = (
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "gunicorn.error",
    "gunicorn.access",
)

# Attributes every LogRecord carries; anything else on the record was
# passed via ``extra=`` and is kept in the JSON output.
_STANDARD_RECORD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__
) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    """Render each record as a single-line JSON object."""

    def format(self, record):
        payload = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "process": record.processName,
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_ATTRS and key not in payload:
                payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def _resolve_level(level):
    if level is None:
        level = os.getenv("LOG_LEVEL", "INFO")
    if isinstance(level, str):
        resolved = logging.getLevelNamesMapping().get(level.strip().upper())
        # Unknown names fall back to INFO rather than crashing startup.
        return resolved if resolved is not None else logging.INFO
    return level


def _resolve_format(log_format):
    if log_format is None:
        log_format = os.getenv("LOG_FORMAT", "text")
    return "json" if str(log_format).strip().lower() == "json" else "text"


def configure_logging(level=None, log_format=None, stream=None):
    """Configure root (and uvicorn/gunicorn) logging once per process.

    Safe to call more than once: the handler installed by a previous call
    is replaced instead of stacking duplicates.
    """
    resolved_level = _resolve_level(level)
    formatter = (
        JsonFormatter()
        if _resolve_format(log_format) == "json"
        else logging.Formatter(TEXT_FORMAT)
    )

    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(formatter)
    handler._cartiq_configured = True

    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_cartiq_configured", False):
            root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(resolved_level)

    for name in _SERVER_LOGGERS:
        server_logger = logging.getLogger(name)
        server_logger.handlers = [handler]
        server_logger.setLevel(resolved_level)
        server_logger.propagate = False

    return handler
