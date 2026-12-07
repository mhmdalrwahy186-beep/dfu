from datetime import datetime, timedelta

import pandas as pd
import pytest

from app.analysis.mtf import build_analysis
from app.core.timeutils import UTC, iso
from app.core.trading_settings import RiskSettings, ScoringThresholds, ScoringWeights, SettingsStore, TradingSettings
from app.data.resample import resample
from app.domain import DataClass, Decision, Direction, SignalStatus
from app.market_hours import GoldMarketHours
from app.signals.engine import EngineContext, SignalEngine
from app.signals.lifecycle import advance, cancel, outcome
from app.signals.repository import SignalRepository
from app.signals.risk import build_plan, position_size
from app.signals.scoring import CrossView, NewsView, classify, rr_fraction
from app.strategies.base import Setup
from tests.conftest import synthetic_ohlc

RS = RiskSettings()


def _setup(direction=Direction.BUY, lo=2400.0, hi=2400.5, inv=2398.5, targets=()):
    return Setup("test", direction, lo, hi, inv, 0.8, 0.8, 0.8, pd.Timestamp("2026-03-03 10:00", tz=UTC),
                 targets=list(targets))


def test_weights_must_sum_to_100_and_thresholds_ordered():
    with pytest.raises(ValueError):
        ScoringWeights(market_direction=20)
    with pytest.raises(ValueError):
        ScoringThresholds(watch=90, strong=85)
    assert classify(92, ScoringThresholds()) == "very_strong"
    assert classify(86, ScoringThresholds()) == "strong"
    assert classify(75, ScoringThresholds()) == "watch"
    assert classify(50, ScoringThresholds()) == "reject"


def test_plan_buy_levels_and_net_rr():
    plan, why = build_plan(_setup(), spread=0.25, atr_m5=1.5, rs=RS)
    assert why is None
    assert plan.entry == 2400.5  # conservative edge for a BUY
    assert plan.stop_loss < 2398.5  # beyond invalidation with buffer
    assert plan.tp1 < plan.tp2 < plan.tp3
    assert plan.rr_net[1] < plan.rr[1]  # costs reduce R:R


def test_plan_rejects_instead_of_widening_stop():
    plan, why = build_plan(_setup(inv=2380.0), spread=0.25, atr_m5=1.5, rs=RS)
    assert plan is None and "not widened" in why


def test_plan_sell_stop_accounts_for_spread():
    s = _setup(Direction.SELL, lo=2400.0, hi=2400.5, inv=2402.0)
    plan, _ = build_plan(s, spread=0.3, atr_m5=1.0, rs=RS)
    assert plan.stop_loss >= 2402.0 + 0.3


def test_position_size_respects_risk():
    ps = position_size(10000, 0.5, 2400.5, 2397.5, RS, spread=0.3)
    assert ps["actual_risk"] <= 50.0 + 1e-6
    assert ps["lots"] > 0
    tiny = position_size(100, 0.5, 2400.5, 2397.5, RS)
    assert tiny["lots"] == 0 and tiny["warning"]


def _signal(direction="BUY"):
    now = datetime(2026, 3, 3, 10, 0, tzinfo=UTC)
    return {"id": "S1", "direction": direction, "entry_zone": [2400.0, 2400.5], "entry": 2400.5 if direction == "BUY" else 2400.0,
            "stop_loss": 2397.5 if direction == "BUY" else 2403.0, "tp1": 2403.5 if direction == "BUY" else 2397.0,
            "tp2": 2406.5 if direction == "BUY" else 2394.0, "tp3": 2409.5 if direction == "BUY" else 2391.0,
            "risk_points": 3.0, "status": "ready", "expires_at": iso(now + timedelta(minutes=30)),
            "max_close_at": iso(now + timedelta(hours=4)), "fill_price": None, "realized_r": 0.0,
            "remaining_weight": 1.0, "tp_hits": 0}


