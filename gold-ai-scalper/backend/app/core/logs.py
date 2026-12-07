"""Logging: stdlib logging + persisted system/audit logs.

Secrets are redacted before anything is written.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from app.core.db import Database, dumps
from app.core.timeutils import iso, utcnow

_SECRET_PATTERNS = [
    re.compile(r"(bot)\d{6,}:[A-Za-z0-9_-]{20,}", re.I),  # telegram token in URLs
    re.compile(r"((?:api[_-]?key|apikey|token|password|secret|registrationkey)=)[^&\s\"']+", re.I),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.I),
]


def redact(text: str) -> str:
    out = text
    for pat in _SECRET_PATTERNS:
        out = pat.sub(lambda m: m.group(1) + "***", out)
    return out


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        red = redact(msg)
        if red != msg:
            record.msg = red
            record.args = ()
        return True


def setup_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    if any(isinstance(f, RedactingFilter) for h in root.handlers for f in h.filters):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    root.addHandler(handler)
    root.setLevel(level)
    # httpx logs full URLs (which may contain api keys in query strings)
    logging.getLogger("httpx").setLevel(logging.WARNING)


class EventLog:
    """Persisted system & audit logs (shown on System Health / Admin pages)."""

    def __init__(self, db: Database):
        self.db = db
        self.log = logging.getLogger("gold")

    def system(self, level: str, component: str, message: str, details: dict[str, Any] | None = None) -> None:
        message = redact(message)
        getattr(self.log, level.lower(), self.log.info)("[%s] %s", component, message)
        self.db.execute(
            "INSERT INTO system_logs(time,level,component,message,details) VALUES(?,?,?,?,?)",
            (iso(utcnow()), level.upper(), component, message[:2000], redact(dumps(details or {}))[:8000]),
        )

    def audit(self, actor: str, action: str, target: str | None = None, ip: str | None = None,
              details: dict[str, Any] | None = None) -> None:
        self.db.execute(
            "INSERT INTO audit_logs(time,actor,action,target,ip,details) VALUES(?,?,?,?,?,?)",
            (iso(utcnow()), actor, action, target, ip, redact(dumps(details or {}))[:8000]),
        )

    def recent_system(self, limit: int = 100, level: str | None = None) -> list[dict[str, Any]]:
        if level:
            return self.db.query("SELECT * FROM system_logs WHERE level=? ORDER BY id DESC LIMIT ?", (level.upper(), limit))
        return self.db.query("SELECT * FROM system_logs ORDER BY id DESC LIMIT ?", (limit,))

    def recent_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,))

    def prune(self, keep_days: int = 30) -> None:
        from datetime import timedelta

        cutoff = iso(utcnow() - timedelta(days=keep_days))
        self.db.execute("DELETE FROM system_logs WHERE time < ?", (cutoff,))
        self.db.execute("DELETE FROM candidates WHERE time < ?", (cutoff,))
