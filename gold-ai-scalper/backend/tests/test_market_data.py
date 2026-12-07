from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.core.timeutils import UTC, utcnow
from app.data.manager import DataManager
from app.data.providers.base import Capabilities, MarketDataProvider, ProviderError, RateLimiter
from app.data.resample import build_timeframes, closed_bars, resample
from app.data.storage import MarketStore
from app.data.symbols import canonical, detect_mt5_symbol
from app.data.validation import check_tick, validate_candles
from app.domain import DataClass, Tick
from app.market_hours import GoldMarketHours, kill_zone, session_label, session_windows_for_day
from tests.conftest import synthetic_ohlc

H = GoldMarketHours()


# ------------------------------------------------------------- market hours
def test_market_closed_on_saturday_and_open_midweek():
    assert not H.is_open(datetime(2026, 3, 7, 12, 0, tzinfo=UTC))  # Saturday
    assert H.is_open(datetime(2026, 3, 4, 12, 0, tzinfo=UTC))  # Wednesday


def test_daily_break_respects_new_york_dst():
    # Winter (EST, UTC-5): break 22:00-23:00 UTC
    assert not H.is_open(datetime(2026, 1, 14, 22, 30, tzinfo=UTC))
    assert H.is_open(datetime(2026, 1, 14, 21, 30, tzinfo=UTC))
    # Summer (EDT, UTC-4): break 21:00-22:00 UTC
    assert not H.is_open(datetime(2026, 7, 15, 21, 30, tzinfo=UTC))
    assert H.is_open(datetime(2026, 7, 15, 22, 30, tzinfo=UTC))


def test_sunday_open_and_friday_close():
    assert not H.is_open(datetime(2026, 1, 11, 22, 59, tzinfo=UTC))  # Sunday 17:59 NY
    assert H.is_open(datetime(2026, 1, 11, 23, 0, tzinfo=UTC))  # Sunday 18:00 NY
    assert not H.is_open(datetime(2026, 1, 16, 22, 0, tzinfo=UTC))  # Friday 17:00 NY


def test_sessions_and_overlap_shift_with_dst():
    # 13:30 UTC in January: London (8-17 GMT) and NY (13:00-22:00 UTC) overlap
    assert session_label(datetime(2026, 1, 14, 13, 30, tzinfo=UTC)) == "overlap"
    # Mid-March gap week: US on DST (NY opens 12:00 UTC), UK not yet (London 08-17 UTC)
    w = session_windows_for_day(datetime(2026, 3, 10).date())
    assert w["new_york"]["start"].startswith("2026-03-10T12:00")
    assert w["london"]["start"].startswith("2026-03-10T08:00")
    assert session_label(datetime(2026, 1, 14, 3, 0, tzinfo=UTC)) == "asian"


def test_kill_zone_new_york():
    # 08:00 NY in winter = 13:00 UTC
    assert kill_zone(datetime(2026, 1, 14, 13, 0, tzinfo=UTC)) == "new_york_kz"


def test_expected_gap_over_weekend():
    a = datetime(2026, 1, 16, 21, 58, tzinfo=UTC)
    b = datetime(2026, 1, 18, 23, 0, tzinfo=UTC)
    assert H.expected_gap(a, b)
    assert not H.expected_gap(datetime(2026, 1, 14, 10, 0, tzinfo=UTC), datetime(2026, 1, 14, 10, 5, tzinfo=UTC))


# --------------------------------------------------------------- validation
def test_validate_candles_drops_inconsistent_bars_and_reports_gaps():
    df = synthetic_ohlc(100)
    df.iloc[10, df.columns.get_loc("high")] = df.iloc[10]["low"] - 5  # high < low
    df = df.drop(df.index[50:55])  # 5 missing minutes midweek
    clean, rep = validate_candles(df, "M1", H)
    assert rep.dropped_invalid == 1
    assert len(clean) == 94
    # the dropped bar itself becomes a 1-bar gap; the removed block is a 5-bar gap
    assert [g["missing_bars"] for g in rep.gaps] == [1, 5]


def test_validate_rejects_implausible_prices():
    df = synthetic_ohlc(50)
    df.loc[df.index[5], ["open", "high", "low", "close"]] = [1.1, 1.2, 1.0, 1.1]
    clean, rep = validate_candles(df, "M1", H)
    assert len(clean) == 49


def _tick(bid, ask, age=1.0, provider="t"):
    return Tick("XAUUSD", utcnow() - timedelta(seconds=age), bid, ask, provider, DataClass.LIVE)


def test_check_tick_rules():
    now = utcnow()
    assert check_tick(_tick(2400.0, 2400.3), now, 15).ok
    assert "stale" in check_tick(_tick(2400.0, 2400.3, age=60), now, 15).reason
    assert "crossed" in check_tick(_tick(2400.5, 2400.3), now, 15).reason
    assert not check_tick(None, now, 15).ok
    assert "future" in check_tick(_tick(2400.0, 2400.3, age=-30), now, 15).reason
    last = _tick(2400.0, 2400.3, age=2)
    assert "jump" in check_tick(_tick(2450.0, 2450.3), now, 15, last_good=last).reason


