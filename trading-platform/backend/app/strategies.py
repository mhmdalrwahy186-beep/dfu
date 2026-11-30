"""Quantitative strategies — single source of truth for live agents and backtests.

Every signal is computed from causal indicator arrays, so signal[i] depends only on
bars 0..i. Backtests enter on the NEXT bar's open, never on the signal bar.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app import indicators as ind

COMPATIBLE_REGIMES = {
    "trend_following": {"strong_bull", "weak_bull", "strong_bear", "weak_bear"},
    "momentum": {"strong_bull", "weak_bull", "strong_bear", "weak_bear", "high_volatility"},
    "mean_reversion": {"sideways", "low_volatility"},
    "breakout": {"sideways", "low_volatility", "weak_bull", "weak_bear"},
    "trend_pullback": {"strong_bull", "weak_bull", "strong_bear", "weak_bear"},
    "session_breakout": {"sideways", "low_volatility", "weak_bull", "weak_bear", "strong_bull", "strong_bear"},
    "volatility": {"low_volatility", "sideways"},
}


@dataclass
class StrategySpec:
    key: str
    name: str
    description: str
    defaults: dict = field(default_factory=dict)
    grid: dict = field(default_factory=dict)


SPECS: dict[str, StrategySpec] = {
    "trend_following": StrategySpec(
        "trend_following", "EMA Trend Following",
        "Long when EMA20>EMA50>EMA200 with ADX confirming trend strength and MACD momentum; ATR stops.",
        {"adx_min": 20.0, "sl_atr": 2.0, "tp_atr": 5.0}, {"adx_min": [18.0, 20.0, 25.0], "tp_atr": [4.5, 5.0, 6.0]}),
    "momentum": StrategySpec(
        "momentum", "Volume-Confirmed Momentum",
        "Rate-of-change momentum with RSI 55-72 and above-average volume (volume filter skipped when the data has none).",
        {"roc_min": 3.0, "vol_ratio": 1.5, "sl_atr": 1.8, "tp_atr": 4.5}, {"roc_min": [2.0, 3.0, 4.0], "vol_ratio": [1.3, 1.5, 2.0]}),
    "mean_reversion": StrategySpec(
        "mean_reversion", "Bollinger Mean Reversion",
        "Buys closes below the lower band with RSI<30 in non-trending (ADX<20) markets.",
        {"rsi_max": 30.0, "adx_max": 20.0, "sl_atr": 1.5, "tp_atr": 3.5}, {"rsi_max": [25.0, 30.0, 35.0]}),
    "breakout": StrategySpec(
        "breakout", "Donchian Breakout",
        "Close above the prior 20-bar high with volume expansion (volume filter skipped when the data has none).",
        {"lookback": 20, "vol_ratio": 1.8, "sl_atr": 2.0, "tp_atr": 5.0}, {"lookback": [20, 30, 55], "vol_ratio": [1.5, 1.8, 2.2]}),
    "trend_pullback": StrategySpec(
        "trend_pullback", "Trend Pullback (gold)",
        "In an EMA50>EMA200 trend, buys a pullback that tags the EMA20 and closes back above it with RSI 40-60 "
        "and turning MACD momentum. Suited to trending metals.",
        {"rsi_low": 40.0, "rsi_high": 60.0, "touch_pct": 0.15, "sl_atr": 1.5, "tp_atr": 3.5},
        {"rsi_low": [35.0, 40.0], "touch_pct": [0.1, 0.15, 0.25], "tp_atr": [3.5, 4.0]}),
    "session_breakout": StrategySpec(
        "session_breakout", "London Session Breakout (gold)",
        "Builds the Asian-session range (00:00-07:00 UTC) and trades a close above/below it between 07:00 and "
        "12:00 UTC when the range is neither too narrow nor too wide versus ATR. Use on 1h or lower timeframes.",
        {"start_hour": 7, "end_hour": 12, "min_range_atr": 0.8, "max_range_atr": 4.0, "sl_atr": 1.5, "tp_atr": 3.5},
        {"min_range_atr": [0.6, 0.8, 1.0], "tp_atr": [3.0, 3.5, 4.0]}),
    "volatility": StrategySpec(
        "volatility", "Volatility Squeeze Expansion",
        "Bollinger bandwidth in its lowest 20% then a close above the upper band.",
        {"squeeze_pct": 20.0, "sl_atr": 1.8, "tp_atr": 4.5}, {"squeeze_pct": [15.0, 20.0, 30.0]}),
}


@dataclass
class Precomputed:
    o: np.ndarray
    h: np.ndarray
    low: np.ndarray
    c: np.ndarray
    v: np.ndarray
    ema20: np.ndarray
    ema50: np.ndarray
    ema200: np.ndarray
    rsi: np.ndarray
    macd_hist: np.ndarray
    atr: np.ndarray
    adx: np.ndarray
    bb_up: np.ndarray
    bb_mid: np.ndarray
    bb_low: np.ndarray
    vol_ratio: np.ndarray
    roc10: np.ndarray
    hour: np.ndarray   # UTC hour of each bar's open
    day: np.ndarray    # UTC calendar day ordinal of each bar


def precompute(candles) -> Precomputed:
    a = ind.arrays(candles)
    o, h, low, c, v = a["open"], a["high"], a["low"], a["close"], a["volume"]
    _, _, mh = ind.macd(c)
    bu, bm, bl = ind.bollinger(c)
    adx, _, _ = ind.adx(h, low, c)
    vavg = ind.sma(v, 20)
    prev_avg = np.roll(vavg, 1)
    prev_avg[0] = np.nan
    with np.errstate(divide="ignore", invalid="ignore"):
        vr = np.where(prev_avg > 0, v / prev_avg, np.nan)
        if len(v) and not np.any(v > 0):
            # The data source reports no volume at all (e.g. spot gold from a forex data API): the volume
            # filter cannot be evaluated, so it is neutral. Validation decides whether the strategy still works.
            vr = np.full_like(c, np.inf)
        roc = np.full_like(c, np.nan)
        roc[10:] = (c[10:] / c[:-10] - 1) * 100
    hour = np.array([cd.open_time.hour for cd in candles], dtype=int)
    day = np.array([cd.open_time.toordinal() for cd in candles], dtype=int)
    return Precomputed(o, h, low, c, v, ind.ema(c, 20), ind.ema(c, 50), ind.ema(c, 200), ind.rsi(c), mh,
                       ind.atr(h, low, c), adx, bu, bm, bl, vr, roc, hour, day)


def _rolling_max_prior(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    for i in range(n, len(x)):
        out[i] = x[i - n:i].max()
    return out


def _rolling_min_prior(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    for i in range(n, len(x)):
        out[i] = x[i - n:i].min()
    return out


def signals(key: str, p: Precomputed, params: dict | None = None, allow_short: bool = False) -> np.ndarray:
    """Return array of +1 (long), -1 (short), 0 (flat) per bar."""
    prm = {**SPECS[key].defaults, **(params or {})}
    c = p.c
    sig = np.zeros(len(c), dtype=int)
    with np.errstate(invalid="ignore"):
        if key == "trend_following":
            up = (p.ema20 > p.ema50) & (p.ema50 > p.ema200) & (c > p.ema20) & (p.adx > prm["adx_min"]) & (p.macd_hist > 0)
            dn = (p.ema20 < p.ema50) & (p.ema50 < p.ema200) & (c < p.ema20) & (p.adx > prm["adx_min"]) & (p.macd_hist < 0)
            # only fresh signals: condition true now but not on previous bar
            sig[1:] = np.where(up[1:] & ~up[:-1], 1, np.where(dn[1:] & ~dn[:-1], -1, 0))
        elif key == "momentum":
            up = (p.roc10 > prm["roc_min"]) & (p.rsi > 55) & (p.rsi < 72) & (p.vol_ratio > prm["vol_ratio"]) & (c > p.ema50)
            dn = (p.roc10 < -prm["roc_min"]) & (p.rsi < 45) & (p.rsi > 28) & (p.vol_ratio > prm["vol_ratio"]) & (c < p.ema50)
            sig = np.where(up, 1, np.where(dn, -1, 0))
        elif key == "mean_reversion":
            up = (c < p.bb_low) & (p.rsi < prm["rsi_max"]) & (p.adx < prm["adx_max"])
            dn = (c > p.bb_up) & (p.rsi > 100 - prm["rsi_max"]) & (p.adx < prm["adx_max"])
            sig = np.where(up, 1, np.where(dn, -1, 0))
        elif key == "breakout":
            n = int(prm["lookback"])
            hi, lo = _rolling_max_prior(p.h, n), _rolling_min_prior(p.low, n)
            up = (c > hi) & (p.vol_ratio > prm["vol_ratio"])
            dn = (c < lo) & (p.vol_ratio > prm["vol_ratio"])
            sig = np.where(up, 1, np.where(dn, -1, 0))
        elif key == "trend_pullback":
            tp = prm["touch_pct"] / 100
            prev_mh = np.roll(p.macd_hist, 1)
            prev_mh[0] = np.nan
            up = ((p.ema50 > p.ema200) & (c > p.ema200) & (p.low <= p.ema20 * (1 + tp)) & (c > p.ema20)
                  & (p.rsi >= prm["rsi_low"]) & (p.rsi <= prm["rsi_high"]) & (p.macd_hist > prev_mh))
            dn = ((p.ema50 < p.ema200) & (c < p.ema200) & (p.h >= p.ema20 * (1 - tp)) & (c < p.ema20)
                  & (p.rsi <= 100 - prm["rsi_low"]) & (p.rsi >= 100 - prm["rsi_high"]) & (p.macd_hist < prev_mh))
            sig[1:] = np.where(up[1:] & ~up[:-1], 1, np.where(dn[1:] & ~dn[:-1], -1, 0))
        elif key == "session_breakout":
            # Causal: the Asian range only uses bars of the same UTC day that already closed before 07:00.
            start, end = int(prm["start_hour"]), int(prm["end_hour"])
            hi = lo = np.nan
            cur_day, traded = None, False
            for i in range(len(c)):
                if p.day[i] != cur_day:
                    cur_day, hi, lo, traded = p.day[i], np.nan, np.nan, False
                if p.hour[i] < start:
                    hi = p.h[i] if np.isnan(hi) else max(hi, p.h[i])
                    lo = p.low[i] if np.isnan(lo) else min(lo, p.low[i])
                    continue
                if traded or p.hour[i] >= end or np.isnan(hi) or np.isnan(p.atr[i]) or i == 0:
                    continue
                width = (hi - lo) / p.atr[i]
                if not (prm["min_range_atr"] <= width <= prm["max_range_atr"]):
                    continue
                if c[i] > hi >= c[i - 1]:
                    sig[i], traded = 1, True
                elif c[i] < lo <= c[i - 1]:
                    sig[i], traded = -1, True
        elif key == "volatility":
            width = (p.bb_up - p.bb_low) / p.bb_mid
            pct = np.full_like(c, np.nan)
            for i in range(120, len(c)):
                w = width[i - 120:i]
                w = w[~np.isnan(w)]
                if len(w):
                    pct[i] = (w < width[i - 1]).mean() * 100 if not np.isnan(width[i - 1]) else np.nan
            squeezed = pct < prm["squeeze_pct"]
            up = squeezed & (c > p.bb_up)
            dn = squeezed & (c < p.bb_low)
            sig = np.where(up, 1, np.where(dn, -1, 0))
        else:
            raise KeyError(key)
    sig = np.where(np.isnan(p.atr), 0, sig)
    if not allow_short:
        sig = np.where(sig < 0, 0, sig)
    return sig.astype(int)


def levels(key: str, p: Precomputed, i: int, direction: int, params: dict | None = None) -> tuple[float, float, float]:
    """Entry reference, stop and target for a signal at bar i (entry reference = close[i])."""
    prm = {**SPECS[key].defaults, **(params or {})}
    entry, a = float(p.c[i]), float(p.atr[i])
    if key == "mean_reversion":
        target = float(p.bb_mid[i])
        tp_dist = max(abs(target - entry), prm["tp_atr"] * a * 0.5)
    else:
        tp_dist = prm["tp_atr"] * a
    sl_dist = prm["sl_atr"] * a
    return entry, entry - direction * sl_dist, entry + direction * tp_dist
