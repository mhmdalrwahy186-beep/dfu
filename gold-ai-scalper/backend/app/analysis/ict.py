"""ICT concepts: key levels, Asian range, OTE, Power of Three, kill zones.

* Previous Day / Week High-Low use the gold *trading day* (rolls 17:00 New
  York) and complete days only.
* Asian range: 20:00-00:00 New York time, most recent completed window.
* Session highs/lows: London and New York sessions of the current trading day
  (up to ``as_of``).
* OTE: 61.8%-78.6% retracement of the last impulse leg (62/70.5/79 in ICT
  literature); sweet spot 70.5%.
* Power of Three (daily): Accumulation = Asian range; Manipulation = a sweep
  of the Asian high/low after the range closes; Distribution = price then
  trades beyond the opposite side of the Asian range midpoint.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from app.analysis.indicators import trading_day
from app.core.timeutils import ensure_utc
from app.market_hours import ASIAN_RANGE, SESSIONS, kill_zone


def key_levels(h1: pd.DataFrame, as_of: datetime) -> dict:
    """PDH/PDL, PWH/PWL, today's open, from closed H1 bars."""
    if h1.empty:
        return {}
    df = h1[h1.index < pd.Timestamp(ensure_utc(as_of))]
    if df.empty:
        return {}
    days = pd.Series(trading_day(df.index), index=df.index)
    grouped = df.groupby(days).agg({"high": "max", "low": "min", "open": "first", "close": "last"})
    out: dict = {}
    current_day = days.iloc[-1]
    prev = grouped[grouped.index < current_day]
    if not prev.empty:
        out["pdh"], out["pdl"] = float(prev["high"].iloc[-1]), float(prev["low"].iloc[-1])
        out["pdc"] = float(prev["close"].iloc[-1])
        out["daily_open"] = float(grouped.loc[current_day, "open"])
    weeks = pd.Series(pd.DatetimeIndex(grouped.index).to_period("W-FRI"), index=grouped.index)
    wk = grouped.groupby(weeks).agg({"high": "max", "low": "min"})
    if len(wk) >= 2:
        out["pwh"], out["pwl"] = float(wk["high"].iloc[-2]), float(wk["low"].iloc[-2])
    return out


def window_range(df: pd.DataFrame, start: datetime, end: datetime) -> tuple[float, float] | None:
    w = df[(df.index >= pd.Timestamp(start)) & (df.index < pd.Timestamp(end))]
    if w.empty:
        return None
    return float(w["high"].max()), float(w["low"].min())


def asian_range(m5: pd.DataFrame, as_of: datetime) -> dict | None:
    as_of = ensure_utc(as_of)
    s, e = ASIAN_RANGE.current_or_last(as_of)
    if e > as_of:  # still forming -> use previous completed one
        s, e = ASIAN_RANGE.current_or_last(s - pd.Timedelta(minutes=1))
    r = window_range(m5, s, e)
    if r is None:
        return None
    return {"high": r[0], "low": r[1], "start": s.isoformat(), "end": e.isoformat(), "mid": (r[0] + r[1]) / 2}


def session_ranges(m5: pd.DataFrame, as_of: datetime) -> dict:
    out = {}
    as_of = ensure_utc(as_of)
    for name in ("london", "new_york", "asian"):
        s, e = SESSIONS[name].current_or_last(as_of)
        r = window_range(m5, s, min(e, as_of))
        if r:
            out[name] = {"high": r[0], "low": r[1], "start": s.isoformat(), "end": e.isoformat(),
                         "complete": e <= as_of}
    return out


def ote_zone(leg_start: float, leg_end: float, lo: float = 0.618, hi: float = 0.786) -> tuple[float, float]:
    """OTE band for an impulse from leg_start to leg_end (direction implied)."""
    span = leg_end - leg_start
    a = leg_end - lo * span
    b = leg_end - hi * span
    return (min(a, b), max(a, b))


def fib_levels(leg_start: float, leg_end: float) -> dict:
    span = leg_end - leg_start
    rets = {f"ret_{r}": leg_end - r * span for r in (0.236, 0.382, 0.5, 0.618, 0.705, 0.786)}
    exts = {f"ext_{e}": leg_end + (e - 1) * span for e in (1.272, 1.618, 2.0)}
    return {**rets, **exts}


@dataclass
class PowerOfThree:
    phase: str  # accumulation / manipulation / distribution / none
    bias: str  # bullish / bearish / neutral
    detail: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def power_of_three(m5: pd.DataFrame, as_of: datetime) -> PowerOfThree:
    ar = asian_range(m5, as_of)
    if not ar:
        return PowerOfThree("none", "neutral", "no Asian range")
    after = m5[(m5.index >= pd.Timestamp(ar["end"])) & (m5.index < pd.Timestamp(ensure_utc(as_of)))]
    if after.empty:
        return PowerOfThree("accumulation", "neutral", "Asian range forming/just closed")
    swept_low = bool((after["low"] < ar["low"]).any())
    swept_high = bool((after["high"] > ar["high"]).any())
    last = float(after["close"].iloc[-1])
    if swept_low and not swept_high:
        t_sweep = after.index[(after["low"] < ar["low"]).argmax()]
        post = after[after.index > t_sweep]
        if not post.empty and float(post["close"].iloc[-1]) > ar["mid"]:
            return PowerOfThree("distribution", "bullish", "Asian low swept then price above range midpoint")
        return PowerOfThree("manipulation", "bullish", "Asian low swept; awaiting distribution up")
    if swept_high and not swept_low:
        t_sweep = after.index[(after["high"] > ar["high"]).argmax()]
        post = after[after.index > t_sweep]
        if not post.empty and float(post["close"].iloc[-1]) < ar["mid"]:
            return PowerOfThree("distribution", "bearish", "Asian high swept then price below range midpoint")
        return PowerOfThree("manipulation", "bearish", "Asian high swept; awaiting distribution down")
    if swept_high and swept_low:
        return PowerOfThree("manipulation", "neutral", "both sides of Asian range taken")
    return PowerOfThree("accumulation", "neutral", f"inside Asian range (last {last:.2f})")


def ict_context(m5: pd.DataFrame, h1: pd.DataFrame, as_of: datetime) -> dict:
    return {
        "kill_zone": kill_zone(as_of),
        "levels": key_levels(h1, as_of),
        "asian_range": asian_range(m5, as_of),
        "sessions": session_ranges(m5, as_of),
        "po3": power_of_three(m5, as_of).to_dict(),
    }