def test_lifecycle_full_winner():
    s = _signal()
    t = datetime(2026, 3, 3, 10, 1, tzinfo=UTC)
    assert advance(s, 2401.5, 2401.8, t, RS) == []
    u = advance(s, 2400.3, 2400.6, t, RS)
    assert u[0].event == "activated" and s["status"] == "active"
    assert s["fill_price"] == pytest.approx(2400.7)
    assert advance(s, 2403.6, 2403.9, t, RS)[0].event == "tp1"
    assert s["break_even_suggested"]
    advance(s, 2406.6, 2406.9, t, RS)
    u = advance(s, 2409.6, 2409.9, t, RS)
    assert u[-1].event == "tp3" and s["status"] == SignalStatus.TP3.value
    assert s["realized_r"] > 1.5 and outcome(s) == "win"


def test_lifecycle_tp1_then_stop_keeps_partial_profit():
    s = _signal()
    t = datetime(2026, 3, 3, 10, 1, tzinfo=UTC)
    advance(s, 2400.3, 2400.6, t, RS)
    advance(s, 2403.6, 2403.9, t, RS)
    advance(s, 2397.4, 2397.7, t, RS)
    assert s["status"] == "stop_loss_reached"
    # 0.5 * ~+0.93R  + 0.5 * ~-1.1R  => slightly negative or near zero, never the full -1R
    assert -1.0 < s["realized_r"] < 0.2
    assert s["stop_loss"] == 2397.5  # stop never moved


def test_lifecycle_sell_stop_uses_ask():
    s = _signal("SELL")
    t = datetime(2026, 3, 3, 10, 1, tzinfo=UTC)
    advance(s, 2400.1, 2400.4, t, RS)
    assert s["status"] == "active"
    advance(s, 2402.8, 2403.1, t, RS)  # ask crosses 2403 stop
    assert s["status"] == "stop_loss_reached" and s["realized_r"] < -1.0


def test_lifecycle_expiry_invalidation_and_cancel():
    s = _signal()
    advance(s, 2401.5, 2401.8, datetime(2026, 3, 3, 10, 31, tzinfo=UTC), RS)
    assert s["status"] == "expired" and outcome(s) == "not_triggered"
    s2 = _signal()
    advance(s2, 2397.0, 2397.3, datetime(2026, 3, 3, 10, 5, tzinfo=UTC), RS)
    assert s2["status"] == "invalidated"
    s3 = _signal()
    assert cancel(s3, None, datetime(2026, 3, 3, 10, 5, tzinfo=UTC), "admin", RS).status == "cancelled"


def test_rr_fraction_monotonic():
    class P:
        rr_net = (1.0, 1.5, 2.0)

    a = rr_fraction(P())
    P.rr_net = (1.0, 3.2, 4.0)
    assert rr_fraction(P()) > a


def _ctx(now, **kw):
    base = dict(now=now, bid=2400.0, ask=2400.3, data_class=DataClass.LIVE, data_ok=True, data_reasons=[],
                hours=GoldMarketHours(), news_for=lambda d: NewsView(0.6, "low", "no events"),
                cross_for=lambda d: CrossView(0.5, "n/a", False), blackout=(False, ""), calendar_ok=True)
    base.update(kw)
    return EngineContext(**base)


def _analysis(now):
    m1 = synthetic_ohlc(60 * 24 * 10, start=now - timedelta(days=10), vol=0.25)
    frames = {tf: resample(m1, tf, complete_only=True, as_of=now).tail(600)
              for tf in ("M1", "M3", "M5", "M15", "M30", "H1", "H4")}
    return build_analysis(frames, now, price=float(m1["close"].iloc[-1]))


def test_engine_refuses_stale_or_non_live_data():
    now = datetime(2026, 3, 4, 14, 0, tzinfo=UTC)
    ma = _analysis(now)
    res = SignalEngine().evaluate(ma, _ctx(now, data_ok=False, data_class=DataClass.DELAYED,
                                           data_reasons=["stale price"]), TradingSettings())
    assert res.signal is None
    assert any(g.name == "live_data" and not g.passed for g in res.gates)


