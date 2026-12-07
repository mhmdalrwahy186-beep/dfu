"""Historical data importers (CSV) for research and backtesting.

Supported formats (auto-detected):
* MT5 "Export bars" tab-separated: <DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD>
  — times are broker *server* time: pass ``server_utc_offset_hours``.
  — <SPREAD> is in points: pass ``point`` (0.01 for most XAUUSD symbols).
* Dukascopy CSV: "Gmt time,Open,High,Low,Close,Volume" (dd.mm.yyyy HH:MM:SS.fff, GMT)
* Generic CSV: time,open,high,low,close[,tick_volume][,spread]  (ISO timestamps, UTC)
* Tick CSV: time,bid,ask (UTC) — for tick-level backtesting.

Imported data is labelled HISTORICAL with provider ``import:<name>`` and is
never used as a live price.
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from app.data.storage import COLUMNS


def _finish(df: pd.DataFrame) -> pd.DataFrame:
    for c in COLUMNS:
        if c not in df:
            df[c] = float("nan") if c == "spread" else 0.0
    df = df[COLUMNS].astype(float)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df.index.name = "time"
    return df


def read_candles_csv(source: str | Path | io.StringIO, server_utc_offset_hours: float = 0.0,
                     point: float = 0.01) -> pd.DataFrame:
    text = Path(source).read_text(encoding="utf-8-sig") if isinstance(source, (str, Path)) else source.getvalue()
    head = text.splitlines()[0] if text else ""
    if "<DATE>" in head.upper():
        df = pd.read_csv(io.StringIO(text), sep="\t")
        df.columns = [c.strip("<>").lower() for c in df.columns]
        ts = pd.to_datetime(df["date"] + " " + df.get("time", "00:00:00"), format="%Y.%m.%d %H:%M:%S", utc=True)
        ts = ts - pd.Timedelta(hours=server_utc_offset_hours)
        out = pd.DataFrame({"open": df["open"], "high": df["high"], "low": df["low"], "close": df["close"],
                            "tick_volume": df.get("tickvol", 0), "real_volume": df.get("vol", 0),
                            "spread": df["spread"] * point if "spread" in df else float("nan")})
        out.index = pd.DatetimeIndex(ts)
        return _finish(out)
    if "gmt time" in head.lower():
        df = pd.read_csv(io.StringIO(text))
        ts = pd.to_datetime(df["Gmt time"], format="%d.%m.%Y %H:%M:%S.%f", utc=True)
        out = pd.DataFrame({"open": df["Open"], "high": df["High"], "low": df["Low"], "close": df["Close"],
                            "tick_volume": df.get("Volume", 0)})
        out.index = pd.DatetimeIndex(ts)
        out = out[out["tick_volume"] > 0] if "Volume" in df else out  # Dukascopy pads closed hours with flat 0-vol bars
        return _finish(out)
    df = pd.read_csv(io.StringIO(text))
    df.columns = [c.strip().lower() for c in df.columns]
    tcol = next((c for c in ("time", "datetime", "timestamp", "date") if c in df.columns), None)
    if tcol is None:
        raise ValueError("CSV must contain a time/datetime/timestamp column")
    ts = pd.to_datetime(df.pop(tcol), utc=True)
    if "volume" in df and "tick_volume" not in df:
        df["tick_volume"] = df.pop("volume")
    df.index = pd.DatetimeIndex(ts)
    missing = {"open", "high", "low", "close"} - set(df.columns)
    if missing:
        raise ValueError(f"CSV missing columns: {sorted(missing)}")
    return _finish(df)


def read_ticks_csv(source: str | Path) -> pd.DataFrame:
    df = pd.read_csv(source)
    df.columns = [c.strip().lower() for c in df.columns]
    tcol = next((c for c in ("time", "datetime", "timestamp") if c in df.columns), None)
    if tcol is None or not {"bid", "ask"} <= set(df.columns):
        raise ValueError("tick CSV requires time,bid,ask")
    idx = pd.DatetimeIndex(pd.to_datetime(df[tcol], utc=True), name="time")
    out = pd.DataFrame({"bid": df["bid"].astype(float).values, "ask": df["ask"].astype(float).values}, index=idx)
    return out[(out["ask"] >= out["bid"]) & (out["bid"] > 0)].sort_index()
