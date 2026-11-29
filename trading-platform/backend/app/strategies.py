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
        "Rate-of-change momentum with RSI 55-72 and above-average volume.",
        {"roc_min": 3.0, "vol_ratio": 1.5, "sl_atr": 1.8, "tp_atr": 4.5}, {"roc_min": [2.0, 3.0, 4.0], "vol_ratio": [1.3, 1.5, 2.0]}),
    "mean_reversion": StrategySpec(
        "mean_reversion", "Bollinger Mean Reversion",
        "Buys closes below the lower band with RSI<30 in non-trending (ADX<20) markets.",
        {"rsi_max": 30.0, "adx_max": 20.0, "sl_atr": 1.5, "tp_atr": 3.5}, {"rsi_max": [25.0, 30.0, 35.0]}),
    "breakout": StrategySpec(
        "breakout", "Donchian Breakout",
        "Close above the prior 20-bar high with volume expansion.",
        {"lookback": 20, "vol_ratio": 1.8, "sl_atr": 2.0, "tp_atr": 5.0}, {"lookback": [20, 30, 55], "vol_ratio": [1.5, 1.8, 2.2]}),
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
        roc = np.full_like(c, np.nan)
        roc[10:] = (c[10:] / c[:-10] - 1) * 100
    return Precomputed(o, h, low, c, v, ind.ema(c, 20), ind.ema(c, 50), ind.ema(c, 200), ind.rsi(c), mh,
                       ind.atr(h, low, c), adx, bu, bm, bl, vr, roc)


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
