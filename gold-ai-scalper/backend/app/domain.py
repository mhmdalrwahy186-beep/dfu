"""Core domain types shared across the engine.

Everything is UTC internally. Conversion to Asia/Muscat happens only at the
presentation layer (API serializers / Telegram formatter / frontend).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class DataClass(str, Enum):
    """How trustworthy / timely a price is. Only LIVE may drive live signals."""

    LIVE = "live"
    DELAYED = "delayed"
    HISTORICAL = "historical"  # imported history or historical replay
    SIMULATED = "simulated"  # tests only — never produced by the running app
    UNAVAILABLE = "unavailable"


class Direction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def sign(self) -> int:
        return 1 if self is Direction.BUY else -1

    @property
    def opposite(self) -> "Direction":
        return Direction.SELL if self is Direction.BUY else Direction.BUY


class Decision(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    WAIT = "WAIT"
    NO_TRADE = "NO_TRADE"


class SignalStatus(str, Enum):
    WATCHING = "watching"
    WAITING_CONFIRMATION = "waiting_confirmation"
    READY = "ready"  # published, waiting for price to reach entry zone
    ACTIVE = "active"
    TP1 = "tp1_reached"
    TP2 = "tp2_reached"
    TP3 = "tp3_reached"
    STOP_LOSS = "stop_loss_reached"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    INVALIDATED = "invalidated"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_STATUSES

    @property
    def is_open(self) -> bool:
        return self in (SignalStatus.READY, SignalStatus.ACTIVE, SignalStatus.TP1, SignalStatus.TP2)


TERMINAL_STATUSES = {
    SignalStatus.TP3,
    SignalStatus.STOP_LOSS,
    SignalStatus.EXPIRED,
    SignalStatus.CANCELLED,
    SignalStatus.INVALIDATED,
}

TIMEFRAMES: dict[str, int] = {  # minutes
    "M1": 1,
    "M3": 3,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
}
ANALYSIS_TIMEFRAMES = ["M1", "M3", "M5", "M15", "M30", "H1", "H4"]


@dataclass(slots=True)
class Tick:
    symbol: str
    time: datetime  # UTC, from provider (server) clock
    bid: float
    ask: float
    provider: str
    data_class: DataClass
    received_at: datetime | None = None  # local UTC receive time
    last: float | None = None
    volume: float | None = None

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread(self) -> float:
        return self.ask - self.bid

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["time"] = self.time.isoformat()
        d["received_at"] = self.received_at.isoformat() if self.received_at else None
        d["data_class"] = self.data_class.value
        d["mid"] = self.mid
        d["spread"] = self.spread
        return d


@dataclass(slots=True)
class Candle:
    time: datetime  # bar OPEN time, UTC
    open: float
    high: float
    low: float
    close: float
    tick_volume: float = 0.0
    real_volume: float = 0.0  # exchange volume — almost always 0 for spot gold CFDs
    spread: float | None = None  # in price units when supplied by provider


@dataclass(slots=True)
class Zone:
    kind: str  # order_block, fvg, ifvg, breaker, mitigation, supply, demand, liquidity, sr
    direction: str  # bullish / bearish / neutral
    top: float
    bottom: float
    time: datetime
    timeframe: str
    mitigated: bool = False
    strength: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2

    def contains(self, price: float) -> bool:
        return self.bottom <= price <= self.top

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["time"] = self.time.isoformat()
        return d
