"""SQLite persistence for the application (signals, news, settings, logs...).

High-frequency candles/ticks are stored separately in :mod:`app.data.storage`.
Firestore only receives a throttled mirror of the dashboard-relevant data.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS signals (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    direction TEXT NOT NULL,
    score REAL NOT NULL,
    strategy TEXT NOT NULL,
    session TEXT,
    data_class TEXT NOT NULL,
    provider TEXT,
    origin TEXT NOT NULL DEFAULT 'engine',  -- engine | replay | backtest
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_signals_created ON signals(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_signals_status ON signals(status);

CREATE TABLE IF NOT EXISTS signal_updates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id TEXT NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
    time TEXT NOT NULL,
    status TEXT NOT NULL,
    price REAL,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_su_signal ON signal_updates(signal_id, time);

CREATE TABLE IF NOT EXISTS candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time TEXT NOT NULL,
    decision TEXT NOT NULL,
    score REAL,
    strategy TEXT,
    reasons TEXT,
    data TEXT
);
CREATE INDEX IF NOT EXISTS ix_candidates_time ON candidates(time DESC);

CREATE TABLE IF NOT EXISTS paper_accounts (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    currency TEXT NOT NULL,
    initial_balance REAL NOT NULL,
    balance REAL NOT NULL,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_trades (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES paper_accounts(id) ON DELETE CASCADE,
    signal_id TEXT,
    opened_at TEXT,
    closed_at TEXT,
    status TEXT NOT NULL,
    direction TEXT NOT NULL,
    strategy TEXT,
    pnl REAL DEFAULT 0,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_pt_account ON paper_trades(account_id, opened_at);

CREATE TABLE IF NOT EXISTS news_articles (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    source TEXT NOT NULL,
    source_tier INTEGER NOT NULL,
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    title TEXT NOT NULL,
    sentiment TEXT,
    impact TEXT,
    category TEXT,
    cluster_id TEXT,
    verified INTEGER DEFAULT 0,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_news_pub ON news_articles(published_at DESC);
CREATE INDEX IF NOT EXISTS ix_news_cluster ON news_articles(cluster_id);

CREATE TABLE IF NOT EXISTS economic_events (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    scheduled_at TEXT,
    impact TEXT,
    category TEXT,
    source TEXT,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_time ON economic_events(scheduled_at);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    ip TEXT,
    details TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_time ON audit_logs(time DESC);

CREATE TABLE IF NOT EXISTS system_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time TEXT NOT NULL,
    level TEXT NOT NULL,
    component TEXT NOT NULL,
    message TEXT NOT NULL,
    details TEXT
);
CREATE INDEX IF NOT EXISTS ix_syslog_time ON system_logs(time DESC);

CREATE TABLE IF NOT EXISTS notification_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time TEXT NOT NULL,
    channel TEXT NOT NULL,
    target TEXT,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    signal_id TEXT
);
CREATE INDEX IF NOT EXISTS ix_notif_time ON notification_logs(time DESC);

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    created_at TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backtests (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    config TEXT NOT NULL,
    metrics TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS known_logins (
    subject TEXT NOT NULL,
    ip TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    PRIMARY KEY (subject, ip)
);

CREATE TABLE IF NOT EXISTS api_usage (
    provider TEXT NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (provider, day)
);
"""


class Database:
    """Tiny thread-safe SQLite wrapper (one connection, serialized access)."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                self._conn.executemany(sql, [tuple(r) for r in rows])
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            return [dict(r) for r in cur.fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def dumps(obj: Any) -> str:
    return json.dumps(obj, default=_default, ensure_ascii=False, separators=(",", ":"))


def loads(s: str | None, default: Any = None) -> Any:
    if s is None:
        return default
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default


def _default(o: Any) -> Any:
    from datetime import datetime
    from enum import Enum

    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, Enum):
        return o.value
    if hasattr(o, "item"):  # numpy scalar
        return o.item()
    if hasattr(o, "to_dict"):
        return o.to_dict()
    raise TypeError(f"not serializable: {type(o)!r}")
