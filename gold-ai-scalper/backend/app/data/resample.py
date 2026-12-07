"""Build higher timeframes from validated lower-timeframe candles.

Look-ahead protection: :func:`closed_bars` drops the bar that is still forming
at ``as_of``; :func:`resample` only emits a higher-timeframe bar when every
lower bar inside it is available (``complete_only=True``) or marks it partial.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from app.core.timeutils import ensure_utc
from app.domain import TIMEFRAMES

AGG = {"open": "first", "high": "max", "low": "min", "close": "last", "tick_volume": "sum", "real_volume": "sum",
       "spread": "mean"}


def tf_delta(tf: str) -> timedelta:
    return timedelta(minutes=TIMEFRAMES[tf])


def resample(df: pd.DataFrame, target_tf: str, source_tf: str = "M1", complete_only: bool = False,
             as_of: datetime | None = None) -> pd.DataFrame:
    """Aggregate ``df`` (bar-open indexed, UTC) into ``target_tf`` bars.

    Bars are labelled by their open time (left-closed, left-labelled), aligned
    to UTC midnight. ``complete_only`` drops the last target bar unless it is
    closed relative to ``as_of`` (defaults to the last source bar's close).
    """
    if df.empty:
        return df.copy()
    tmin, smin = TIMEFRAMES[target_tf], TIMEFRAMES[source_tf]
    if tmin % smin != 0:
        raise ValueError(f"cannot build {target_tf} from {source_tf}")
    if tmin == smin:
        out = df.copy()
    else:
        cols = {k: v for k, v in AGG.items() if k in df.columns}
        out = df.resample(f"{tmin}min", label="left", closed="left", origin="epoch").agg(cols)
        out = out.dropna(subset=["open", "high", "low", "close"])
        counts = df["close"].resample(f"{tmin}min", label="left", closed="left", origin="epoch").count()
        out["n_source"] = counts.reindex(out.index).fillna(0).astype(int)
    if complete_only:
        ref = ensure_utc(as_of) if as_of else df.index[-1] + tf_delta(source_tf)
        out = out[out.index + tf_delta(target_tf) <= ref]
    return out


def closed_bars(df: pd.DataFrame, tf: str, as_of: datetime) -> pd.DataFrame:
    """Return only bars whose close time (open + tf) is <= as_of."""
    if df.empty:
        return df
    as_of = ensure_utc(as_of)
    return df[df.index + tf_delta(tf) <= as_of]


def build_timeframes(m1: pd.DataFrame, as_of: datetime, timeframes: list[str],
                     native: dict[str, pd.DataFrame] | None = None) -> dict[str, pd.DataFrame]:
    """Produce closed-bar frames for every timeframe.

    Native provider candles are preferred when supplied (they include sessions
    the M1 history might not cover); otherwise the timeframe is constructed
    from M1. Either way, only bars closed at ``as_of`` are returned.
    """
    out: dict[str, pd.DataFrame] = {}
    m1_closed = closed_bars(m1, "M1", as_of)
    for tf in timeframes:
        if native and tf in native and not native[tf].empty:
            out[tf] = closed_bars(native[tf], tf, as_of)
        else:
            out[tf] = resample(m1_closed, tf, "M1", complete_only=True, as_of=as_of)
    return out
