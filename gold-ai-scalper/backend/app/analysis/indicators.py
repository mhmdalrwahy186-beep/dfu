"""Technical indicators (vectorised, causal — value at bar i uses bars <= i only).

Definitions follow the standard references:
* EMA: alpha = 2/(n+1), seeded with the first value (pandas ewm adjust=False).
* RSI, ATR, ADX: Wilder smoothing (alpha = 1/n).
* MACD: EMA12 - EMA26, signal EMA9.
* Stochastic RSI: stochastic of RSI over n, %K smoothed 3, %D 3.
* VWAP: session-anchored. Spot gold has no consolidated exchange volume, so
  the VWAP here is weighted by *broker tick volume* when real volume is
  zero, and is labelled ``tick-volume VWAP``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.core.timeutils import NEW_YORK


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()], axis=1)
    return tr.max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return wilder(true_range(df), n)


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    gain = wilder(d.clip(lower=0), n)
    loss = wilder((-d).clip(lower=0), n)
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    out = out.where(loss != 0, 100.0)
    return out.where(gain.notna())


def macd(s: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    m = s.ewm(span=fast, adjust=False).mean() - s.ewm(span=slow, adjust=False).mean()
    sig = m.ewm(span=signal, adjust=False).mean()
    out = pd.DataFrame({"macd": m, "signal": sig, "hist": m - sig})
    out.iloc[: slow - 1] = np.nan
    return out


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = wilder(true_range(df), n)
    plus_di = 100 * wilder(plus_dm, n) / tr
    minus_di = 100 * wilder(minus_dm, n) / tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return pd.DataFrame({"adx": wilder(dx, n), "plus_di": plus_di, "minus_di": minus_di})


def bollinger(s: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = sma(s, n)
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    return pd.DataFrame({"mid": mid, "upper": mid + k * sd, "lower": mid - k * sd,
                         "pct_b": (s - (mid - k * sd)) / (2 * k * sd).replace(0, np.nan),
                         "width": (2 * k * sd) / mid})


def stoch_rsi(s: pd.Series, n: int = 14, k: int = 3, d: int = 3) -> pd.DataFrame:
    r = rsi(s, n)
    lo, hi = r.rolling(n, min_periods=n).min(), r.rolling(n, min_periods=n).max()
    st = 100 * (r - lo) / (hi - lo).replace(0, np.nan)
    kk = st.rolling(k, min_periods=k).mean()
    return pd.DataFrame({"k": kk, "d": kk.rolling(d, min_periods=d).mean()})


def donchian(df: pd.DataFrame, n: int = 20) -> pd.DataFrame:
    hi = df["high"].rolling(n, min_periods=n).max()
    lo = df["low"].rolling(n, min_periods=n).min()
    return pd.DataFrame({"upper": hi, "lower": lo, "mid": (hi + lo) / 2})


def roc(s: pd.Series, n: int = 10) -> pd.Series:
    return 100 * (s / s.shift(n) - 1)


def trading_day(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Gold trading day (naive midnight timestamps): rolls at 17:00 New York time (DST-aware)."""
    ny = index.tz_convert(NEW_YORK)
    return (ny + pd.Timedelta(hours=7)).tz_localize(None).normalize()


def volume_weights(df: pd.DataFrame) -> tuple[pd.Series, str]:
    rv = df.get("real_volume")
    if rv is not None and float(rv.fillna(0).sum()) > 0:
        return rv.fillna(0), "real"
    tv = df.get("tick_volume")
    if tv is not None and float(tv.fillna(0).sum()) > 0:
        return tv.fillna(0), "tick"
    return pd.Series(1.0, index=df.index), "none"


def vwap(df: pd.DataFrame) -> tuple[pd.Series, str]:
    """Session (trading-day) anchored VWAP. Returns (series, volume_kind)."""
    w, kind = volume_weights(df)
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = pd.Series(trading_day(df.index), index=df.index)
    pv = (tp * w).groupby(day).cumsum()
    vv = w.groupby(day).cumsum()
    return pv / vv.replace(0, np.nan), kind


def volume_profile(df: pd.DataFrame, bins: int = 40) -> dict:
    """Price-by-volume histogram. With tick volume this is a *tick-activity*
    profile, not traded volume; the result says which one it is."""
    w, kind = volume_weights(df)
    if df.empty or kind == "none":
        return {"kind": kind, "levels": [], "poc": None}
    tp = ((df["high"] + df["low"] + df["close"]) / 3).to_numpy()
    hist, edges = np.histogram(tp, bins=bins, weights=w.to_numpy())
    centers = (edges[:-1] + edges[1:]) / 2
    poc = float(centers[int(np.argmax(hist))])
    order = np.argsort(hist)[::-1]
    total, acc, va = hist.sum(), 0.0, []
    for i in order:  # 70% value area
        acc += hist[i]
        va.append(centers[i])
        if acc >= 0.7 * total:
            break
    return {"kind": kind, "poc": poc, "vah": float(max(va)), "val": float(min(va)),
            "levels": [{"price": float(c), "volume": float(h)} for c, h in zip(centers, hist)]}


def compute_all(df: pd.DataFrame) -> pd.DataFrame:
    """Indicator frame for a timeframe (columns used by strategies & features)."""
    out = pd.DataFrame(index=df.index)
    c = df["close"]
    for n in (9, 20, 50, 100, 200):
        out[f"ema{n}"] = ema(c, n)
    out["atr"] = atr(df, 14)
    out["rsi"] = rsi(c, 14)
    m = macd(c)
    out["macd"], out["macd_signal"], out["macd_hist"] = m["macd"], m["signal"], m["hist"]
    a = adx(df, 14)
    out["adx"], out["plus_di"], out["minus_di"] = a["adx"], a["plus_di"], a["minus_di"]
    b = bollinger(c)
    out["bb_upper"], out["bb_mid"], out["bb_lower"], out["bb_pctb"], out["bb_width"] = (
        b["upper"], b["mid"], b["lower"], b["pct_b"], b["width"])
    s = stoch_rsi(c)
    out["stoch_k"], out["stoch_d"] = s["k"], s["d"]
    d = donchian(df, 20)
    out["dc_upper"], out["dc_lower"] = d["upper"], d["lower"]
    out["roc"] = roc(c, 10)
    vw, _ = vwap(df)
    out["vwap"] = vw
    return out
