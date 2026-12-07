"""Local SQLite store for candles and ticks.

High-frequency data never goes to Firestore. Data from different providers is
stored separately (``provider`` is part of the primary key) and is never merged
silently: analysis always reads a single provider's series.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from app.core.timeutils import UTC, ensure_utc, utcnow
from app.domain import Candle, Tick

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS candles (
    provider TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    t INTEGER NOT NULL,           -- bar open time, epoch seconds UTC
    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
    tick_volume REAL NOT NULL DEFAULT 0,
    real_volume REAL NOT NULL DEFAULT 0,
    spread REAL,
    PRIMARY KEY (provider, symbol, timeframe, t)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS ticks (
    provider TEXT NOT NULL,
    symbol TEXT NOT NULL,
    t REAL NOT NULL,
    bid REAL NOT NULL,
    ask REAL NOT NULL,
    PRIMARY KEY (provider, symbol, t)
) WITHOUT ROWID;
"""

COLUMNS = ["open", "high", "low", "close", "tick_volume", "real_volume", "spread"]


class MarketStore:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    # ------------------------------------------------------------- candles
    def upsert_candles(self, provider: str, symbol: str, timeframe: str, candles: list[Candle] | pd.DataFrame) -> int:
        if isinstance(candles, pd.DataFrame):
            rows = [
                (provider, symbol, timeframe, int(ts.timestamp()), float(r.open), float(r.high), float(r.low),
                 float(r.close), float(getattr(r, "tick_volume", 0) or 0), float(getattr(r, "real_volume", 0) or 0),
                 None if pd.isna(getattr(r, "spread", None)) else float(r.spread))
                for ts, r in candles.iterrows()
            ]
        else:
            rows = [
                (provider, symbol, timeframe, int(ensure_utc(c.time).timestamp()), c.open, c.high, c.low, c.close,
                 c.tick_volume, c.real_volume, c.spread)
                for c in candles
            ]
        if not rows:
            return 0
        with self._lock:
            self._conn.execute("BEGIN")
            self._conn.executemany(
                "INSERT INTO candles VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(provider,symbol,timeframe,t) DO UPDATE SET "
                "open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close, "
                "tick_volume=excluded.tick_volume, real_volume=excluded.real_volume, spread=excluded.spread",
                rows,
            )
            self._conn.execute("COMMIT")
        return len(rows)

    def load_candles(self, provider: str, symbol: str, timeframe: str, start: datetime | None = None,
                     end: datetime | None = None, limit: int | None = None) -> pd.DataFrame:
        sql = "SELECT t, open, high, low, close, tick_volume, real_volume, spread FROM candles WHERE provider=? AND symbol=? AND timeframe=?"
        params: list = [provider, symbol, timeframe]
        if start is not None:
            sql += " AND t >= ?"
            params.append(int(ensure_utc(start).timestamp()))
        if end is not None:
            sql += " AND t < ?"
            params.append(int(ensure_utc(end).timestamp()))
        if limit:
            sql = f"SELECT * FROM ({sql} ORDER BY t DESC LIMIT ?) ORDER BY t ASC"
            params.append(int(limit))
        else:
            sql += " ORDER BY t ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return rows_to_frame(rows)

    def candle_range(self, provider: str, symbol: str, timeframe: str) -> tuple[datetime | None, datetime | None, int]:
        with self._lock:
            r = self._conn.execute(
                "SELECT MIN(t), MAX(t), COUNT(*) FROM candles WHERE provider=? AND symbol=? AND timeframe=?",
                (provider, symbol, timeframe),
            ).fetchone()
        if not r or r[2] == 0:
            return None, None, 0
        return datetime.fromtimestamp(r[0], UTC), datetime.fromtimestamp(r[1], UTC), int(r[2])

    def datasets(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT provider, symbol, timeframe, MIN(t), MAX(t), COUNT(*) FROM candles GROUP BY provider, symbol, timeframe"
            ).fetchall()
        return [
            {"provider": p, "symbol": s, "timeframe": tf, "start": datetime.fromtimestamp(a, UTC).isoformat(),
             "end": datetime.fromtimestamp(b, UTC).isoformat(), "count": n}
            for p, s, tf, a, b, n in rows
        ]

    # --------------------------------------------------------------- ticks
    def append_ticks(self, ticks: list[Tick]) -> None:
        if not ticks:
            return
        rows = [(t.provider, t.symbol, ensure_utc(t.time).timestamp(), t.bid, t.ask) for t in ticks]
        with self._lock:
            self._conn.execute("BEGIN")
            self._conn.executemany("INSERT OR IGNORE INTO ticks VALUES (?,?,?,?,?)", rows)
            self._conn.execute("COMMIT")

    def load_ticks(self, provider: str, symbol: str, start: datetime, end: datetime) -> pd.DataFrame:
        with self._lock:
            rows = self._conn.execute(
                "SELECT t, bid, ask FROM ticks WHERE provider=? AND symbol=? AND t>=? AND t<? ORDER BY t",
                (provider, symbol, ensure_utc(start).timestamp(), ensure_utc(end).timestamp()),
            ).fetchall()
        if not rows:
            return pd.DataFrame(columns=["bid", "ask"], index=pd.DatetimeIndex([], tz=UTC))
        df = pd.DataFrame(rows, columns=["t", "bid", "ask"])
        df.index = pd.to_datetime(df.pop("t"), unit="s", utc=True)
        return df

    def prune_ticks(self, keep_days: int = 14) -> int:
        cutoff = (utcnow() - timedelta(days=keep_days)).timestamp()
        with self._lock:
            cur = self._conn.execute("DELETE FROM ticks WHERE t < ?", (cutoff,))
        return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def rows_to_frame(rows) -> pd.DataFrame:
    if not rows:
        return empty_frame()
    df = pd.DataFrame(rows, columns=["t", *COLUMNS])
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("t"), unit="s", utc=True), name="time")
    return df


def empty_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], tz=UTC, name="time"), dtype=float)


def candles_to_frame(candles: list[Candle]) -> pd.DataFrame:
    if not candles:
        return empty_frame()
    df = pd.DataFrame(
        [[c.open, c.high, c.low, c.close, c.tick_volume, c.real_volume, c.spread] for c in candles],
        columns=COLUMNS,
        index=pd.DatetimeIndex([ensure_utc(c.time) for c in candles], name="time"),
        dtype=float,
    )
    return df.sort_index()[~df.index.duplicated(keep="last")]