# ----------------------------------------------------------------- resample
def test_resample_m5_from_m1_matches_manual_aggregation():
    m1 = synthetic_ohlc(60)
    m5 = resample(m1, "M5")
    first = m1.iloc[:5]
    assert m5.iloc[0]["open"] == first["open"].iloc[0]
    assert m5.iloc[0]["high"] == first["high"].max()
    assert m5.iloc[0]["low"] == first["low"].min()
    assert m5.iloc[0]["close"] == first["close"].iloc[-1]
    assert len(m5) == 12


def test_no_lookahead_in_closed_bars_and_build():
    m1 = synthetic_ohlc(60)  # 08:00 .. 08:59
    as_of = datetime(2026, 3, 3, 8, 32, 30, tzinfo=UTC)  # mid-bar
    closed = closed_bars(m1, "M1", as_of)
    assert closed.index[-1] == pd.Timestamp("2026-03-03 08:31", tz=UTC)
    frames = build_timeframes(m1, as_of, ["M5", "M15"])
    # M5 08:30 bar is still forming -> last closed M5 is 08:25
    assert frames["M5"].index[-1] == pd.Timestamp("2026-03-03 08:25", tz=UTC)
    assert frames["M15"].index[-1] == pd.Timestamp("2026-03-03 08:15", tz=UTC)
    # aggregated values must not include data after as_of
    assert frames["M15"].iloc[-1]["high"] == m1.loc["2026-03-03 08:15":"2026-03-03 08:29", "high"].max()


# ------------------------------------------------------------------ symbols
def test_detect_symbol_with_broker_suffixes():
    assert detect_mt5_symbol(["EURUSD", "XAUUSD.m", "XAUEUR"]) == "XAUUSD.m"
    assert detect_mt5_symbol(["XAUUSDm", "XAUUSD"]) == "XAUUSD"
    assert detect_mt5_symbol(["GOLD", "SILVER"]) == "GOLD"
    assert detect_mt5_symbol(["EURUSD"]) is None
    assert detect_mt5_symbol(["XAUUSD.pro"], override="XAUUSD.pro") == "XAUUSD.pro"
    assert canonical("XAU/USD") == "XAUUSD"


# ------------------------------------------------------------------ storage
def test_store_roundtrip_and_provider_separation(tmp_path):
    st = MarketStore(tmp_path / "m.db")
    df = synthetic_ohlc(30)
    st.upsert_candles("mt5", "XAUUSD", "M1", df)
    st.upsert_candles("oanda", "XAUUSD", "M1", df.iloc[:10] + 1)
    a = st.load_candles("mt5", "XAUUSD", "M1")
    b = st.load_candles("oanda", "XAUUSD", "M1")
    assert len(a) == 30 and len(b) == 10
    assert np.allclose(a["close"].values, df["close"].values)
    assert len(st.load_candles("mt5", "XAUUSD", "M1", limit=5)) == 5


# --------------------------------------------------------------- rate limit
def test_rate_limiter_per_day_budget():
    rl = RateLimiter(per_minute=None, per_day=2)
    rl.record(); rl.record()
    assert not rl.can_request()


# ------------------------------------------------------------- data manager
class FakeProvider(MarketDataProvider):
    """TEST DOUBLE — returns scripted ticks."""

    def __init__(self, name, live=True, fail=False):
        self.name = name
        self.capabilities = Capabilities(bid_ask=True, candles=False, ticks=False, live_capable=live)
        self.data_class = DataClass.LIVE if live else DataClass.DELAYED
        super().__init__()
        self.fail = fail
        self.price = 2400.0

    async def connect(self):
        self.health.connected = not self.fail
        return not self.fail

    async def get_tick(self):
        if self.fail:
            raise ProviderError("down")
        return Tick("XAUUSD", utcnow(), self.price, self.price + 0.3, self.name, self.data_class)

    async def get_candles(self, *a, **k):
        return pd.DataFrame()


@pytest.mark.asyncio
async def test_failover_to_next_live_provider_and_hold(tmp_path):
    a, b = FakeProvider("a"), FakeProvider("b")
    dm = DataManager([a, b], MarketStore(tmp_path / "m.db"), H, max_failures_before_failover=2)
    events = []
    dm.on_event(lambda k, m, d: events.append(k))
    await dm.start()
    assert dm.active is a
    a.fail = True
    for _ in range(3):
        await dm.poll_tick()
    assert dm.active is b
    assert "provider_failover" in events
    await dm.poll_tick()
    assert dm.quality.hold_until is not None  # signals held after a provider switch
    assert not dm.quality.live_ok


@pytest.mark.asyncio
async def test_reference_provider_never_live(tmp_path):
    ref = FakeProvider("ref", live=False)
    dm = DataManager([ref], MarketStore(tmp_path / "m.db"), H)
    await dm.start()
    await dm.poll_tick()
    assert dm.quality.data_class == DataClass.DELAYED
    assert not dm.quality.live_ok
