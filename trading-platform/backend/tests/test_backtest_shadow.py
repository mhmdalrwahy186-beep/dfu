from dataclasses import replace
from datetime import UTC, datetime, timedelta

from app.market.types import Candle
from app.models import ShadowTrade
from app.services.backtest import BacktestConfig, full_report, monte_carlo, run_backtest
from app.services.shadow import simulate_outcome
from tests.conftest import make_candles


def test_backtest_runs_and_reports_costs():
    cs = make_candles(1500, drift=0.0006, seed=11)
    r = run_backtest(cs, BacktestConfig(strategy="trend_following", agent_filters=False))
    m = r["metrics"]
    assert m["trades"] == len(r["trades"])
    if r["trades"]:
        assert m["transaction_costs"] > 0
        assert all(t["fees"] > 0 for t in r["trades"])


def test_no_look_ahead_future_changes_do_not_alter_past_trades():
    cs = make_candles(1500, drift=0.0006, seed=11)
    cfg = BacktestConfig(strategy="trend_following", agent_filters=False)
    base = run_backtest(cs, cfg)["trades"]
    cut = 1100
    tampered = cs[:cut] + [replace(c, close=c.close * 3, high=c.high * 3) for c in cs[cut:]]
    other = run_backtest(tampered, cfg)["trades"]
    cutoff = cs[cut - 2].open_time.isoformat()
    a = [t for t in base if t["exit_time"] < cutoff]
    b = [t for t in other if t["exit_time"] < cutoff]
    assert a == b


def test_higher_costs_reduce_returns():
    cs = make_candles(1500, drift=0.0006, seed=11)
    lo = run_backtest(cs, BacktestConfig(strategy="trend_following", agent_filters=False, fee_pct=0.0, slippage_pct=0.0))
    hi = run_backtest(cs, BacktestConfig(strategy="trend_following", agent_filters=False, fee_pct=0.3, slippage_pct=0.2))
    if lo["trades"] and hi["trades"]:
        assert hi["metrics"]["final_equity"] <= lo["metrics"]["final_equity"]


def test_full_report_has_validation_and_limitations():
    cs = make_candles(1400, drift=0.0005, seed=5)
    rep = full_report(cs, BacktestConfig(strategy="trend_following"), "SIMULATED")
    assert set(rep["validation"]["checks"]) >= {"out_of_sample_profit_factor", "walk_forward_expectancy"}
    assert rep["limitations"][0].startswith("DATA IS SIMULATED")
    assert {b["name"] for b in rep["baselines"]} >= {"buy_and_hold", "ema_cross_unfiltered"}


def test_monte_carlo_bounds():
    trades = [{"r_multiple": r} for r in (2, -1, -1, 2.5, -1, 2, -1, -1, 3, -1)]
    mc = monte_carlo(trades, 0.5, runs=200)
    assert mc["return_pct_p5"] <= mc["return_pct_p50"] <= mc["return_pct_p95"]


def _shadow(decision_time):
    return ShadowTrade(proposal_id="p", symbol="BTCUSDT", direction="long", entry_price=100, stop_loss=98, take_profit=104,
                       quantity=1, decision_time=decision_time, expires_at=decision_time + timedelta(hours=72), data_mode="LIVE")


def test_shadow_ignores_candles_before_decision():
    t0 = datetime(2026, 1, 1, 12, tzinfo=UTC)
    before = Candle(t0 - timedelta(minutes=5), 100, 110, 99, 105, 1)  # would hit TP but is BEFORE decision
    after = [Candle(t0 + timedelta(minutes=5 * i), 100, 100.5, 97.5, 98, 1) for i in range(1, 3)]
    out = simulate_outcome(_shadow(t0), [before, *after], t0 + timedelta(hours=1))
    assert out["status"] == "loss"


def test_shadow_conservative_when_both_hit():
    t0 = datetime(2026, 1, 1, 12, tzinfo=UTC)
    c = [Candle(t0 + timedelta(minutes=5), 100, 105, 97, 101, 1)]
    assert simulate_outcome(_shadow(t0), c, t0 + timedelta(hours=1))["status"] == "loss"


def test_shadow_unresolved_without_future_data():
    t0 = datetime.now(UTC)
    assert simulate_outcome(_shadow(t0), [], t0 + timedelta(minutes=1)) is None


def test_metrics_are_json_safe_without_losses():
    import json

    from app.services.backtest import compute_metrics

    t = [{"pnl": 5.0, "r_multiple": 1.0, "fees": 0.1}, {"pnl": 3.0, "r_multiple": 0.6, "fees": 0.1}]
    m = compute_metrics([(None, 1000.0), (None, 1008.0)], t, 1000.0, "1h")
    assert m["profit_factor"] is None and m["profit_factor_infinite"] is True
    json.dumps(m, allow_nan=False)  # would raise on inf/nan
