"""Classical technical analysis with explicit definitions.

* **Support/Resistance**: confirmed swing prices clustered within ``tol_atr`` x
  ATR; strength = number of touches; level = cluster mean.
* **Supply/Demand**: a base of 1-3 small candles (body <= 0.5 x ATR) followed
  by a displacement candle; demand if the displacement is up. Zone = base range.
* **Trendline**: line through the last two confirmed swing lows (rising, for an
  up-trendline) or highs (falling); value projected to the last bar.
* **Pivot points**: classic floor pivots from the previous trading day's H/L/C.
* **Range**: Donchian(20) width <= ``range_atr`` x ATR for the last 20 bars.
* **Candlestick patterns** evaluated on the last closed candles.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.analysis.structure import StructureState, displacement_mask
from app.domain import Zone


def support_resistance(state: StructureState, atr_value: float, last_close: float, tol_atr: float = 0.35,
                       max_levels: int = 8) -> list[dict]:
    tol = tol_atr * atr_value
    prices = sorted(s.price for s in state.swings)
    clusters: list[list[float]] = []
    for p in prices:
        if clusters and abs(p - np.mean(clusters[-1])) <= tol:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    levels = [{"price": float(np.mean(c)), "touches": len(c),
               "type": "resistance" if np.mean(c) > last_close else "support"} for c in clusters]
    levels.sort(key=lambda x: (-x["touches"], abs(x["price"] - last_close)))
    return sorted(levels[:max_levels], key=lambda x: x["price"])


def supply_demand(df: pd.DataFrame, atr: pd.Series, tf: str, max_zones: int = 8) -> list[Zone]:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = atr.to_numpy()
    disp = displacement_mask(df, atr).to_numpy()
    zones: list[Zone] = []
    for i in range(3, len(df)):
        if not disp[i] or np.isnan(a[i]):
            continue
        base = []
        for j in range(i - 1, max(i - 4, 0), -1):
            if abs(c[j] - o[j]) <= 0.5 * a[i]:
                base.append(j)
            else:
                break
        if not base:
            continue
        top, bot = float(h[base].max()), float(l[base].min())
        direction = "bullish" if c[i] > o[i] else "bearish"
        z = Zone("demand" if direction == "bullish" else "supply", direction, top, bot, df.index[min(base)], tf,
                 meta={"idx": int(min(base))})
        after = slice(i + 1, len(df))
        z.mitigated = bool((l[after] <= top).any()) if direction == "bullish" else bool((h[after] >= bot).any())
        zones.append(z)
    return zones[-max_zones:]


def trendlines(state: StructureState, n_bars: int) -> dict:
    out = {}
    lows = [s for s in state.swings if s.kind == "low"]
    highs = [s for s in state.swings if s.kind == "high"]
    if len(lows) >= 2 and lows[-1].price > lows[-2].price:
        a, b = lows[-2], lows[-1]
        slope = (b.price - a.price) / max(1, b.idx - a.idx)
        out["support"] = {"slope": slope, "value": b.price + slope * (n_bars - 1 - b.idx),
                          "from": a.time.isoformat(), "to": b.time.isoformat()}
    if len(highs) >= 2 and highs[-1].price < highs[-2].price:
        a, b = highs[-2], highs[-1]
        slope = (b.price - a.price) / max(1, b.idx - a.idx)
        out["resistance"] = {"slope": slope, "value": b.price + slope * (n_bars - 1 - b.idx),
                             "from": a.time.isoformat(), "to": b.time.isoformat()}
    return out


def pivots(prev_high: float, prev_low: float, prev_close: float) -> dict:
    p = (prev_high + prev_low + prev_close) / 3
    r = prev_high - prev_low
    return {"P": p, "R1": 2 * p - prev_low, "S1": 2 * p - prev_high, "R2": p + r, "S2": p - r,
            "R3": prev_high + 2 * (p - prev_low), "S3": prev_low - 2 * (prev_high - p)}


def candle_patterns(df: pd.DataFrame, atr_value: float) -> list[dict]:
    """Patterns completed on the LAST closed candle."""
    if len(df) < 3:
        return []
    o, h, l, c = (df[k].to_numpy()[-3:] for k in ("open", "high", "low", "close"))
    out = []
    body = abs(c[2] - o[2])
    rng = max(h[2] - l[2], 1e-9)
    upper, lower = h[2] - max(o[2], c[2]), min(o[2], c[2]) - l[2]
    if c[2] > o[2] and c[1] < o[1] and c[2] >= o[1] and o[2] <= c[1] and body > abs(c[1] - o[1]):
        out.append({"name": "bullish_engulfing", "direction": "bullish"})
    if c[2] < o[2] and c[1] > o[1] and c[2] <= o[1] and o[2] >= c[1] and body > abs(c[1] - o[1]):
        out.append({"name": "bearish_engulfing", "direction": "bearish"})
    if lower >= 2 * body and lower >= 0.6 * rng and rng >= 0.5 * atr_value:
        out.append({"name": "bullish_pin_bar", "direction": "bullish"})
    if upper >= 2 * body and upper >= 0.6 * rng and rng >= 0.5 * atr_value:
        out.append({"name": "bearish_pin_bar", "direction": "bearish"})
    if h[2] <= h[1] and l[2] >= l[1]:
        out.append({"name": "inside_bar", "direction": "neutral"})
    if body <= 0.1 * rng:
        out.append({"name": "doji", "direction": "neutral"})
    b0 = abs(c[0] - o[0])
    if c[0] < o[0] and abs(c[1] - o[1]) <= 0.3 * b0 and c[2] > o[2] and c[2] > (o[0] + c[0]) / 2:
        out.append({"name": "morning_star", "direction": "bullish"})
    if c[0] > o[0] and abs(c[1] - o[1]) <= 0.3 * b0 and c[2] < o[2] and c[2] < (o[0] + c[0]) / 2:
        out.append({"name": "evening_star", "direction": "bearish"})
    return out


def double_top_bottom(state: StructureState, atr_value: float, tol_atr: float = 0.3) -> list[dict]:
    out = []
    highs = [s for s in state.swings if s.kind == "high"][-3:]
    lows = [s for s in state.swings if s.kind == "low"][-3:]
    if len(highs) >= 2 and abs(highs[-1].price - highs[-2].price) <= tol_atr * atr_value:
        out.append({"name": "double_top", "direction": "bearish", "level": max(highs[-1].price, highs[-2].price)})
    if len(lows) >= 2 and abs(lows[-1].price - lows[-2].price) <= tol_atr * atr_value:
        out.append({"name": "double_bottom", "direction": "bullish", "level": min(lows[-1].price, lows[-2].price)})
    return out


def range_state(df: pd.DataFrame, atr: pd.Series, n: int = 20, range_atr: float = 3.0) -> dict:
    if len(df) < n + 1:
        return {"in_range": False}
    window = df.iloc[-n - 1:-1]  # range defined by the bars BEFORE the last one
    hi, lo = float(window["high"].max()), float(window["low"].min())
    a = float(atr.iloc[-1])
    in_range = (hi - lo) <= range_atr * a
    last = df.iloc[-1]
    breakout = None
    if in_range and last["close"] > hi:
        breakout = "bullish"
    elif in_range and last["close"] < lo:
        breakout = "bearish"
    return {"in_range": bool(in_range), "high": hi, "low": lo, "width_atr": (hi - lo) / a if a else None,
            "breakout": breakout}
