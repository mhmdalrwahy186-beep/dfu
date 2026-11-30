"""PROOF: a trade cannot execute when any required agent rejects, abstains, errors,
times out, or returns invalid output. Uses the real orchestrator, consensus engine,
execution engine and database."""
import asyncio

import pytest
from sqlalchemy import func, select

from app import runtime as runtime_mod
from app.agents.base import Decision, approve, reject
from app.agents.registry import AGENTS, DIRECTIONAL_RULES
from app.config import get_settings
from app.db import session_scope
from app.llm.manager import LLMManager
from app.models import AgentDecision, ConsensusResult, Order, Position, ShadowTrade, TradeProposal
from app.seed import seed
from app.services import state
from tests.stubs import StubProvider

REQUIRED_DEFAULT = ["01", "02", "06", "07", "09", "10", "11", "12", "13", "14", "15", "16", "21"]


@pytest.fixture
def rt(monkeypatch):
    s = get_settings()
    s.agent_timeout_seconds = 0.5
    seed(s)
    r = runtime_mod.Runtime(s, provider=StubProvider(), llm=LLMManager(s, providers={}))
    runtime_mod.runtime = r
    # every agent approves by default (with the proposal's direction where required)
    for aid, agent in AGENTS.items():
        async def ok(ctx, _aid=aid):
            rule = DIRECTIONAL_RULES[_aid]
            return approve(ctx.proposal.direction if rule == "required" else None, 0.7, ["stub approval"])
        monkeypatch.setattr(agent, "analyze", ok)
    return r


async def build(rt):
    ctx = await rt.market.build_context("BTCUSDT")
    ctx.snapshot_id = rt.orchestrator._store_snapshot(ctx)
    from app.services.orchestrator import Candidate

    price = ctx.order_book.best_ask
    cand = Candidate("BTCUSDT", "trend_following", "long", 80, ctx.candles["1h"][-1].open_time, price, price * 0.98,
                     price * 1.06, price * 0.005)
    prop = rt.orchestrator.build_proposal(ctx, cand)
    assert not isinstance(prop, list), prop
    return prop, ctx


def counts():
    with session_scope() as s:
        return (s.scalar(select(func.count()).select_from(Order)), s.scalar(select(func.count()).select_from(Position)))


async def test_unanimous_approval_executes_paper_trade(rt):
    prop, ctx = await build(rt)
    res = await rt.orchestrator.evaluate(prop, ctx)
    assert res["final_decision"] == "TRADE", res["report"]["consensus"]
    orders, positions = counts()
    assert positions == 1 and orders == 3  # entry + stop-loss + take-profit
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "executed"
        assert s.scalar(select(func.count()).select_from(AgentDecision)) == len(REQUIRED_DEFAULT)
        assert s.scalar(select(ConsensusResult.final_decision)) == "TRADE"


def _fail_modes():
    async def rej(ctx):
        return reject(["stub rejection"])

    async def abst(ctx):
        return {"decision": Decision.ABSTAIN, "confidence": 0.0, "rejection_reasons": ["stub abstain"]}

    async def boom(ctx):
        raise RuntimeError("agent crashed")

    async def slow(ctx):
        await asyncio.sleep(5)

    async def invalid(ctx):
        return {"decision": "MAYBE", "confidence": 3.0}

    async def wrong_dir(ctx):
        return approve("short", 0.9)

    return {"reject": rej, "abstain": abst, "error": boom, "timeout": slow, "invalid_output": invalid, "wrong_direction": wrong_dir}


@pytest.mark.parametrize("mode", list(_fail_modes()))
@pytest.mark.parametrize("agent_id", REQUIRED_DEFAULT)
async def test_any_required_agent_failure_prevents_execution(rt, monkeypatch, agent_id, mode):
    if mode == "wrong_direction" and DIRECTIONAL_RULES[agent_id] == "none":
        pytest.skip("non-directional agent")
    monkeypatch.setattr(AGENTS[agent_id], "analyze", _fail_modes()[mode])
    prop, ctx = await build(rt)
    res = await rt.orchestrator.evaluate(prop, ctx)
    assert res["final_decision"] == "NO_TRADE"
    assert counts() == (0, 0), "an order was created despite a failing required agent"
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "rejected"
        d = s.scalar(select(AgentDecision).where(AgentDecision.agent_id == agent_id))
        assert d.decision != "APPROVE" or mode == "wrong_direction"


async def test_disabled_required_agent_blocks_instead_of_being_skipped(rt):
    from app.models import AgentConfig

    with session_scope() as s:
        s.get(AgentConfig, "13").enabled = False
    prop, ctx = await build(rt)
    res = await rt.orchestrator.evaluate(prop, ctx)
    assert res["final_decision"] == "NO_TRADE" and counts() == (0, 0)


async def test_kill_switch_prevents_execution(rt):
    state.set_state("kill_switch", {"active": True, "reason": "test"})
    prop, ctx = await build(rt)
    assert (await rt.orchestrator.evaluate(prop, ctx))["final_decision"] == "NO_TRADE"
    assert counts() == (0, 0)


async def test_configured_integration_becomes_required(rt, monkeypatch):
    """If X is configured, agent 04 is required; if its feed is unhealthy it errors -> NO TRADE."""
    rt.x.token = "configured-token"
    monkeypatch.setattr(AGENTS["04"], "analyze", type(AGENTS["04"]).analyze.__get__(AGENTS["04"]))
    prop, ctx = await build(rt)
    res = await rt.orchestrator.evaluate(prop, ctx)
    assert "04" in res["report"]["agent_decisions"]
    assert res["report"]["agent_decisions"]["04"]["decision"] == "ERROR"
    assert res["final_decision"] == "NO_TRADE" and counts() == (0, 0)


async def test_rejected_trade_goes_to_shadow_ledger_only(rt, monkeypatch):
    async def rej(ctx):
        return reject(["no"])
    monkeypatch.setattr(AGENTS["02"], "analyze", rej)
    prop, ctx = await build(rt)
    await rt.orchestrator.evaluate(prop, ctx)
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(ShadowTrade)) == 1
    assert counts() == (0, 0)


async def test_market_data_failure_blocks_new_trades(rt):
    rt.market.provider.fail = True
    rt.market._cache.clear()
    ctx = await rt.market.build_context("BTCUSDT")
    ok, problems = rt.market.critical_data_ok(ctx)
    assert not ok and ctx.data_mode.value == "UNAVAILABLE"
    res = await rt.orchestrator.scan_once(["BTCUSDT"])
    assert "blocked" in res["results"]["BTCUSDT"]
    assert counts() == (0, 0)


async def test_price_moves_after_approval_invalidates(rt):
    prop, ctx = await build(rt)
    # move the market 2% before execution: approval must not be used
    rt.market.provider.ctx = __import__("tests.conftest", fromlist=["make_context"]).make_context(price=102.0)
    res = await rt.orchestrator.evaluate(prop, ctx)
    assert res["final_decision"] == "TRADE"  # consensus reached on the snapshot...
    assert res["report"]["execution"]["executed"] is False  # ...but execution re-validates and refuses
    assert counts() == (0, 0)
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "superseded"
