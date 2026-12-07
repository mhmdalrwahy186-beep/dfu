"""Market data manager: provider failover, validation, freshness, storage.

Rules enforced here:
* Only one provider's series is used for analysis at a time ("active feed").
* On failover, the new provider's history is re-synced and signal generation is
  held until warm-up completes and a price-compatibility check passes.
  Prices from different brokers/venues are never spliced together.
* LIVE signal eligibility requires: a live-capable provider, a validated fresh
  tick, validated candles without recent unexpected gaps, and an open market.
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Awaitable, Callable

import pandas as pd

from app.core.timeutils import ensure_utc, utcnow
from app.data.providers.base import MarketDataProvider, PlanRestricted, ProviderError
from app.data.resample import build_timeframes, closed_bars
from app.data.storage import MarketStore
from app.data.validation import check_tick, recent_gaps, validate_candles
from app.domain import ANALYSIS_TIMEFRAMES, DataClass, Tick
from app.market_hours import GoldMarketHours

log = logging.getLogger("gold.data")

NATIVE_SYNC = {"M1": 600, "M5": 600, "M15": 400, "M30": 300, "H1": 400, "H4": 300, "D1": 120}
MIN_BARS = {"M1": 200, "M3": 100, "M5": 200, "M15": 150, "M30": 100, "H1": 150, "H4": 60}

EventCallback = Callable[[str, str, dict], Awaitable[None] | None]


@dataclass
class DataQuality:
    data_class: DataClass = DataClass.UNAVAILABLE
    provider: str | None = None
    live_ok: bool = False
    market_open: bool = False
    tick_age_seconds: float | None = None
    reasons: list[str] = field(default_factory=list)
    warmup_complete: bool = False
    hold_until: datetime | None = None
    checked_at: datetime | None = None

    def to_dict(self) -> dict:
        return {
            "data_class": self.data_class.value, "provider": self.provider, "live_ok": self.live_ok,
            "market_open": self.market_open, "tick_age_seconds": self.tick_age_seconds, "reasons": self.reasons,
            "warmup_complete": self.warmup_complete,
            "hold_until": self.hold_until.isoformat() if self.hold_until else None,
            "checked_at": self.checked_at.isoformat() if self.checked_at else None,
        }


class DataManager:
    def __init__(self, providers: list[MarketDataProvider], store: MarketStore, hours: GoldMarketHours,
                 max_tick_age: float = 15.0, symbol: str = "XAUUSD", failover_hold_minutes: int = 15,
                 max_failures_before_failover: int = 5):
        self.providers = providers
        self.store = store
        self.hours = hours
        self.symbol = symbol
        self.max_tick_age = max_tick_age
        self.failover_hold = timedelta(minutes=failover_hold_minutes)
        self.max_failures = max_failures_before_failover
        self.active: MarketDataProvider | None = None
        self.last_tick: Tick | None = None
        self.last_good_tick: Tick | None = None
        self.spread_history: deque[tuple[datetime, float]] = deque(maxlen=5000)
        self.quality = DataQuality()
        self._failures = 0
        self._listeners: list[EventCallback] = []
        self._hold_until: datetime | None = None
        self._warm: set[str] = set()
        self._warm_checked_at: datetime | None = None
        self._was_connected = False
        self.last_sync: dict[str, datetime] = {}
        self.validation_reports: dict[str, dict] = {}

    # ---------------------------------------------------------- events
    def on_event(self, cb: EventCallback) -> None:
        self._listeners.append(cb)

    async def _emit(self, kind: str, message: str, data: dict | None = None) -> None:
        for cb in self._listeners:
            try:
                res = cb(kind, message, data or {})
                if asyncio.iscoroutine(res):
                    await res
            except Exception:  # listeners must never break the data loop
                log.exception("data event listener failed")

    # ------------------------------------------------------- lifecycle
    async def start(self) -> None:
        for p in self.providers:
            if not p.configured:
                p.mark_error("not configured")
                continue
            if await p.connect():
                if self.active is None and p.capabilities.live_capable:
                    await self._activate(p, reason="startup")
        if self.active is None:
            # fall back to a reference provider for display only
            for p in self.providers:
                if p.health.connected:
                    await self._activate(p, reason="startup (reference only)")
                    break
        if self.active is None:
            await self._emit("data_unavailable", "No market data provider could connect.")

    async def _activate(self, p: MarketDataProvider, reason: str) -> None:
        prev = self.active
        self.active = p
        self._failures = 0
        self._warm.clear()
        self._warm_checked_at = None
        if prev is not None and prev is not p:
            self._hold_until = utcnow() + self.failover_hold
            await self._emit("provider_failover", f"Market data switched {prev.name} -> {p.name} ({reason})",
                             {"from": prev.name, "to": p.name})
        await self.sync_candles(force=True)

    # ------------------------------------------------------------ ticks
    async def poll_tick(self) -> Tick | None:
        now = utcnow()
        if self.active is None:
            await self._try_failover(now)
            self._update_quality(now, None)
            return None
        try:
            tick = await self.active.get_tick()
        except PlanRestricted as e:
            self.active.mark_error(e)
            await self._emit("provider_restricted", f"{self.active.name}: {e}")
            await self._handle_failure(now)
            return None
        except ProviderError as e:
            self.active.mark_error(e)
            await self._handle_failure(now)
            return None
        chk = check_tick(tick, now, self.max_tick_age if self.hours.is_open(now) else 10 ** 9, self.last_good_tick)
        self.last_tick = tick
        if chk.ok and tick is not None:
            if self._hold_until is not None and self.last_good_tick and self.last_good_tick.provider != tick.provider:
                self._check_compatibility(tick)
            self.last_good_tick = tick
            self._failures = 0
            self.spread_history.append((tick.time, tick.spread))
            if not self._was_connected:
                self._was_connected = True
                await self._emit("data_connected", f"Market data connected ({tick.provider})")
        elif self.hours.is_open(now):
            self.active.mark_error(chk.reason or "invalid tick")
            await self._handle_failure(now)
        self._update_quality(now, tick if chk.ok else None, chk.reason)
        return tick if chk.ok else None

    def _check_compatibility(self, tick: Tick) -> None:
        prev = self.last_good_tick
        if prev is None:
            return
        dt = (ensure_utc(tick.time) - ensure_utc(prev.time)).total_seconds()
        if dt < 120 and abs(tick.mid - prev.mid) > max(1.0, 4 * max(tick.spread, prev.spread)):
            # different venues quoting materially different prices: extend the hold
            self._hold_until = utcnow() + self.failover_hold

    async def _handle_failure(self, now: datetime) -> None:
        self._failures += 1
        if self._was_connected and self._failures == 3 and self.hours.is_open(now):
            self._was_connected = False
            await self._emit("data_disconnected", f"Market data problem on {self.active.name if self.active else '-'}",
                             {"error": self.active.health.last_error if self.active else None})
        if self.active is not None and self._failures in (3, 10, 30):
            ok = await self.active.connect()  # automatic reconnection with growing gaps
            if ok:
                return
        if self._failures >= self.max_failures:
            await self._try_failover(now)

    async def _try_failover(self, now: datetime) -> None:
        for p in self.providers:
            if p is self.active or not p.configured or not p.capabilities.live_capable:
                continue
            if await p.connect():
                await self._activate(p, reason="failover")
                return

    # ---------------------------------------------------------- candles
    async def sync_candles(self, force: bool = False) -> None:
        p = self.active
        if p is None or not p.capabilities.candles:
            return
        now = utcnow()
        for tf, count in NATIVE_SYNC.items():
            last = self.last_sync.get(f"{p.name}:{tf}")
            interval = timedelta(seconds=20) if tf in ("M1", "M5") else timedelta(minutes=2)
            if not force and last and now - last < interval:
                continue
            try:
                df = await p.get_candles(tf, count=count if force else min(count, 50))
            except ProviderError as e:
                p.mark_error(e)
                continue
            if df.empty:
                continue
            clean, rep = validate_candles(df, tf, self.hours)
            self.validation_reports[tf] = rep.to_dict()
            self.store.upsert_candles(p.name, self.symbol, tf, clean)
            self.last_sync[f"{p.name}:{tf}"] = now

    def frames(self, as_of: datetime | None = None, timeframes: list[str] | None = None) -> dict[str, pd.DataFrame]:
        """Closed-bar frames for analysis from the ACTIVE provider only."""
        as_of = ensure_utc(as_of or utcnow())
        p = self.active
        if p is None:
            return {}
        tfs = timeframes or ANALYSIS_TIMEFRAMES
        native = {}
        for tf in set(tfs) | {"M1"}:
            if tf in NATIVE_SYNC:
                df = self.store.load_candles(p.name, self.symbol, tf, limit=NATIVE_SYNC[tf])
                native[tf] = df
        m1 = native.get("M1", pd.DataFrame())
        frames = build_timeframes(m1, as_of, tfs, native=native)
        return frames

    def chart_candles(self, timeframe: str, limit: int = 500) -> tuple[str | None, pd.DataFrame]:
        p = self.active
        if p is None:
            # show whatever history exists, labelled historical
            for ds in self.store.datasets():
                if ds["timeframe"] == timeframe:
                    return ds["provider"], self.store.load_candles(ds["provider"], self.symbol, timeframe, limit=limit)
            return None, pd.DataFrame()
        return p.name, self.store.load_candles(p.name, self.symbol, timeframe, limit=limit)

    # ---------------------------------------------------------- quality
    def _update_quality(self, now: datetime, tick: Tick | None, reason: str | None = None) -> None:
        q = DataQuality(checked_at=now, provider=self.active.name if self.active else None)
        q.market_open = self.hours.is_open(now)
        reasons: list[str] = []
        if self.active is None:
            q.data_class = DataClass.UNAVAILABLE
            reasons.append("no provider connected")
        else:
            q.data_class = self.active.data_class
            if not self.active.capabilities.live_capable:
                q.data_class = DataClass.DELAYED
                reasons.append(f"{self.active.name} is reference-only (not live-capable)")
        if tick is None:
            reasons.append(reason or "no valid tick")
            if q.data_class == DataClass.LIVE:
                q.data_class = DataClass.UNAVAILABLE
        else:
            q.tick_age_seconds = round((now - ensure_utc(tick.time)).total_seconds(), 2)
        if not q.market_open:
            reasons.append("market closed")
        if self._hold_until and now < self._hold_until:
            q.hold_until = self._hold_until
            reasons.append("post-failover hold")
        q.warmup_complete = self._warmup_ok(now)
        if not q.warmup_complete:
            reasons.append("insufficient validated history (warm-up)")
        q.reasons = reasons
        q.live_ok = (q.data_class == DataClass.LIVE and tick is not None and q.market_open and q.warmup_complete
                     and not (self._hold_until and now < self._hold_until))
        self.quality = q

    def _warmup_ok(self, now: datetime) -> bool:
        p = self.active
        if p is None:
            return False
        key = p.name
        if key in self._warm:
            return True
        if self._warm_checked_at and (now - self._warm_checked_at).total_seconds() < 20:
            return False
        self._warm_checked_at = now
        frames = self.frames(now)
        if not frames:
            return False
        for tf, n in MIN_BARS.items():
            if len(frames.get(tf, [])) < n:
                return False
        m1 = frames.get("M1")
        if m1 is not None and recent_gaps(m1, "M1", 120, self.hours) > 3:
            return False
        self._warm.add(key)
        return True

    def recent_spread_stats(self, minutes: int = 60) -> dict:
        if not self.spread_history:
            return {"current": None, "median": None, "max": None}
        cutoff = utcnow() - timedelta(minutes=minutes)
        vals = [s for t, s in self.spread_history if ensure_utc(t) >= cutoff] or [self.spread_history[-1][1]]
        vals_sorted = sorted(vals)
        return {"current": self.spread_history[-1][1], "median": vals_sorted[len(vals_sorted) // 2], "max": max(vals)}

    def status(self) -> dict:
        return {
            "active_provider": self.active.name if self.active else None,
            "quality": self.quality.to_dict(),
            "last_tick": self.last_good_tick.to_dict() if self.last_good_tick else None,
            "providers": [p.describe() for p in self.providers],
            "spread": self.recent_spread_stats(),
            "validation": self.validation_reports,
            "datasets": self.store.datasets(),
        }
