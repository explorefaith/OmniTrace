"""Structured logging with secret redaction for OmniTrace."""

from __future__ import annotations

import json
import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import utc_now_iso

_AUTH_BEARER_RE = re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[A-Za-z0-9._~+/=-]+")
_SECRET_PATTERNS = (
    re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|authorization)\s*[=:]\s*([^\s,;&]+)"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(https?://)([^/@\s]+):([^/@\s]+)@"),
)


def redact_secrets(text: str) -> str:
    """Remove common credential forms from log text."""
    result = str(text)
    result = _AUTH_BEARER_RE.sub(lambda m: f"{m.group(1)}<redacted>", result)
    result = _SECRET_PATTERNS[0].sub(lambda m: f"{m.group(1)}=<redacted>", result)
    result = _SECRET_PATTERNS[1].sub(lambda m: f"{m.group(1)}<redacted>", result)
    result = _SECRET_PATTERNS[2].sub(lambda m: f"{m.group(1)}<redacted>@", result)
    return result


class JsonFormatter(logging.Formatter):
    """One JSON object per line, suitable for local machine parsing."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": utc_now_iso(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        for key in ("event", "artifact", "duration_ms"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = redact_secrets(str(value)) if isinstance(value, str) else value
        return json.dumps(payload, ensure_ascii=False)


class ReadableFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = f"{utc_now_iso()} {record.levelname:<8} {record.name}: {record.getMessage()}"
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return redact_secrets(base)


def setup_logging(
    level: str = "WARNING",
    log_file: str | Path | None = None,
    *,
    console: bool = False,
    max_bytes: int = 1_048_576,
    backup_count: int = 2,
) -> logging.Logger:
    """Configure the ``omnitrace`` logger hierarchy.

    Console logging is off by default so the interactive UI keeps ownership of
    terminal output. File logging never stores raw secrets; all messages and
    tracebacks pass through :func:`redact_secrets`.
    """
    logger = logging.getLogger("omnitrace")
    numeric = getattr(logging, str(level).upper(), logging.WARNING)
    logger.setLevel(numeric)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except OSError:
            pass

    if console:
        stream = logging.StreamHandler()
        stream.setLevel(numeric)
        stream.setFormatter(ReadableFormatter())
        logger.addHandler(stream)

    if log_file:
        path = Path(log_file).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        file_handler.setLevel(numeric)
        file_handler.setFormatter(JsonFormatter())
        logger.addHandler(file_handler)

    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


def get_logger(name: str = "omnitrace") -> logging.Logger:
    full = name if name.startswith("omnitrace") else f"omnitrace.{name}"
    return logging.getLogger(full)


def log_event(logger: logging.Logger, level: int, message: str, **fields: Any) -> None:
    logger.log(level, redact_secrets(message), extra=fields)
