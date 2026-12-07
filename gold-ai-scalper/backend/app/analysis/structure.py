"""Market structure: swings, BOS, CHoCH, MSS, displacement.

Precise definitions (all parameters configurable):

* **Swing high** at bar i: ``high[i]`` is strictly greater than the highs of the
  ``left`` bars before and >= the highs of the ``right`` bars after. It is only
  *known* at bar ``i + right`` (confirmation delay — no look-ahead).
* **BOS** (break of structure): a bar *closes* beyond the most recent
  confirmed, unbroken swing in the direction of the prevailing trend.
* **CHoCH** (change of character): the first close beyond the most recent
  confirmed swing *against* the prevailing trend.
* **MSS** (market structure shift): a CHoCH whose breaking leg contains a
  displacement candle.
* **Displacement**: candle body >= ``disp_atr`` x ATR(14) and body/range >= ``disp_body_ratio``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.analysis.indicators import atr as atr_fn


@dataclass
class Swing:
    idx: int
    time: pd.Timestamp
    price: float
    kind: str  # "high" / "low"
    confirmed_idx: int
    broken: bool = False


@dataclass
class StructureEvent:
    idx: int
    time: pd.Timestamp
    kind: str  # BOS / CHoCH / MSS
    direction: str  # bullish / bearish
    level: float
    swing_idx: int
    displacement: bool


@dataclass
class StructureState:
    trend: str  # bullish / bearish / neutral
    swings: list[Swing] = field(default_factory=list)
    events: list[StructureEvent] = field(default_factory=list)
    last_high: Swing | None = None
    last_low: Swing | None = None

    def last_event(self, direction: str | None = None) -> StructureEvent | None:
        for e in reversed(self.events):
            if direction is None or e.direction == direction:
                return e
        return None

    def recent_events(self, n_bars: int, last_idx: int) -> list[StructureEvent]:
        return [e for e in self.events if e.idx >= last_idx - n_bars]


def find_swings(df: pd.DataFrame, left: int = 3, right: int = 3) -> list[Swing]:
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    out: list[Swing] = []
    for i in range(left, n - right):
        if h[i] > h[i - left:i].max() and h[i] >= h[i + 1:i + right + 1].max():
            out.append(Swing(i, df.index[i], float(h[i]), "high", i + right))
        if l[i] < l[i - left:i].min() and l[i] <= l[i + 1:i + right + 1].min():
            out.append(Swing(i, df.index[i], float(l[i]), "low", i + right))
    out.sort(key=lambda s: (s.confirmed_idx, s.idx))
    return out


def displacement_mask(df: pd.DataFrame, atr_series: pd.Series | None = None, disp_atr: float = 1.5,
                      body_ratio: float = 0.6) -> pd.Series:
    a = atr_series if atr_series is not None else atr_fn(df, 14)
    body = (df["close"] - df["open"]).abs()
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    return ((body >= disp_atr * a) & (body / rng >= body_ratio)).fillna(False)


def analyze_structure(df: pd.DataFrame, left: int = 3, right: int = 3, disp_atr: float = 1.5,
                      body_ratio: float = 0.6, disp_lookback: int = 5) -> StructureState:
    state = StructureState(trend="neutral")
    if len(df) < left + right + 5:
        return state
    swings = find_swings(df, left, right)
    state.swings = swings
    disp = displacement_mask(df, None, disp_atr, body_ratio).to_numpy()
    close = df["close"].to_numpy()
    by_conf: dict[int, list[Swing]] = {}
    for s in swings:
        by_conf.setdefault(s.confirmed_idx, []).append(s)
    last_high: Swing | None = None
    last_low: Swing | None = None
    trend = "neutral"
    for i in range(len(df)):
        for s in by_conf.get(i, []):
            if s.kind == "high":
                last_high = s
            else:
                last_low = s
        if last_high is not None and not last_high.broken and close[i] > last_high.price and i > last_high.idx:
            last_high.broken = True
            has_disp = bool(disp[max(last_high.idx, i - disp_lookback):i + 1].any())
            kind = "BOS" if trend == "bullish" else ("MSS" if has_disp else "CHoCH")
            if trend == "neutral":
                kind = "BOS"
            state.events.append(StructureEvent(i, df.index[i], kind, "bullish", last_high.price, last_high.idx, has_disp))
            trend = "bullish"
        if last_low is not None and not last_low.broken and close[i] < last_low.price and i > last_low.idx:
            last_low.broken = True
            has_disp = bool(disp[max(last_low.idx, i - disp_lookback):i + 1].any())
            kind = "BOS" if trend == "bearish" else ("MSS" if has_disp else "CHoCH")
            if trend == "neutral":
                kind = "BOS"
            state.events.append(StructureEvent(i, df.index[i], kind, "bearish", last_low.price, last_low.idx, has_disp))
            trend = "bearish"
    state.trend = trend
    state.last_high, state.last_low = last_high, last_low
    return state


def dealing_range(state: StructureState, df: pd.DataFrame, lookback: int = 120) -> tuple[float, float] | None:
    """Most recent significant range: highest confirmed swing high and lowest
    confirmed swing low within ``lookback`` bars (external liquidity)."""
    n = len(df)
    hs = [s.price for s in state.swings if s.kind == "high" and s.idx >= n - lookback]
    ls = [s.price for s in state.swings if s.kind == "low" and s.idx >= n - lookback]
    if not hs or not ls:
        return None
    hi, lo = max(hs), min(ls)
    return (lo, hi) if hi > lo else None


def premium_discount(price: float, rng: tuple[float, float] | None) -> tuple[str, float | None]:
    if rng is None:
        return "unknown", None
    lo, hi = rng
    pos = (price - lo) / (hi - lo)
    if pos > 0.5:
        return "premium", pos
    if pos < 0.5:
        return "discount", pos
    return "equilibrium", pos


def ema_trend(close: float, ema50: float | None, ema200: float | None, ema200_prev: float | None) -> str:
    if ema50 is None or ema200 is None or np.isnan(ema50) or np.isnan(ema200):
        return "neutral"
    slope_up = ema200_prev is not None and not np.isnan(ema200_prev) and ema200 > ema200_prev
    slope_dn = ema200_prev is not None and not np.isnan(ema200_prev) and ema200 < ema200_prev
    if close > ema50 > ema200 and slope_up:
        return "bullish"
    if close < ema50 < ema200 and slope_dn:
        return "bearish"
    return "neutral"
