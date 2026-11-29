"""Deterministic technical indicators (NumPy). No LLM is involved in any calculation.

All functions are causal: the value at index i only uses data up to and including i,
which prevents look-ahead bias in backtests.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.market.types import Candle


def arrays(candles: list[Candle]) -> dict[str, np.ndarray]:
    return {
        "open": np.array([c.open for c in candles], dtype=float),
        "high": np.array([c.high for c in candles], dtype=float),
        "low": np.array([c.low for c in candles], dtype=float),
        "close": np.array([c.close for c in candles], dtype=float),
        "volume": np.array([c.volume for c in candles], dtype=float),
    }


def sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan, dtype=float)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan, dtype=float)
    if len(x) < n:
        return out
    k = 2 / (n + 1)
    out[n - 1] = x[:n].mean()
    for i in range(n, len(x)):
        out[i] = x[i] * k + out[i - 1] * (1 - k)
    return out


def _wilder(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan, dtype=float)
    if len(x) < n:
        return out
    out[n - 1] = np.nanmean(x[:n])
    for i in range(n, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    out = np.full_like(close, np.nan, dtype=float)
    if len(close) <= n:
        return out
    d = np.diff(close)
    gain = np.where(d > 0, d, 0.0)
    loss = np.where(d < 0, -d, 0.0)
    ag, al = _wilder(gain, n), _wilder(loss, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = ag / al
        r = 100 - 100 / (1 + rs)
    r = np.where(al == 0, 100.0, r)
    r = np.where((ag == 0) & (al == 0), 50.0, r)
    out[1:] = r
    out[: n] = np.nan
    return out


def macd(close: np.ndarray, fast=12, slow=26, signal=9):
    line = ema(close, fast) - ema(close, slow)
    valid = ~np.isnan(line)
    sig = np.full_like(close, np.nan, dtype=float)
    if valid.sum() >= signal:
        idx = np.where(valid)[0]
        sig[idx] = ema(line[idx], signal)
    return line, sig, line - sig


def bollinger(close: np.ndarray, n=20, k=2.0):
    mid = sma(close, n)
    std = np.full_like(close, np.nan, dtype=float)
    for i in range(n - 1, len(close)):
        std[i] = close[i - n + 1: i + 1].std()
    return mid + k * std, mid, mid - k * std


def true_range(h, low, c):
    prev = np.roll(c, 1)
    prev[0] = c[0]
    return np.maximum.reduce([h - low, np.abs(h - prev), np.abs(low - prev)])


def atr(h, low, c, n=14):
    return _wilder(true_range(h, low, c), n)


def adx(h, low, c, n=14):
    up = np.diff(h, prepend=h[0])
    dn = -np.diff(low, prepend=low[0])
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = _wilder(true_range(h, low, c), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100 * _wilder(plus_dm, n) / tr
        mdi = 100 * _wilder(minus_dm, n) / tr
        dx = 100 * np.abs(pdi - mdi) / (pdi + mdi)
    dx = np.nan_to_num(dx, nan=0.0)
    a = np.full_like(c, np.nan, dtype=float)
    start = 2 * n - 1
    if len(c) > start:
        a[start] = dx[n:start + 1].mean()
        for i in range(start + 1, len(c)):
            a[i] = (a[i - 1] * (n - 1) + dx[i]) / n
    return a, pdi, mdi


def stoch_rsi(close, n=14, k=3, d=3):
    r = rsi(close, n)
    out = np.full_like(close, np.nan, dtype=float)
    for i in range(len(close)):
        w = r[max(0, i - n + 1): i + 1]
        if i >= 2 * n - 1 and not np.isnan(w).any():
            lo, hi = w.min(), w.max()
            out[i] = 0.5 if hi == lo else (r[i] - lo) / (hi - lo)
    kk = sma(np.nan_to_num(out, nan=0.5), k)
    dd = sma(kk, d)
    kk[np.isnan(out)] = np.nan
    return kk * 100, dd * 100


def vwap(h, low, c, v, window: int | None = None):
    tp = (h + low + c) / 3
    if window:
        num = np.convolve(tp * v, np.ones(window), "full")[: len(c)]
        den = np.convolve(v, np.ones(window), "full")[: len(c)]
    else:
        num, den = np.cumsum(tp * v), np.cumsum(v)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den > 0, num / den, np.nan)


def fibonacci_levels(h, low, lookback=100) -> dict[str, float]:
    hi, lo = float(np.max(h[-lookback:])), float(np.min(low[-lookback:]))
    rng = hi - lo
    return {f"{r:.3f}": hi - r * rng for r in (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0)}


def swing_points(h, low, k=3):
    highs, lows = [], []
    for i in range(k, len(h) - k):
        if h[i] == max(h[i - k: i + k + 1]):
            highs.append(i)
        if low[i] == min(low[i - k: i + k + 1]):
            lows.append(i)
    return highs, lows


def support_resistance(h, low, c, k=3, tolerance=0.006, max_levels=4):
    highs, lows = swing_points(h, low, k)
    pts = [h[i] for i in highs] + [low[i] for i in lows]
    levels: list[list[float]] = []
    for p in sorted(pts):
        if levels and abs(p - np.mean(levels[-1])) / p < tolerance:
            levels[-1].append(p)
        else:
            levels.append([p])
    scored = sorted(((float(np.mean(lv)), len(lv)) for lv in levels), key=lambda x: -x[1])
    price = c[-1]
    support = sorted([lvl for lvl in scored if lvl[0] < price], key=lambda x: -x[0])[:max_levels]
    resistance = sorted([lvl for lvl in scored if lvl[0] > price], key=lambda x: x[0])[:max_levels]
    return [{"price": p, "touches": t} for p, t in support], [{"price": p, "touches": t} for p, t in resistance]


def trendline(values: np.ndarray, idx: list[int]):
    """Least-squares line through the last swing points. Returns slope per bar (relative) and projected value."""
    if len(idx) < 3:
        return None
    x = np.array(idx[-5:], dtype=float)
    y = values[idx[-5:]]
    slope, intercept = np.polyfit(x, y, 1)
    proj = slope * (len(values) - 1) + intercept
    return {"slope_pct_per_bar": float(slope / y.mean() * 100), "projected": float(proj)}


def candlestick_patterns(o, h, low, c) -> list[str]:
    if len(c) < 3:
        return []
    pats = []
    body = abs(c[-1] - o[-1])
    rng = h[-1] - low[-1] or 1e-12
    upper = h[-1] - max(c[-1], o[-1])
    lower = min(c[-1], o[-1]) - low[-1]
    if body / rng < 0.1:
        pats.append("doji")
    if lower > 2 * body and upper < body and c[-1] >= o[-1]:
        pats.append("hammer")
    if upper > 2 * body and lower < body and c[-1] <= o[-1]:
        pats.append("shooting_star")
    if c[-2] < o[-2] and c[-1] > o[-1] and c[-1] >= o[-2] and o[-1] <= c[-2]:
        pats.append("bullish_engulfing")
    if c[-2] > o[-2] and c[-1] < o[-1] and c[-1] <= o[-2] and o[-1] >= c[-2]:
        pats.append("bearish_engulfing")
    if c[-3] < o[-3] and abs(c[-2] - o[-2]) < abs(c[-3] - o[-3]) * 0.3 and c[-1] > o[-1] and c[-1] > (o[-3] + c[-3]) / 2:
        pats.append("morning_star")
    if c[-3] > o[-3] and abs(c[-2] - o[-2]) < abs(c[-3] - o[-3]) * 0.3 and c[-1] < o[-1] and c[-1] < (o[-3] + c[-3]) / 2:
        pats.append("evening_star")
    return pats


def chart_patterns(h, low, c, k=3, tol=0.01) -> list[str]:
    highs, lows = swing_points(h, low, k)
    pats = []
    if len(highs) >= 2 and abs(h[highs[-1]] - h[highs[-2]]) / h[highs[-1]] < tol and c[-1] < min(low[highs[-2]:highs[-1] + 1]):
        pats.append("double_top_confirmed")
    if len(lows) >= 2 and abs(low[lows[-1]] - low[lows[-2]]) / low[lows[-1]] < tol and c[-1] > max(h[lows[-2]:lows[-1] + 1]):
        pats.append("double_bottom_confirmed")
    if len(highs) >= 3 and len(lows) >= 3:
        hs = [h[i] for i in highs[-3:]]
        ls = [low[i] for i in lows[-3:]]
        if hs[0] > hs[1] > hs[2] and ls[0] < ls[1] < ls[2]:
            pats.append("symmetrical_triangle")
    return pats


def market_structure(h, low, k=3) -> str:
    highs, lows = swing_points(h, low, k)
    if len(highs) < 2 or len(lows) < 2:
        return "undetermined"
    hh = h[highs[-1]] > h[highs[-2]]
    hl = low[lows[-1]] > low[lows[-2]]
    if hh and hl:
        return "bullish_hh_hl"
    if not hh and not hl:
        return "bearish_lh_ll"
    return "mixed"


def rsi_divergence(c, r, low, h, k=3) -> str | None:
    highs, lows = swing_points(h, low, k)
    if len(lows) >= 2:
        a, b = lows[-2], lows[-1]
        if low[b] < low[a] and r[b] > r[a] and not np.isnan(r[a]):
            return "bullish"
    if len(highs) >= 2:
        a, b = highs[-2], highs[-1]
        if h[b] > h[a] and r[b] < r[a] and not np.isnan(r[a]):
            return "bearish"
    return None


@dataclass
class IndicatorSet:
    close: float
    rsi: float
    macd: float
    macd_signal: float
    macd_hist: float
    ema: dict[int, float]
    sma50: float
    bb_upper: float
    bb_mid: float
    bb_lower: float
    atr: float
    atr_pct: float
    adx: float
    plus_di: float
    minus_di: float
    stoch_k: float
    stoch_d: float
    vwap: float
    fib: dict[str, float]
    support: list[dict]
    resistance: list[dict]
    candles: list[str]
    patterns: list[str]
    structure: str
    divergence: str | None
    trend_high: dict | None
    trend_low: dict | None
    volume_ratio: float
    roc_10: float
    breakout_up: bool
    breakout_down: bool

    def as_dict(self) -> dict:
        def f(x):
            if isinstance(x, float):
                return None if np.isnan(x) else round(x, 8)
            return x
        return {k: (f(v) if not isinstance(v, dict) else {str(kk): f(vv) for kk, vv in v.items()}) for k, v in self.__dict__.items()}


def _last(x: np.ndarray) -> float:
    return float(x[-1]) if len(x) else float("nan")


def compute(candles: list[Candle]) -> IndicatorSet | None:
    if len(candles) < 60:
        return None
    a = arrays(candles)
    o, h, low, c, v = a["open"], a["high"], a["low"], a["close"], a["volume"]
    ml, ms, mh = macd(c)
    bu, bm, bl = bollinger(c)
    at = atr(h, low, c)
    ad, pdi, mdi = adx(h, low, c)
    sk, sd = stoch_rsi(c)
    r = rsi(c)
    sup, res = support_resistance(h, low, c)
    sh, sl = swing_points(h, low)
    vol_avg = v[-21:-1].mean() if len(v) > 21 else v.mean()
    prior_high = h[-21:-1].max()
    prior_low = low[-21:-1].min()
    return IndicatorSet(
        close=float(c[-1]), rsi=_last(r), macd=_last(ml), macd_signal=_last(ms), macd_hist=_last(mh),
        ema={n: _last(ema(c, n)) for n in (9, 20, 50, 100, 200)}, sma50=_last(sma(c, 50)),
        bb_upper=_last(bu), bb_mid=_last(bm), bb_lower=_last(bl), atr=_last(at), atr_pct=_last(at) / c[-1] * 100,
        adx=_last(ad), plus_di=_last(pdi), minus_di=_last(mdi), stoch_k=_last(sk), stoch_d=_last(sd),
        vwap=_last(vwap(h, low, c, v, window=24)), fib=fibonacci_levels(h, low), support=sup, resistance=res,
        candles=candlestick_patterns(o, h, low, c), patterns=chart_patterns(h, low, c),
        structure=market_structure(h, low), divergence=rsi_divergence(c, r, low, h),
        trend_high=trendline(h, sh), trend_low=trendline(low, sl),
        volume_ratio=float(v[-1] / vol_avg) if vol_avg > 0 else 1.0,
        roc_10=float((c[-1] / c[-11] - 1) * 100) if len(c) > 11 else 0.0,
        breakout_up=bool(c[-1] > prior_high), breakout_down=bool(c[-1] < prior_low),
    )
