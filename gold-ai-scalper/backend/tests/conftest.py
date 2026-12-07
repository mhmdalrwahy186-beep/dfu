"""Shared pytest fixtures.

TEST FIXTURES ONLY: the synthetic OHLC series generated here are clearly
labelled development data. They are used to exercise code paths
deterministically and are never produced by the running application.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("RUN_ENGINE", "false")

from app.core.timeutils import UTC  # noqa: E402


def synthetic_ohlc(n: int = 500, start: datetime | None = None, freq_min: int = 1, seed: int = 7,
                   drift: float = 0.0, vol: float = 0.35, base: float = 2400.0) -> pd.DataFrame:
    """TEST FIXTURE — random-walk OHLC, not market data."""
    rng = np.random.default_rng(seed)
    start = start or datetime(2026, 3, 3, 8, 0, tzinfo=UTC)  # a Tuesday
    idx = pd.date_range(start, periods=n, freq=f"{freq_min}min", tz=UTC, name="time")
    rets = rng.normal(drift, vol, n)
    close = base + np.cumsum(rets)
    open_ = np.concatenate([[base], close[:-1]])
    wick = np.abs(rng.normal(0, vol * 0.6, (2, n)))
    high = np.maximum(open_, close) + wick[0]
    low = np.minimum(open_, close) - wick[1]
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                         "tick_volume": rng.integers(50, 500, n).astype(float), "real_volume": 0.0,
                         "spread": 0.2}, index=idx)


def frame_from_closes(closes: list[float], start: datetime | None = None, freq_min: int = 1,
                      wick: float = 0.1) -> pd.DataFrame:
    """TEST FIXTURE — deterministic candles from a list of closes."""
    start = start or datetime(2026, 3, 3, 8, 0, tzinfo=UTC)
    idx = pd.date_range(start, periods=len(closes), freq=f"{freq_min}min", tz=UTC, name="time")
    closes_a = np.array(closes, dtype=float)
    opens = np.concatenate([[closes_a[0]], closes_a[:-1]])
    return pd.DataFrame({"open": opens, "high": np.maximum(opens, closes_a) + wick,
                         "low": np.minimum(opens, closes_a) - wick, "close": closes_a,
                         "tick_volume": 100.0, "real_volume": 0.0, "spread": 0.2}, index=idx)


@pytest.fixture
def ohlc() -> pd.DataFrame:
    return synthetic_ohlc()


@pytest.fixture
def tmp_db(tmp_path):
    from app.core.db import Database

    return Database(tmp_path / "test.db")
