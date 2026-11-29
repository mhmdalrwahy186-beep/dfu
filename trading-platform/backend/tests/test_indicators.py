import numpy as np

from app import indicators as ind
from app import strategies as st
from tests.conftest import make_candles


def test_sma_ema_known_values():
    x = np.arange(1, 11, dtype=float)
    assert np.isclose(ind.sma(x, 3)[-1], 9.0)
    e = ind.ema(x, 3)
    assert np.isnan(e[1]) and np.isclose(e[2], 2.0) and np.isclose(e[3], 3.0)


def test_rsi_extremes():
    up = np.arange(1, 50, dtype=float)
    assert ind.rsi(up)[-1] == 100.0
    flat = np.full(50, 5.0)
    assert ind.rsi(flat)[-1] == 50.0
    down = up[::-1].copy()
    assert ind.rsi(down)[-1] < 1


def test_atr_constant_range():
    h, low, c = np.full(40, 11.0), np.full(40, 9.0), np.full(40, 10.0)
    assert np.isclose(ind.atr(h, low, c)[-1], 2.0)


def test_indicators_are_causal():
    """Values up to index i must not change when future bars are appended (no look-ahead)."""
    cs = make_candles(500)
    a_short, a_long = ind.arrays(cs[:400]), ind.arrays(cs)
    for fn in (lambda a: ind.ema(a["close"], 50), lambda a: ind.rsi(a["close"]), lambda a: ind.macd(a["close"])[2],
               lambda a: ind.atr(a["high"], a["low"], a["close"]), lambda a: ind.adx(a["high"], a["low"], a["close"])[0],
               lambda a: ind.bollinger(a["close"])[0]):
        s, lg = fn(a_short), fn(a_long)[:400]
        assert np.allclose(s, lg, equal_nan=True)


def test_strategy_signals_causal():
    cs = make_candles(700, seed=3)
    for key in st.SPECS:
        s1 = st.signals(key, st.precompute(cs[:600]))
        s2 = st.signals(key, st.precompute(cs))[:600]
        assert (s1 == s2).all(), key


def test_compute_full_set():
    iset = ind.compute(make_candles(300))
    assert iset is not None and 0 <= iset.rsi <= 100 and iset.atr > 0
    d = iset.as_dict()
    assert "support" in d and "ema" in d
