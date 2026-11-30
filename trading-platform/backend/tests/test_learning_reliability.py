import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import LearningRecommendation, Strategy
from app.seed import seed
from app.services import learning, state


def test_recommendation_requires_all_gates_and_human():
    with session_scope() as s:
        r = LearningRecommendation(title="t", description="d", target="agent:02", validation={g: "pending" for g in learning.GATES})
        s.add(r)
        s.flush()
        rid = r.id
    with pytest.raises(PermissionError):
        learning.approve(rid, "admin")
    for g in ("backtest", "out_of_sample", "walk_forward"):
        learning.set_gate(rid, g, "passed")
    with pytest.raises(PermissionError):
        learning.approve(rid, "admin")  # paper trading gate still pending
    assert learning.set_gate(rid, "paper_trading", "passed").status == "awaiting_approval"
    with pytest.raises(ValueError):
        learning.set_gate(rid, "human_approval", "passed")  # cannot self-approve via gates
    assert learning.approve(rid, "admin").status == "approved"


def test_strategy_activation_requires_passed_validation():
    seed(get_settings())
    failing = {"validation": {"passed": False, "checks": {}, "data_source": "HISTORICAL"}, "metrics": {}, "out_of_sample": {},
               "walk_forward": {}}
    res = learning.record_validation("breakout", {}, failing, "u")
    assert res["status"] == "failed"
    with pytest.raises(PermissionError):
        learning.activate_version("breakout", res["version"], "admin")
    assert learning.strategy_status()["breakout"]["status"] != "validated"
    passing = {**failing, "validation": {**failing["validation"], "passed": True}}
    v = learning.record_validation("breakout", {"lookback": 20}, passing, "u")["version"]
    assert learning.strategy_status()["breakout"]["status"] != "validated"  # not active until a human approves
    learning.activate_version("breakout", v, "admin")
    assert learning.strategy_status()["breakout"]["status"] == "validated"


def test_generate_recommendations_never_changes_production():
    seed(get_settings())
    before_cfg = state.risk_config().as_dict()
    with session_scope() as s:
        before = {x.key: x.status for x in s.scalars(select(Strategy))}
    learning.generate_recommendations(min_samples=0)
    with session_scope() as s:
        after = {x.key: x.status for x in s.scalars(select(Strategy))}
    assert before == after and state.risk_config().as_dict() == before_cfg


def test_state_survives_service_restart():
    state.set_state("kill_switch", {"active": True, "reason": "persist"})
    from app.db import init_engine
    import os

    init_engine(os.environ["DATABASE_URL"])  # new engine == process restart
    assert state.kill_switch_active() and state.kill_switch()["reason"] == "persist"


async def test_database_failure_during_execution_creates_nothing(monkeypatch):
    from app.execution.engine import ExecutionEngine
    from app import db as dbmod

    eng = ExecutionEngine(get_settings())

    def broken():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr("app.execution.engine.session_scope", lambda: (_ for _ in ()).throw(RuntimeError("database unavailable")))
    with pytest.raises(RuntimeError):
        await eng.execute("nope", None, None, 100.0, 1.0)
    monkeypatch.undo()
    from app.models import Order

    with dbmod.session_scope() as s:
        assert s.scalar(select(Order)) is None


async def test_llm_failure_fails_closed(monkeypatch):
    """An agent configured to use an LLM that fails returns ERROR (never approve)."""
    from app.agents.guard_agents import CriticalReviewAgent
    from app.llm.manager import LLMManager
    from app.llm.providers import LLMError, LLMProvider
    from tests.conftest import make_context, make_proposal
    from app.agents.base import AnalysisContext, IntelSnapshot, Decision
    from app.risk import PortfolioState, RiskConfig
    from datetime import UTC, datetime

    class Broken(LLMProvider):
        name, model = "anthropic", "claude-opus-5-5"

        async def complete_json(self, *a, **k):
            raise LLMError("schema validation failed")

    mgr = LLMManager(get_settings(), providers={"anthropic": Broken()})
    prop = make_proposal(entry=100, stop=98, tp=105)
    ctx = AnalysisContext(proposal=prop, market=make_context(), intel=IntelSnapshot(),
                          portfolio=PortfolioState(1000, 1000, 1000, 1000, []), risk_config=RiskConfig(), strategy_status={},
                          settings=get_settings(), now=datetime.now(UTC), llm=mgr, agent_params={"16": {"llm_provider": "anthropic"}})
    r = await CriticalReviewAgent().run(ctx, 5)
    assert r.decision == Decision.ERROR


def test_old_local_database_gets_new_columns_on_startup(tmp_path):
    """A database created by an earlier version (missing shadow_trades.kind) is upgraded additively."""
    from sqlalchemy import create_engine, inspect, text

    from app.db import Base, add_missing_columns

    eng = create_engine(f"sqlite:///{tmp_path}/old.db")
    Base.metadata.create_all(eng)
    with eng.begin() as c:  # simulate the previous schema: drop the column added in this version
        c.execute(text("DROP INDEX IF EXISTS ix_shadow_trades_kind"))
        c.execute(text("ALTER TABLE shadow_trades DROP COLUMN kind"))
        c.execute(text("INSERT INTO shadow_trades (id, proposal_id, symbol, direction, strategy, entry_price, stop_loss, take_profit, "
                       "quantity, decision_time, expires_at, status, hypothetical_fees, rejection_reasons, rejecting_agents, data_mode, created_at) "
                       "VALUES ('a','p','XAUUSD','long','s',1,0.9,1.2,1,'2026-01-01','2026-01-02','open',0,'[]','[]','LIVE','2026-01-01')"))
    assert "shadow_trades.kind" in add_missing_columns(eng)
    assert "kind" in {c["name"] for c in inspect(eng).get_columns("shadow_trades")}
    with eng.begin() as c:
        assert c.execute(text("SELECT kind FROM shadow_trades WHERE id='a'")).scalar() == "rejected"  # existing rows kept
    assert add_missing_columns(eng) == []  # idempotent
