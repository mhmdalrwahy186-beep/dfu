import pytest

from app.market.types import SymbolRules
from app.risk import PortfolioState, RiskConfig, estimate_slippage_pct, floor_step, portfolio_checks, size_position
from tests.conftest import make_book

RULES = SymbolRules("BTCUSDT", "BTC", "USDT", min_qty=0.00001, step_size=0.00001, min_notional=5, tick_size=0.01)


def test_position_risk_never_exceeds_limit_including_costs():
    cfg = RiskConfig()
    r = size_position(cfg, 1000, 1000, 100.0, 98.0, 106.0, "long", RULES, 0.05)
    assert r.ok, r.reasons
    assert r.max_risk <= 1000 * 0.005 + 1e-9
    assert r.reward_risk >= 2.0


@pytest.mark.parametrize("equity", [50, 100, 500, 1000])
def test_small_accounts(equity):
    r = size_position(RiskConfig(), equity, equity, 60000, 59000, 63000, "long", RULES, 0.02)
    if r.ok:
        assert r.max_risk <= equity * 0.005 + 1e-9
    else:
        assert any("minimum" in x for x in r.reasons)


def test_minimum_order_size_makes_risk_impossible():
    rules = SymbolRules("X", "X", "USDT", min_qty=1.0, step_size=1.0, min_notional=10, tick_size=0.01)
    r = size_position(RiskConfig(), 50, 50, 100, 90, 130, "long", rules)
    assert not r.ok and any("minimum order size" in x for x in r.reasons)


def test_minimum_notional_violation():
    r = size_position(RiskConfig(), 50, 50, 100, 50, 300, "long", RULES)
    assert not r.ok and any("minimum notional" in x for x in r.reasons)


def test_excessive_fees_kill_reward_risk():
    cfg = RiskConfig.from_dict({"taker_fee_pct": 0.8})
    r = size_position(cfg, 1000, 1000, 100, 99, 102.2, "long", RULES)
    assert not r.ok and any("reward:risk" in x for x in r.reasons)


def test_wrong_side_stops_rejected():
    assert not size_position(RiskConfig(), 1000, 1000, 100, 101, 105, "long", RULES).ok
    assert not size_position(RiskConfig(), 1000, 1000, 100, 99, 95, "long", RULES).ok


def test_safe_bounds_enforced_and_leverage_immutable():
    with pytest.raises(ValueError):
        RiskConfig.from_dict({"risk_per_trade_pct": 5})
    with pytest.raises(ValueError):
        RiskConfig.from_dict({"max_drawdown_pct": 50})
    cfg = RiskConfig.from_dict({"leverage": 10, "auto_borrow": True})
    assert cfg.leverage == 1 and cfg.auto_borrow is False


def state(**kw):
    base = dict(equity=1000, cash=1000, equity_peak=1000, day_start_equity=1000, open_positions=[])
    base.update(kw)
    return PortfolioState(**base)


def failed(checks):
    return {c.name for c in checks if not c.passed}


def test_daily_loss_limit():
    assert "daily_loss_limit" in failed(portfolio_checks(RiskConfig(), state(equity=979, day_start_equity=1000), "BTCUSDT", "long", 100, 0.01, 0.01))


def test_max_drawdown():
    assert "max_drawdown" in failed(portfolio_checks(RiskConfig(), state(equity=949, equity_peak=1000, day_start_equity=949), "X", "long", 10, 0.01, 0.01))


def test_max_positions_and_duplicates():
    pos = [{"symbol": s, "side": "long", "notional": 10, "risk": 1} for s in ("A", "B", "C")]
    f = failed(portfolio_checks(RiskConfig(), state(open_positions=pos), "A", "long", 10, 0.01, 0.01))
    assert {"max_positions", "no_duplicate_position"} <= f


def test_short_disabled_by_default():
    assert "direction_allowed" in failed(portfolio_checks(RiskConfig(), state(), "X", "short", 10, 0.01, 0.01))


def test_correlation_and_exposure():
    pf = state(open_positions=[{"symbol": "ETH", "side": "long", "notional": 550, "risk": 5}],
               correlations={"ETH": 0.9, "SOL": 0.85})
    f = failed(portfolio_checks(RiskConfig(), pf, "BTC", "long", 100, 0.01, 0.01))
    assert {"correlation_risk", "portfolio_exposure"} <= f


def test_unknown_spread_or_depth_fails_closed():
    f = failed(portfolio_checks(RiskConfig(), state(), "X", "long", 10, None, None))
    assert {"spread", "slippage"} <= f


def test_slippage_estimate_walks_book():
    b = make_book(100, depth=5, size=1)
    assert estimate_slippage_pct(b, "buy", 0.5) < estimate_slippage_pct(b, "buy", 4.5)
    assert estimate_slippage_pct(b, "buy", 100) is None


def test_floor_step():
    assert floor_step(0.123456, 0.001) == 0.123
