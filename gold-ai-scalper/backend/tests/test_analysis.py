from datetime import datetime

import numpy as np
import pandas as pd

from app.analysis import classical, ict, smc
from app.analysis.indicators import adx, atr, bollinger, ema, macd, rsi, stoch_rsi, volume_profile, vwap
from app.analysis.mtf import build_analysis
from app.analysis.structure import analyze_structure, find_swings, premium_discount
from app.core.timeutils import UTC
from app.data.resample import resample
from tests.conftest import frame_from_closes, synthetic_ohlc


def test_ema_matches_recursive_definition():
    s = pd.Series(np.arange(1, 31, dtype=float))
    e = ema(s, 10)
    alpha = 2 / 11
    manual = [1.0]
    for x in s.iloc[1:]:
        manual.append(alpha * x + (1 - alpha) * manual[-1])
    assert np.isclose(e.iloc[-1], manual[-1])
    assert e.iloc[:9].isna().all()  # min_periods


def test_rsi_extremes_and_range():
    up = pd.Series(np.arange(100, 140, dtype=float))
    assert rsi(up, 14).iloc[-1] == 100.0
    r = rsi(synthetic_ohlc(300)["close"], 14).dropna()
    assert r.between(0, 100).all()


def test_atr_on_constant_range_bars():
    df = frame_from_closes([2400.0] * 40, wick=0.5)
    assert np.isclose(atr(df, 14).iloc[-1], 1.0)


def test_indicator_frames_are_causal():
    df = synthetic_ohlc(300)
    full = macd(df["close"])["hist"]
    part = macd(df["close"].iloc[:200])["hist"]
    assert np.isclose(full.iloc[199], part.iloc[-1])
    a_full = adx(df)["adx"]
    a_part = adx(df.iloc[:200])["adx"]
    assert np.isclose(a_full.iloc[199], a_part.iloc[-1])


def test_bollinger_stoch_vwap_shapes():
    df = synthetic_ohlc(200)
    b = bollinger(df["close"])
    assert (b["upper"].dropna() >= b["lower"].dropna()).all()
    k = stoch_rsi(df["close"]).dropna()
    assert k["k"].between(0, 100).all()
    v, kind = vwap(df)
    assert kind == "tick" and v.notna().all()
    df2 = df.assign(tick_volume=0.0, real_volume=0.0)
    assert volume_profile(df2)["kind"] == "none"


def _zigzag():
    # up to 10, down to 5, up to 12 (breaks 10 = bullish BOS), down to 3 (breaks 5 = bearish CHoCH)
    pts = [0, 10, 5, 12, 3]
    closes = []
    for a, b in zip(pts[:-1], pts[1:]):
        closes += list(np.linspace(a, b, 8, endpoint=False))
    closes.append(pts[-1])
    return frame_from_closes([2400 + c for c in closes], wick=0.05)


def test_structure_bos_then_choch():
    df = _zigzag()
    st = analyze_structure(df, 2, 2, disp_atr=50)  # no displacement possible -> CHoCH not MSS
    kinds = [(e.kind, e.direction) for e in st.events]
    assert ("BOS", "bullish") in kinds
    assert kinds[-1] == ("CHoCH", "bearish")
    assert st.trend == "bearish"


def test_swings_are_confirmed_only_after_right_bars():
    df = _zigzag()
    sw = find_swings(df, 2, 2)
    assert all(s.confirmed_idx == s.idx + 2 for s in sw)


def test_fvg_detection_and_inverse():
    rows = [(2400, 2401, 2399, 2400.5), (2400.5, 2406, 2400.4, 2405.8), (2405.8, 2408, 2403, 2407),
            (2407, 2407.5, 2405, 2406), (2406, 2406.5, 2398, 2398.5)]
    idx = pd.date_range("2026-03-03 10:00", periods=len(rows), freq="1min", tz=UTC)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    a = pd.Series(1.0, index=idx)
    zones = smc.find_fvgs(df, a, "M1")
    # bullish FVG between high[0]=2401 and low[2]=2403, later closed through -> inverse (bearish)
    assert len(zones) == 1
    z = zones[0]
    assert z.kind == "ifvg" and z.direction == "bearish"
    assert (z.bottom, z.top) == (2401, 2403)


def test_liquidity_sweep_detection():
    rows = [(2400, 2402, 2399, 2401)] * 5 + [(2401, 2401.5, 2396.5, 2400.2)]
    idx = pd.date_range("2026-03-03 10:00", periods=len(rows), freq="5min", tz=UTC)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    sw = smc.detect_sweeps(df, [(2398.0, "sell_side", "pdl")], atr_value=1.0, within=3)
    assert len(sw) == 1 and sw[0].direction == "bullish" and sw[0].extreme == 2396.5
    # closing below the level is a breakdown, not a sweep
    df2 = df.copy()
    df2.iloc[-1, df2.columns.get_loc("close")] = 2397.0
    assert smc.detect_sweeps(df2, [(2398.0, "sell_side", "pdl")], 1.0, within=3) == []


def test_premium_discount_and_ote():
    assert premium_discount(2410, (2400, 2420))[0] == "equilibrium"
    assert premium_discount(2404, (2400, 2420))[0] == "discount"
    lo, hi = ict.ote_zone(2400, 2410)
    assert np.isclose(lo, 2402.14) and np.isclose(hi, 2403.82)


def test_pivots_and_patterns():
    p = classical.pivots(110, 90, 100)
    assert p["P"] == 100 and p["R1"] == 110 and p["S1"] == 90
    rows = [(10, 11, 9, 10.5), (10.5, 10.6, 9.6, 9.8), (9.7, 11.2, 9.6, 11.0)]
    idx = pd.date_range("2026-03-03", periods=3, freq="1min", tz=UTC)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    names = {x["name"] for x in classical.candle_patterns(df, 1.0)}
    assert "bullish_engulfing" in names


def test_key_levels_use_trading_day():
    h1 = resample(synthetic_ohlc(60 * 24 * 4, start=datetime(2026, 3, 2, 0, 0, tzinfo=UTC)), "H1")
    lv = ict.key_levels(h1, datetime(2026, 3, 5, 12, 0, tzinfo=UTC))
    assert {"pdh", "pdl", "daily_open"} <= set(lv)
    assert lv["pdh"] > lv["pdl"]


def test_full_multi_timeframe_analysis_runs():
    m1 = synthetic_ohlc(60 * 24 * 12, start=datetime(2026, 3, 2, 0, 0, tzinfo=UTC), vol=0.25)
    as_of = m1.index[-1] + pd.Timedelta(minutes=1)
    frames = {tf: resample(m1, tf, complete_only=True, as_of=as_of) for tf in ("M1", "M3", "M5", "M15", "M30", "H1", "H4")}
    frames = {k: v.tail(600) for k, v in frames.items()}
    ma = build_analysis(frames, as_of.to_pydatetime(), price=float(m1["close"].iloc[-1]))
    d = ma.to_dict()
    assert d["bias"] in ("bullish", "bearish", "neutral")
    assert set(d["timeframes"]) == {"M1", "M3", "M5", "M15", "M30", "H1", "H4"}
    f, parts = ma.momentum_score("bullish")
    assert 0 <= f <= 1 and parts