def test_engine_kill_switch_and_calendar_gate():
    now = datetime(2026, 3, 4, 14, 0, tzinfo=UTC)
    ma = _analysis(now)
    ts = TradingSettings(kill_switch=True)
    res = SignalEngine().evaluate(ma, _ctx(now, calendar_ok=False), ts)
    failed = {g.name for g in res.gates if not g.passed}
    assert {"kill_switch", "calendar_available"} <= failed and res.signal is None


def test_engine_market_closed_on_weekend():
    now = datetime(2026, 3, 7, 14, 0, tzinfo=UTC)
    res = SignalEngine().evaluate(None, _ctx(now), TradingSettings())
    assert res.decision == Decision.NO_TRADE
    assert any(g.name == "market_open" and not g.passed for g in res.gates)


class AlwaysStrategy:
    """TEST DOUBLE — emits one fixed setup."""

    name = "liquidity_sweep_reversal"
    label = "test"

    def evaluate(self, ma, params):
        p = ma.price
        s = Setup(self.name, Direction.BUY, p - 0.6, p - 0.1, p - 2.2, 1.0, 1.0, 1.0, ma.get("M5").df.index[-1],
                  reasons=["r1", "r2"], invalidation_conditions=["x"], confirmed=True)
        return [s]


def test_engine_produces_signal_when_all_gates_pass_and_prevents_duplicates():
    now = datetime(2026, 3, 4, 14, 0, tzinfo=UTC)
    ma = _analysis(now)
    ma.bias = "bullish"
    ts = TradingSettings()
    ts.thresholds = ScoringThresholds(watch=40, strong=50, very_strong=90)
    eng = SignalEngine({"liquidity_sweep_reversal": AlwaysStrategy()})
    price = ma.price
    ctx = _ctx(now, bid=price, ask=price + 0.2)
    res = eng.evaluate(ma, ctx, ts)
    failed = [g.name for g in res.gates if not g.passed]
    if failed:  # synthetic volatility may trip the ATR filters; relax them for this test
        ts.risk = RiskSettings(max_atr_m5_points=100, min_atr_m5_points=0.01, max_spread_atr_fraction=2)
        res = eng.evaluate(ma, ctx, ts)
    assert res.signal is not None, res.reasons
    sig = res.signal
    for key in ("id", "entry", "entry_zone", "stop_loss", "tp1", "tp2", "tp3", "rr_net", "score", "expires_at",
                "session", "strategy", "technical_explanation", "news_explanation", "invalidation_conditions",
                "recommended_risk", "costs", "spread_at_creation", "market_direction"):
        assert key in sig
    ctx2 = _ctx(now, bid=price, ask=price + 0.2, recent_signals=[sig])
    res2 = eng.evaluate(ma, ctx2, ts)
    assert res2.signal is None
    assert any(c.rejected == "duplicate of a recent signal" for c in res2.candidates)


def test_repository_day_stats(tmp_db):
    repo = SignalRepository(tmp_db)
    now = datetime.now(UTC)
    for i, (st, r) in enumerate([("stop_loss_reached", -1.0), ("stop_loss_reached", -1.0)]):
        s = _signal()
        s.update(id=f"S{i}", status=st, realized_r=r, fill_price=2400.7, created_at=iso(now), closed_at=iso(now),
                 score=90, strategy="x", recommended_risk={"risk_per_trade_pct": 0.5})
        repo.save(s)
    st = repo.day_stats(now, 0.5)
    assert st["signals_today"] == 2 and st["consecutive_losses"] == 2 and st["risk_used_pct"] == 1.0


def test_settings_store_roundtrip(tmp_db):
    store = SettingsStore(tmp_db)
    store.patch({"risk": {"max_signals_per_day": 3}, "kill_switch": True}, actor="test")
    store._cache = None
    ts = store.get()
    assert ts.risk.max_signals_per_day == 3 and ts.kill_switch
    with pytest.raises(Exception):
        store.patch({"scoring": {"momentum": 50}}, actor="test")
