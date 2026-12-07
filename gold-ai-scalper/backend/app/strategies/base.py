"""Strategy interface. Strategies are pure functions of a MarketAnalysis."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

import pandas as pd

from app.analysis.mtf import MarketAnalysis
from app.domain import Direction, Zone


@dataclass
class Setup:
    strategy: str
    direction: Direction
    entry_low: float
    entry_high: float
    invalidation: float  # structural level; the stop goes beyond it
    structure_score: float  # 0..1
    liquidity_score: float  # 0..1
    zone_score: float  # 0..1
    setup_time: pd.Timestamp
    reasons: list[str] = field(default_factory=list)
    invalidation_conditions: list[str] = field(default_factory=list)
    targets: list[float] = field(default_factory=list)  # liquidity in trade direction
    confirmed: bool = False
    tags: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def entry_mid(self) -> float:
        return (self.entry_low + self.entry_high) / 2

    @property
    def key(self) -> str:
        return f"{self.strategy}:{self.direction.value}:{self.setup_time.isoformat()}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["direction"] = self.direction.value
        d["setup_time"] = self.setup_time.isoformat()
        return d


class Strategy(Protocol):
    name: str
    label: str

    def evaluate(self, ma: MarketAnalysis, params: dict) -> list[Setup]: ...


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def zone_overlap(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float] | None:
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    return (lo, hi) if hi > lo else None


def in_discount(ma: MarketAnalysis, price: float, direction: Direction) -> float:
    """1.0 if buying in discount / selling in premium of the M15 dealing range."""
    m15 = ma.get("M15")
    if m15 is None or not m15.dealing_range:
        return 0.5
    lo, hi = m15.dealing_range
    pos = (price - lo) / (hi - lo) if hi > lo else 0.5
    if direction is Direction.BUY:
        return 1.0 if pos <= 0.5 else 0.6 if pos <= 0.62 else 0.2
    return 1.0 if pos >= 0.5 else 0.6 if pos >= 0.38 else 0.2


def m1_confirmation(ma: MarketAnalysis, direction: Direction, zone: tuple[float, float], since: pd.Timestamp | None = None,
                    bars: int = 5) -> bool:
    """Closed-candle M1 confirmation inside/near the entry zone.

    Bullish: one of the last ``bars`` M1 candles traded into the zone and the
    last closed candle closes above the zone midpoint with either a bullish
    pattern or a bullish M1 structure break in the window."""
    m1 = ma.get("M1")
    if m1 is None or len(m1.df) < bars + 2:
        return False
    tail = m1.df.iloc[-bars:]
    lo, hi = zone
    mid = (lo + hi) / 2
    last_close = float(tail["close"].iloc[-1])
    recent_events = [e for e in m1.state.events if e.time >= tail.index[0] and (since is None or e.time >= since)]
    pats = {p["name"] for p in m1.patterns}
    if direction is Direction.BUY:
        touched = bool((tail["low"] <= hi).any())
        trig = bool(pats & {"bullish_engulfing", "bullish_pin_bar", "morning_star"}) or any(
            e.direction == "bullish" for e in recent_events)
        return touched and last_close > mid and trig
    touched = bool((tail["high"] >= lo).any())
    trig = bool(pats & {"bearish_engulfing", "bearish_pin_bar", "evening_star"}) or any(
        e.direction == "bearish" for e in recent_events)
    return touched and last_close < mid and trig


def liquidity_targets(ma: MarketAnalysis, direction: Direction, price: float) -> list[float]:
    levels: list[float] = []
    for tf in ("M15", "M5", "H1"):
        a = ma.get(tf)
        if a is None:
            continue
        for lv in a.liquidity:
            if lv.swept:
                continue
            if direction is Direction.BUY and lv.side == "buy_side" and lv.price > price:
                levels.append(lv.price)
            if direction is Direction.SELL and lv.side == "sell_side" and lv.price < price:
                levels.append(lv.price)
    for k, v in (ma.ict.get("levels") or {}).items():
        if k in ("pdh", "pwh") and direction is Direction.BUY and v > price:
            levels.append(v)
        if k in ("pdl", "pwl") and direction is Direction.SELL and v < price:
            levels.append(v)
    return sorted(set(round(x, 2) for x in levels), reverse=direction is Direction.SELL)


def fresh_zones(zones: list[Zone], direction: str, after: pd.Timestamp | None = None) -> list[Zone]:
    return [z for z in zones if z.direction == direction and not z.mitigated and (after is None or z.time >= after)]
