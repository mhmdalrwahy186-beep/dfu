"""Market data validation: candles and ticks.

A failing check never gets "repaired" with invented values. Bad bars are
dropped and reported; missing bars are reported as gaps.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.core.timeutils import ensure_utc
from app.domain import TIMEFRAMES, Tick
from app.market_hours import GoldMarketHours

# Plausibility band for XAUUSD in USD/oz. Wide on purpose; it only rejects
# garbage like zero/negative prices or wrong-instrument feeds.
MIN_PLAUSIBLE_PRICE = 300.0
MAX_PLAUSIBLE_PRICE = 20000.0


@dataclass
class CandleReport:
    ok: bool
    rows_in: int
    rows_out: int
    dropped_invalid: int = 0
    dropped_duplicates: int = 0
    spikes: list[str] = field(default_factory=list)
    gaps: list[dict] = field(default_factory=list)  # unexpected missing bars
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def validate_candles(df: pd.DataFrame, timeframe: str, hours: GoldMarketHours | None = None,
                     spike_atr_mult: float = 12.0, max_gap_report: int = 50) -> tuple[pd.DataFrame, CandleReport]:
    rows_in = len(df)
    if df.empty:
        return df, CandleReport(ok=False, rows_in=0, rows_out=0, issues=["no candles"])
    out = df.sort_index()
    dup = out.index.duplicated(keep="last")
    out = out[~dup]
    o, h, l, c = (out[k].astype(float) for k in ("open", "high", "low", "close"))
    finite = np.isfinite(o) & np.isfinite(h) & np.isfinite(l) & np.isfinite(c)
    consistent = (h >= np.maximum(o, c) - 1e-9) & (l <= np.minimum(o, c) + 1e-9) & (h >= l)
    plausible = (l > MIN_PLAUSIBLE_PRICE) & (h < MAX_PLAUSIBLE_PRICE)
    good = finite & consistent & plausible
    invalid = int((~good).sum())
    out = out[good]
    rep = CandleReport(ok=True, rows_in=rows_in, rows_out=len(out), dropped_invalid=invalid,
                       dropped_duplicates=int(dup.sum()))
    if invalid:
        rep.issues.append(f"dropped {invalid} invalid bars")

    # Spike detection: a bar range far beyond the rolling typical range is flagged
    # (not removed — real news spikes exist — but surfaced for review).
    if len(out) > 30:
        rng = (out["high"] - out["low"]).astype(float)
        typical = rng.rolling(30, min_periods=10).median().shift(1)
        spikes = out.index[(typical > 0) & (rng > spike_atr_mult * typical)]
        rep.spikes = [ts.isoformat() for ts in spikes[-20:]]

    # Gap detection, ignoring scheduled closures.
    step = timedelta(minutes=TIMEFRAMES[timeframe])
    if len(out) > 1:
        deltas = out.index.to_series().diff()
        gap_idx = deltas[deltas > step].index
        for ts in gap_idx:
            prev = out.index[out.index.get_loc(ts) - 1]
            expected_close = hours is not None and hours.expected_gap(prev + step - timedelta(minutes=1), ts)
            if not expected_close:
                missing = int((ts - prev) / step) - 1
                rep.gaps.append({"after": prev.isoformat(), "before": ts.isoformat(), "missing_bars": missing})
                if len(rep.gaps) >= max_gap_report:
                    break
    if rep.gaps:
        rep.issues.append(f"{len(rep.gaps)} unexpected gaps")
    rep.ok = rep.rows_out > 0 and invalid <= max(3, 0.01 * rows_in)
    return out, rep


def recent_gaps(df: pd.DataFrame, timeframe: str, window: int, hours: GoldMarketHours) -> int:
    """Number of unexpected missing bars within the last ``window`` bars."""
    if len(df) < 2:
        return 0
    tail = df.iloc[-window:]
    step = timedelta(minutes=TIMEFRAMES[timeframe])
    missing = 0
    idx = tail.index
    for a, b in zip(idx[:-1], idx[1:]):
        if b - a > step and not hours.expected_gap(a + step - timedelta(minutes=1), b):
            missing += int((b - a) / step) - 1
    return missing


@dataclass
class TickCheck:
    ok: bool
    reason: str | None = None
    age_seconds: float | None = None


def check_tick(tick: Tick | None, now: datetime, max_age_seconds: float, last_good: Tick | None = None,
               max_jump_points: float = 25.0) -> TickCheck:
    if tick is None:
        return TickCheck(False, "no tick")
    if not (np.isfinite(tick.bid) and np.isfinite(tick.ask)):
        return TickCheck(False, "non-finite price")
    if tick.bid <= 0 or tick.ask <= 0:
        return TickCheck(False, "non-positive price")
    if tick.ask < tick.bid:
        return TickCheck(False, "crossed quote (ask < bid)")
    if not (MIN_PLAUSIBLE_PRICE < tick.bid < MAX_PLAUSIBLE_PRICE):
        return TickCheck(False, "implausible price for XAUUSD")
    age = (ensure_utc(now) - ensure_utc(tick.time)).total_seconds()
    if age > max_age_seconds:
        return TickCheck(False, f"stale price ({age:.0f}s old)", age)
    if age < -5:
        # provider clock ahead of ours by more than 5s: clock skew, don't trust
        return TickCheck(False, f"timestamp in the future ({-age:.0f}s) — clock skew", age)
    if last_good is not None and abs(tick.mid - last_good.mid) > max_jump_points:
        dt = abs((ensure_utc(tick.time) - ensure_utc(last_good.time)).total_seconds())
        if dt < 60:
            return TickCheck(False, f"price jump {tick.mid - last_good.mid:+.2f} in {dt:.0f}s", age)
    return TickCheck(True, None, age)
