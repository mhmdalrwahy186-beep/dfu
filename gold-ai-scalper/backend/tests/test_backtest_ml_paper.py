"""Backtest / paper trading / ML tests. Data here are TEST FIXTURES (synthetic)."""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.backtest.engine import BacktestConfig, Backtester, simulate_bar, walk_forward
from app.backtest.metrics import compute_metrics, monte_carlo
from app.core.timeutils import UTC, iso
from app.core.trading_settings import RiskSettings, ScoringThresholds, TradingSettings
from app.domain import Direction
from app.market_hours import GoldMarketHours
from app.ml.features import FEATURES
from app.ml.registry import ModelRegistry
from app.ml.training import PromotionGates, build_dataset, purged_splits
from app.paper.engine import PaperTrader
from app.signals.engine import SignalEngine
from app.strategies.base import Setup
from tests.conftest import synthetic_ohlc

H = GoldMarketHours()
T0 = datetime(2026, 3, 3, 10, 0, tzinfo=UTC)


def _sig(direction="BUY", status="ready"):
    buy = direction == "BUY"
    return {"id": "B1", "direction": direction, "entry_zone": [2400.0, 2400.5], "stop_loss": 2397.0 if buy else 2403.5,
            "tp1": 2403.5 if buy else 2397.0, "tp2": 2406.5 if buy else 2394.0, "tp3": 2409.5 if buy else 2391.0,
            "risk_points": 3.5, "status": status, "created_at": iso(T0), "expires_at": iso(T0 + timedelta(minutes=30)),
            "max_close_at": iso(T0 + timedelta(hours=4)), "fill_price": None if status == "ready" else 2400.8,
            "realized_r": 0.0, "remaining_weight": 1.0, "tp_hits": 0}


def _bar(o, h, l, c):
    return pd.Series({"open": o, "high": h, "low": l, "close": c})


def test_same_bar_stop_and_target_is_pessimistic():
    ts = TradingSettings()
    s = _sig(status="active")
    ev = simulate_bar(s, _bar(2401, 2410, 2396, 2405), T0, 0.3, ts, True, H)
    assert ev == ["stop_loss"] and s["realized_r"] < 0


def test_activation_bar_never_takes_profit():
    ts = TradingSettings()
    s = _sig()
    ev = simulate_bar(s, _bar(2401, 2404, 2400.2, 2403.8), T0, 0.3, ts, True, H)
    assert ev == ["activated"] and s["tp_hits"] == 0
    assert s["fill_price"] == pytest.approx(2400.5 + 0.3 + 0.1)


def test_activation_bar_with_stop_touch_records_loss():
    ts = TradingSettings()
    s = _sig()
    ev = simulate_bar(s, _bar(2401, 2401.5, 2396.5, 2397.5), T0, 0.3, ts, True, H)
    assert ev == ["activated", "stop_loss"]


def test_latency_blocks_entry_and_sell_uses_ask():
    ts = TradingSettings()
    s = _sig()
    assert simulate_bar(s, _bar(2401, 2401, 2399, 2400), T0, 0.3, ts, False, H) == []
    sell = _sig("SELL", status="active")
    sell["fill_price"] = 2399.9
    # bid high 2403.3 + spread 0.3 >= stop 2403.5 -> stopped on the ask
    assert simulate_bar(sell, _bar(2400, 2403.3, 2399.5, 2401), T0, 0.3, ts, True, H) == ["stop_loss"]


def test_metrics_and_monte_carlo():
    trades = []
    for i, r in enumerate([1.2, -1.0, 2.0, -1.0, 0.8, -1.0, 1.5, 1.1, -1.0, 2.2, -0.9, 1.0]):
        t = T0 + timedelta(days=i)
        trades.append({"fill_price": 1, "realized_r": r, "activated_at": iso(t), "closed_at": iso(t + timedelta(minutes=40)),
                       "session": "london" if i % 2 else "new_york", "strategy": "x", "direction": "BUY", "cost_r": 0.15})
    m = compute_metrics(trades, 10000, 0.5)
    assert m["trades"] == 12 and m["wins"] == 7 and m["losses"] == 5
    assert m["profit_factor"] == pytest.approx(9.8 / 4.9, rel=1e-3)
    assert m["max_consecutive_losses"] == 1 and m["max_drawdown_pct"] > 0
    assert m["total_r_before_costs"] > m["total_r"]
    assert {x["session"] for x in m["by_session"]} == {"london", "new_york"}
    mc = monte_carlo([t["realized_r"] for t in trades], n_paths=200)
    assert mc["return_pct"][5] <= mc["return_pct"][95]
    assert monte_carlo([1.0] * 3)["note"]


class EveryBarSetup:
    """TEST DOUBLE strategy: a BUY limit 0.5 below price on every evaluation."""

    name = "liquidity_sweep_reversal"
    label = "test double"

    def evaluate(self, ma, params):
        p, a = ma.price, ma.get("M5").atr
        return [Setup(self.name, Direction.BUY, p - 0.8 * a, p - 0.4 * a, p - 1.6 * a, 1, 1, 1, ma.get("M5").df.index[-1],
                      reasons=["test"], confirmed=True)]


