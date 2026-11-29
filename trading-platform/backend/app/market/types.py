"""Normalized market data types shared by every provider."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class DataMode(StrEnum):
    LIVE = "LIVE"
    DELAYED = "DELAYED"
    HISTORICAL = "HISTORICAL"
    SIMULATED = "SIMULATED"
    UNAVAILABLE = "UNAVAILABLE"


TIMEFRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"]
TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}


@dataclass(frozen=True, slots=True)
class Candle:
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    closed: bool = True


@dataclass(slots=True)
class OrderBook:
    bids: list[tuple[float, float]]  # (price, qty), best first
    asks: list[tuple[float, float]]
    timestamp: datetime
    # False when the venue only provides top-of-book quotes (typical for MT5 CFD brokers).
    depth_available: bool = True

    @property
    def best_bid(self) -> float | None:
        return self.bids[0][0] if self.bids else None

    @property
    def best_ask(self) -> float | None:
        return self.asks[0][0] if self.asks else None

    @property
    def mid(self) -> float | None:
        if self.best_bid is None or self.best_ask is None:
            return None
        return (self.best_bid + self.best_ask) / 2

    @property
    def spread_pct(self) -> float | None:
        m = self.mid
        if not m:
            return None
        return (self.best_ask - self.best_bid) / m  # type: ignore[operator]


@dataclass(slots=True)
class Ticker:
    symbol: str
    last: float
    bid: float | None
    ask: float | None
    volume_24h: float
    quote_volume_24h: float | None  # None when the venue does not report it (MT5 tick volume only)
    change_pct_24h: float
    timestamp: datetime


@dataclass(slots=True)
class SymbolRules:
    symbol: str
    base_asset: str
    quote_asset: str
    min_qty: float
    step_size: float
    min_notional: float
    tick_size: float
    status: str = "TRADING"
    contract_size: float = 1.0          # units per lot (MT5); quantities are kept in units internally
    max_qty: float | None = None
    min_stop_distance: float = 0.0      # broker stops level, in price units


@dataclass(slots=True)
class MarketContext:
    """Immutable-by-convention snapshot every agent evaluates independently."""

    symbol: str
    asset_class: str
    data_mode: DataMode
    captured_at: datetime
    candles: dict[str, list[Candle]] = field(default_factory=dict)  # timeframe -> candles
    order_book: OrderBook | None = None
    ticker: Ticker | None = None
    rules: SymbolRules | None = None
    funding_rate: float | None = None
    open_interest: float | None = None
    quality: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    snapshot_id: str | None = None

    @property
    def price(self) -> float | None:
        if self.ticker:
            return self.ticker.last
        tf = next(iter(self.candles), None)
        return self.candles[tf][-1].close if tf and self.candles[tf] else None

    def age_seconds(self, now: datetime | None = None) -> float:
        now = now or datetime.now(UTC)
        return (now - self.captured_at).total_seconds()


class MarketDataUnavailable(RuntimeError):
    """Raised when a real provider cannot deliver data. Never replaced with fake data."""
