from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.agents.base import compute_version_hash
from app.config import get_settings
from app.db import session_scope
from app.execution.engine import ExecutionEngine
from app.execution.paper import PaperBroker
from app.execution.portfolio import get_paper_account, reconcile
from app.market.types import SymbolRules
from app.models import Order, Position, ShadowTrade, TradeProposal
from app.services import state
from tests.conftest import make_book

RULES = SymbolRules("BTCUSDT", "BTC", "USDT", 0.00001, 0.00001, 5, 0.01)


def test_market_fill_walks_book_and_charges_fees():
    b = PaperBroker(0.1, latency_bps=0)
    r = b.market_order("buy", 15, make_book(100, size=10), RULES, 10_000)
    assert r.status == "filled" and len(r.fills) == 2
    assert r.avg_price > make_book(100).best_ask - 1e-9
    assert abs(r.fees - sum(f.quantity * f.price for f in r.fills) * 0.001) < 1e-9


def test_partial_fill_when_depth_exhausted():
    r = PaperBroker(max_slippage_pct=0.05, latency_bps=0).market_order("buy", 500, make_book(100, size=10), RULES, 1e9)
    assert r.status == "partially_filled" and 0 < r.filled_qty < 500


def test_insufficient_funds_and_minimums():
    b = PaperBroker()
    assert b.market_order("buy", 5, make_book(100), RULES, 100).status == "rejected"
    assert "minimum" in b.market_order("buy", 0.01, make_book(100), RULES, 1e6).reject_reason
    assert b.market_order("buy", 1, None, RULES, 1e6).status == "rejected"


def test_stop_gap_fills_at_worse_price():
    r = PaperBroker(latency_bps=0).stop_fill("sell", 1, stop_price=95, book=None, last=90)
    assert r.avg_price == 90


def _proposal(s, status="approved", entry=100.0, expires_in=300, pid="prop1"):
    qty = 2.0
    p = TradeProposal(id=pid, version=1, symbol="BTCUSDT", asset_class="crypto", market="stub", strategy="trend_following",
                      direction="long", current_price=entry, entry_price=entry, stop_loss=98.0, take_profit=106.0,
                      quantity=qty, notional=qty * entry, account_equity=1000, max_risk=4.5, est_fees=0.4, est_slippage=0.1,
                      reward_risk=2.3, data_mode="LIVE", snapshot_id="s", status=status,
                      version_hash=compute_version_hash("BTCUSDT", "long", entry, 98.0, 106.0, qty, "s", "trend_following"),
                      expires_at=datetime.now(UTC) + timedelta(seconds=expires_in))
    s.add(p)
    return p


@pytest.fixture
def engine():
    return ExecutionEngine(get_settings())


async def test_execute_creates_position_and_protective_orders(engine):
    with session_scope() as s:
        _proposal(s)
    res = await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0)
    assert res["executed"]
    with session_scope() as s:
        purposes = sorted(o.purpose for o in s.scalars(select(Order)))
        assert purposes == ["entry", "stop_loss", "take_profit"]
        acct = get_paper_account(s, 1000)
        assert reconcile(s, acct)["ok"]


async def test_duplicate_execution_prevented(engine):
    with session_scope() as s:
        _proposal(s)
    assert (await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0))["executed"]
    with session_scope() as s:
        s.get(TradeProposal, "prop1").status = "approved"  # simulate a replayed request
    res = await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0)
    assert not res["executed"] and "duplicate" in res["reasons"][0]
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(Position)) == 1


@pytest.mark.parametrize("setup,expect", [
    ({"status": "rejected"}, "not approved"), ({"expires_in": -5}, "expired"),
])
async def test_preflight_refusals(engine, setup, expect):
    with session_scope() as s:
        _proposal(s, **setup)
    res = await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0)
    assert not res["executed"] and any(expect in r for r in res["reasons"])


async def test_tampered_proposal_refused(engine):
    with session_scope() as s:
        _proposal(s).stop_loss = 90.0  # modified after approval
    res = await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0)
    assert not res["executed"] and any("modified" in r for r in res["reasons"])


async def test_kill_switch_blocks_execution(engine):
    state.set_state("kill_switch", {"active": True})
    with session_scope() as s:
        _proposal(s)
    assert not (await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0))["executed"]


async def test_live_mode_is_refused(engine):
    engine.settings.trading_mode = "live"
    try:
        with session_scope() as s:
            _proposal(s)
        res = await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0)
        assert not res["executed"] and any("live" in r for r in res["reasons"])
    finally:
        engine.settings.trading_mode = "paper"


async def test_stop_loss_and_take_profit_management(engine):
    with session_scope() as s:
        _proposal(s)
    await engine.execute("prop1", make_book(100), RULES, 100.0, 1.0)
    ev = await engine.manage({"BTCUSDT": {"bid": 97.0, "ask": 97.1, "last": 97.0}})
    assert ev and ev[0]["reason"] == "stop_loss" and ev[0]["pnl"] < 0
    with session_scope() as s:
        acct = get_paper_account(s, 1000)
        assert reconcile(s, acct)["ok"]
        assert s.scalar(select(func.count()).select_from(Order).where(Order.status == "cancelled")) == 1
    with session_scope() as s:
        _proposal(s, pid="prop2")
    await engine.execute("prop2", make_book(100), RULES, 100.0, 1.0)
    ev = await engine.manage({"BTCUSDT": {"bid": 107.0, "ask": 107.1, "last": 107.0}})
    assert ev[0]["reason"] == "take_profit" and ev[0]["pnl"] > 0


async def test_paper_isolation_from_shadow(engine):
    with session_scope() as s:
        acct = get_paper_account(s, 1000)
        cash0 = acct.cash_balance
        s.add(ShadowTrade(proposal_id="x", symbol="BTCUSDT", direction="long", entry_price=1, stop_loss=0.9, take_profit=1.2,
                          quantity=1, decision_time=datetime.now(UTC), expires_at=datetime.now(UTC), data_mode="LIVE",
                          hypothetical_pnl=999, status="win"))
    with session_scope() as s:
        assert get_paper_account(s, 1000).cash_balance == cash0


def test_reset_paper_account(engine):
    res = engine.reset_paper_account(50)
    with session_scope() as s:
        acct = get_paper_account(s, 1000)
        assert acct.id == res["account_id"] and acct.cash_balance == 50 and acct.mode == "paper"
