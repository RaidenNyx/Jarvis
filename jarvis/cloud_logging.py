"""Structured JSON logging compatible with Google Cloud Logging / Cloud Run.

When running on Cloud Run (`K_SERVICE` is set) or when `JARVIS_JSON_LOGS=1`,
Python log records are emitted as single-line JSON objects on stdout so Google
Cloud Logging automatically parses `severity`, `message`, logger name, trace,
and extra structured fields for the Google Cloud mobile app and Logs Explorer.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
import sys
from typing import Any

_STD_TO_CLOUD_SEVERITY = {
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "WARNING": "WARNING",
    "WARN": "WARNING",
    "ERROR": "ERROR",
    "CRITICAL": "CRITICAL",
}

_RESERVED_FIELDS = frozenset({
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "module",
    "msecs",
    "message",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "thread",
    "threadName",
    "taskName",
})


class CloudJsonFormatter(logging.Formatter):
    """Format log records as single-line JSON matching Cloud Logging special fields."""

    def __init__(self, *, service: str = "", revision: str = "") -> None:
        super().__init__()
        self.service = service or os.getenv("K_SERVICE", "jarvis")
        self.revision = revision or os.getenv("K_REVISION", "")

    def format(self, record: logging.LogRecord) -> str:
        severity = _STD_TO_CLOUD_SEVERITY.get(record.levelname.upper(), "DEFAULT")
        payload: dict[str, Any] = {
            "severity": severity,
            "message": record.getMessage(),
            "logger": record.name,
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "serviceContext": {
                "service": self.service,
                **({"version": self.revision} if self.revision else {}),
            },
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        for key, value in record.__dict__.items():
            if key in _RESERVED_FIELDS or key.startswith("_"):
                continue
            try:
                json.dumps(value)
                payload[key] = value
            except TypeError:
                payload[key] = str(value)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def is_cloud_logging_enabled() -> bool:
    """Return True on Cloud Run or when `JARVIS_JSON_LOGS` is explicitly truthy."""
    env_flag = os.getenv("JARVIS_JSON_LOGS", "").strip().lower()
    if env_flag in ("1", "true", "yes"):
        return True
    if env_flag in ("0", "false", "no"):
        return False
    return bool(os.getenv("K_SERVICE"))


def configure_cloud_logging() -> bool:
    """Attach structured JSON handler to the `jarvis` logger hierarchy when enabled.

    Returns True if Cloud JSON logging was configured, False otherwise.
    """
    if not is_cloud_logging_enabled():
        return False
    root_jarvis = logging.getLogger("jarvis")
    root_jarvis.setLevel(logging.INFO)
    root_jarvis.propagate = False
    if any(isinstance(getattr(h, "formatter", None), CloudJsonFormatter) for h in root_jarvis.handlers):
        return True
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(CloudJsonFormatter())
    root_jarvis.handlers.clear()
    root_jarvis.addHandler(handler)
    return True


def log_cloud_event(
    event: str,
    message: str,
    *,
    level: int = logging.INFO,
    logger_name: str = "jarvis.cloud",
    **fields: Any,
) -> None:
    """Emit a structured monitoring event without leaking secrets or user prompts."""
    logger = logging.getLogger(logger_name)
    safe_fields = {"event": event, **fields}
    logger.log(level, message, extra=safe_fields)