def _bt_settings():
    ts = TradingSettings()
    ts.thresholds = ScoringThresholds(watch=10, strong=20, very_strong=90)
    ts.risk = RiskSettings(max_spread_atr_fraction=2, min_atr_m5_points=0.01, max_atr_m5_points=100, min_sl_points=0.5,
                           min_rr_tp2=0.8, max_signals_per_day=20, max_daily_risk_pct=10, max_open_signals=3,
                           min_seconds_after_open=0)
    return ts


def test_backtest_runs_same_engine_and_produces_trades():
    m1 = synthetic_ohlc(60 * 24 * 12, start=datetime(2026, 3, 2, 0, 0, tzinfo=UTC), vol=0.9)
    bt = Backtester(_bt_settings(), engine=SignalEngine({"liquidity_sweep_reversal": EveryBarSetup()}))
    res = bt.run(m1, BacktestConfig(start=datetime(2026, 3, 12, 8, 0, tzinfo=UTC), end=datetime(2026, 3, 13, 8, 0, tzinfo=UTC),
                                    eval_timeframe="M15"), data_label="TEST FIXTURE")
    assert res.metrics["trades"] > 0
    assert any("pessimistic" in a for a in res.assumptions)
    assert any("NOT applied" in a for a in res.assumptions)
    for t in res.trades:
        assert t["origin"] == "backtest" and t["data_class"] == "historical"
    assert res.candidates and "features" in res.candidates[0]


def test_backtest_requires_enough_data():
    with pytest.raises(ValueError):
        Backtester(TradingSettings()).run(synthetic_ohlc(500), BacktestConfig())


# ------------------------------------------------------------------ paper
def test_paper_trader_follows_signal(tmp_db):
    rs = RiskSettings()
    pt = PaperTrader(tmp_db, 10000)
    s = _sig()
    s.update(fill_price=2400.8, strategy="x", session="london")
    t = pt.on_signal_event(s, "activated", 2400.8, rs)
    assert t["lots"] > 0
    pt.on_signal_event(s, "tp1", 2403.5, rs)
    t = pt.on_signal_event(s, "stop_loss", 2397.0, rs)
    assert t["status"] == "closed" and t["remaining_lots"] == 0
    acct = pt.account()
    assert acct["balance"] == pytest.approx(10000 + t["pnl"])
    assert pt.add_note(t["id"], "followed plan", "me")["journal"][-1]["note"] == "followed plan"
    perf = pt.performance()
    assert perf["closed_trades"] == 1 and "PAPER" in perf["label"]


# --------------------------------------------------------------------- ML
def _rows(n=700, signal=True, seed=3):
    """TEST FIXTURE: synthetic labelled candidates with a learnable pattern."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        f = {k: float(rng.normal()) for k in FEATURES}
        p_win = 1 / (1 + np.exp(-(1.6 * f["f_market_structure"]))) if signal else 0.45
        win = rng.random() < p_win
        t = T0 + timedelta(hours=3 * i)
        rows.append({"features": f, "realized_r": 1.5 if win else -1.0, "created_at": iso(t),
                     "closed_at": iso(t + timedelta(hours=1)), "fill_price": 1.0, "rule_score": 86 if i % 2 else 70})
    return rows


def test_purged_splits_have_no_overlap():
    df = build_dataset(_rows(300))
    for tr, te in purged_splits(df, 4, min_train=50):
        assert df["t_close"].iloc[tr].max() < df["t"].iloc[te[0]]


def test_registry_train_promote_rollback_drift(tmp_path):
    reg = ModelRegistry(tmp_path / "models")
    meta = reg.train(_rows(), n_splits=4, models=["logistic_regression", "lightgbm"])
    assert meta["status"] == "challenger" and meta["feature_importance"]
    assert "rule_baseline" not in meta["validation"]
    noise = reg.train(_rows(signal=False, seed=9), n_splits=4, models=["logistic_regression"],
                      gates=PromotionGates(min_expectancy_gain_r=0.2))
    assert not noise["gates_passed"]
    with pytest.raises(PermissionError):
        reg.promote(noise["version"])
    reg.promote(meta["version"], force=not meta["gates_passed"])
    assert reg.champion()["version"] == meta["version"]
    pred = reg.predictor()
    p = pred({k: 0.0 for k in FEATURES})
    assert 0 <= p <= 1
    reg.promote(noise["version"], force=True)
    back = reg.rollback()
    assert back["version"] == meta["version"]
    d = reg.drift([{k: 5.0 for k in FEATURES}] * 40)
    assert d["status"] == "drift"


def test_training_refuses_tiny_dataset(tmp_path):
    with pytest.raises(ValueError):
        ModelRegistry(tmp_path / "m").train(_rows(20))


def test_frames_index_point_in_time_has_no_lookahead():
    from app.backtest.engine import FramesIndex

    m1 = synthetic_ohlc(60 * 24 * 3, start=datetime(2026, 3, 2, 0, 0, tzinfo=UTC))
    fi = FramesIndex(m1, ["M1", "M5", "H1"])
    t = datetime(2026, 3, 3, 10, 7, 30, tzinfo=UTC)
    f = fi.at(t)
    assert f["M1"].index[-1] == pd.Timestamp("2026-03-03 10:06", tz=UTC)
    assert f["M5"].index[-1] == pd.Timestamp("2026-03-03 10:00", tz=UTC)
    assert f["H1"].index[-1] == pd.Timestamp("2026-03-03 09:00", tz=UTC)
