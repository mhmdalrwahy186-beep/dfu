"""Market data provider interface.

Providers are *read-only*. No provider exposes, imports or calls any order /
position / account-modification function. ``tests/test_no_execution.py``
enforces this statically.
"""
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime

import pandas as pd

from app.domain import DataClass, Tick


@dataclass(frozen=True)
class Capabilities:
    bid_ask: bool
    candles: bool
    ticks: bool
    live_capable: bool  # may drive LIVE signals (real-time bid/ask from a tradable venue)
    requests_per_minute: int | None = None
    requests_per_day: int | None = None
    paid: bool = False
    notes: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class ProviderError(Exception):
    """Recoverable provider failure (network, rate-limit, plan restriction...)."""


class PlanRestricted(ProviderError):
    """The configured key/plan does not include this data."""


@dataclass
class ProviderHealth:
    connected: bool = False
    last_tick_at: datetime | None = None
    last_error: str | None = None
    last_error_at: datetime | None = None
    errors: int = 0
    requests_today: int = 0
    symbol: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("last_tick_at", "last_error_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


class RateLimiter:
    """Sliding-window limiter for free-tier quotas (per minute and per day)."""

    def __init__(self, per_minute: int | None, per_day: int | None):
        self.per_minute = per_minute
        self.per_day = per_day
        self._minute: deque[float] = deque()
        self._day: deque[float] = deque()

    def _trim(self, now: float) -> None:
        while self._minute and now - self._minute[0] > 60:
            self._minute.popleft()
        while self._day and now - self._day[0] > 86400:
            self._day.popleft()

    def can_request(self) -> bool:
        now = time.monotonic()
        self._trim(now)
        if self.per_minute and len(self._minute) >= self.per_minute:
            return False
        if self.per_day and len(self._day) >= self.per_day:
            return False
        return True

    def record(self) -> None:
        now = time.monotonic()
        self._minute.append(now)
        self._day.append(now)

    async def acquire(self) -> None:
        if self.per_day:
            self._trim(time.monotonic())
            if len(self._day) >= self.per_day:
                raise ProviderError("daily free-tier quota exhausted")
        while not self.can_request():
            await asyncio.sleep(0.5)
        self.record()

    @property
    def used_today(self) -> int:
        self._trim(time.monotonic())
        return len(self._day)


class MarketDataProvider(ABC):
    name: str = "base"
    capabilities: Capabilities
    data_class: DataClass = DataClass.UNAVAILABLE

    def __init__(self) -> None:
        self.health = ProviderHealth()
        caps = getattr(self, "capabilities", None)
        self.limiter = RateLimiter(caps.requests_per_minute if caps else None, caps.requests_per_day if caps else None)

    @property
    def configured(self) -> bool:
        return True

    async def connect(self) -> bool:
        return True

    async def disconnect(self) -> None:
        return None

    @abstractmethod
    async def get_tick(self) -> Tick | None: ...

    @abstractmethod
    async def get_candles(self, timeframe: str, count: int = 500, start: datetime | None = None,
                          end: datetime | None = None) -> pd.DataFrame: ...

    def mark_error(self, err: Exception | str) -> None:
        from app.core.timeutils import utcnow

        self.health.errors += 1
        self.health.last_error = str(err)[:500]
        self.health.last_error_at = utcnow()

    def describe(self) -> dict:
        return {
            "name": self.name,
            "configured": self.configured,
            "data_class": self.data_class.value,
            "capabilities": self.capabilities.to_dict(),
            "health": self.health.to_dict(),
            "requests_today": self.limiter.used_today,
        }
