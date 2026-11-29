"""In-memory state pushed by the MT5 bridge (account, symbols, ticks, candles, positions, deals).

The bridge runs on the user's Windows machine next to the MetaTrader 5 terminal and
pushes snapshots over HTTPS. Nothing here is fabricated: if the bridge stops pushing,
`online()` turns false and the provider raises MarketDataUnavailable.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from app.db import session_scope
from app.market.quality import validate_candles
from app.market.types import TF_SECONDS, Candle
from app.models import MarketCandle

ACCOUNT_MODES = {0: "DEMO", 1: "CONTEST", 2: "REAL"}


def to_candles(rows: list[list[float]], timeframe: str, now: datetime | None = None) -> list[Candle]:
    now = now or datetime.now(UTC)
    step = TF_SECONDS[timeframe]
    out, seen = [], set()
    for r in rows:
        t = int(r[0])
        if t in seen:
            continue
        seen.add(t)
        out.append(Candle(datetime.fromtimestamp(t, UTC), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]),
                          closed=t + step <= now.timestamp()))
    out.sort(key=lambda c: c.open_time)
    return out


class BridgeStore:
    def __init__(self, stale_seconds: int = 60):
        self.stale_seconds = stale_seconds
        self.account: dict | None = None
        self.terminal: dict | None = None
        self.symbols: dict[str, dict] = {}
        self.ticks: dict[str, dict] = {}
        self.candles: dict[tuple[str, str], list[Candle]] = {}
        self.positions: list[dict] = []
        self.deals: list[dict] = []
        self.last_seen: datetime | None = None
        self.bridge_version: str | None = None
        self.utc_offset_seconds: int | None = None
        self.rejected_series: dict[str, list[str]] = {}

    # ------------------------------------------------------------------ ingest
    def ingest(self, snap: dict, now: datetime | None = None) -> dict:
        now = now or datetime.now(UTC)
        self.last_seen = now
        self.bridge_version = snap.get("bridge_version")
        self.utc_offset_seconds = snap.get("utc_offset_seconds")
        if snap.get("account"):
            self.account = snap["account"]
        if snap.get("terminal"):
            self.terminal = snap["terminal"]
        for sym, info in (snap.get("symbols") or {}).items():
            self.symbols[sym] = info
        for sym, t in (snap.get("ticks") or {}).items():
            self.ticks[sym] = {**t, "received_at": now}
        accepted = 0
        for key, rows in (snap.get("candles") or {}).items():
            sym, tf = key.split("|", 1)
            if tf not in TF_SECONDS:
                continue
            cs = to_candles(rows, tf, now)
            q = validate_candles(cs, tf, now)
            if not q["ok"]:  # never store inconsistent data
                self.rejected_series[key] = q["issues"]
                continue
            self.candles[(sym, tf)] = cs
            accepted += 1
        if "positions" in snap:
            self.positions = snap.get("positions") or []
        if "deals" in snap:
            known = {d["ticket"] for d in self.deals}
            self.deals = (self.deals + [d for d in snap.get("deals") or [] if d.get("ticket") not in known])[-2000:]
        return {"accepted_series": accepted, "rejected_series": self.rejected_series}

    @staticmethod
    def store_history(symbol: str, timeframe: str, rows: list[list[float]]) -> int:
        cs = [c for c in to_candles(rows, timeframe) if c.closed]
        added = 0
        with session_scope() as s:
            existing = set(s.scalars(select(MarketCandle.open_time).where(
                MarketCandle.symbol == symbol, MarketCandle.timeframe == timeframe, MarketCandle.source == "mt5")))
            existing = {e if e.tzinfo else e.replace(tzinfo=UTC) for e in existing}
            for c in cs:
                if c.open_time in existing:
                    continue
                s.add(MarketCandle(symbol=symbol, timeframe=timeframe, open_time=c.open_time, open=c.open, high=c.high,
                                   low=c.low, close=c.close, volume=c.volume, source="mt5"))
                added += 1
        return added

    @staticmethod
    def load_history(symbol: str, timeframe: str, start: datetime, end: datetime) -> list[Candle]:
        with session_scope() as s:
            rows = list(s.scalars(select(MarketCandle).where(
                MarketCandle.symbol == symbol, MarketCandle.timeframe == timeframe, MarketCandle.source == "mt5",
                MarketCandle.open_time >= start, MarketCandle.open_time <= end).order_by(MarketCandle.open_time)))
        return [Candle(r.open_time if r.open_time.tzinfo else r.open_time.replace(tzinfo=UTC), r.open, r.high, r.low,
                       r.close, r.volume, True) for r in rows]

    # ------------------------------------------------------------------ state
    def online(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        return bool(self.last_seen and (now - self.last_seen).total_seconds() <= self.stale_seconds)

    def account_mode(self) -> str | None:
        if not self.account:
            return None
        return ACCOUNT_MODES.get(int(self.account.get("trade_mode", -1)), "UNKNOWN")

    def tick_age(self, symbol: str, now: datetime | None = None) -> float | None:
        t = self.ticks.get(symbol)
        if not t:
            return None
        now = now or datetime.now(UTC)
        return now.timestamp() - float(t["time"])

    def status(self) -> dict:
        acct = self.account or {}
        login = str(acct.get("login", ""))
        return {
            "online": self.online(), "last_seen": self.last_seen.isoformat() if self.last_seen else None,
            "bridge_version": self.bridge_version, "utc_offset_seconds": self.utc_offset_seconds,
            "account": {"login": ("••••" + login[-3:]) if login else None, "server": acct.get("server"),
                        "company": acct.get("company"), "currency": acct.get("currency"), "mode": self.account_mode(),
                        "balance": acct.get("balance"), "equity": acct.get("equity"), "margin_free": acct.get("margin_free"),
                        "leverage": acct.get("leverage")} if self.account else None,
            "terminal": {"connected": (self.terminal or {}).get("connected"),
                         "trade_allowed": (self.terminal or {}).get("trade_allowed")} if self.terminal else None,
            "symbols": {k: {"broker_symbol": v.get("broker_symbol"), "contract_size": v.get("trade_contract_size"),
                            "volume_min": v.get("volume_min"), "volume_step": v.get("volume_step"),
                            "currency_profit": v.get("currency_profit"), "tick_age_s": self.tick_age(k)} for k, v in self.symbols.items()},
            "series": sorted(f"{s}|{tf}" for s, tf in self.candles),
            "rejected_series": self.rejected_series,
            "open_positions": len(self.positions),
        }
