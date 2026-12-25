"""Structured JSON logging with automatic secret/token redaction."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")
user_id_ctx: ContextVar[str] = ContextVar("user_id", default="-")

_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "bearer",
        "authorization",
        "api_key",
        "gemini_api_key",
        "groq_api_key",
        "secret",
        "database_url",
    }
)
_TOKEN_PATTERN = re.compile(r"(tg_[A-Za-z0-9_\-]{10,}|Bearer\s+[A-Za-z0-9_\-\.]+)", re.I)


def _sanitize_value(val: Any) -> Any:
    if isinstance(val, str):
        return _TOKEN_PATTERN.sub("<REDACTED>", val)
    if isinstance(val, dict):
        return {
            k: ("<REDACTED>" if k.lower() in _SENSITIVE_KEYS else _sanitize_value(v))
            for k, v in val.items()
        }
    if isinstance(val, list):
        return [_sanitize_value(v) for v in val]
    return val


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_ctx.get(),
            "user_id": user_id_ctx.get(),
            "msg": _sanitize_value(record.getMessage()),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(_sanitize_value(extra))
        if record.exc_info:
            payload["exc"] = _sanitize_value(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger("twiggy")
    if root.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root.addHandler(handler)
    root.setLevel(level)
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    configure_logging()
    return logging.getLogger(f"twiggy.{name}")


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    logger.log(level, event, extra={"extra_fields": {"event": event, **fields}})
