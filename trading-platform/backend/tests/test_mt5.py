"""MT5 integration: the real bridge script + fake MetaTrader5 module + real backend, end to end."""
import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.agents.base import approve
from app.agents.registry import AGENTS, DIRECTIONAL_RULES
from app.config import get_settings
from app.db import session_scope
from app.llm.manager import LLMManager
from app.models import BridgeCommand, Position, TradeProposal, User, UserSettings
from app.mt5.provider import MT5BridgeProvider
from app.mt5.store import BridgeStore
from app.security.auth import hash_password
from app.services import state
from tests.fake_mt5 import FakeMT5

BRIDGE_PATH = Path(__file__).resolve().parents[2] / "mt5-bridge" / "aegis_mt5_bridge.py"
spec = importlib.util.spec_from_file_location("aegis_mt5_bridge", BRIDGE_PATH)
bridge_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge_mod)


class ClientApi:
    def __init__(self, client, token):
        self.c, self.h = client, {"x-bridge-token": token}

    def post(self, path, body):
        r = self.c.post("/api" + path, json=body, headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    def get(self, path):
        r = self.c.get("/api" + path, headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def env(monkeypatch):
    from app.main import create_app

    s = get_settings()
    monkeypatch.setattr(s, "market_data_provider", "mt5")
    monkeypatch.setattr(s, "watchlist", ["XAUUSD"])
    store = BridgeStore(60)
    app = create_app(provider=MT5BridgeProvider(store), llm=LLMManager(s, providers={}), start_runtime=False)
    with TestClient(app) as client:
        with session_scope() as db:
            u = User(email="admin@x.io", role="admin", password_hash=hash_password("Password-12345"))
            u.settings = UserSettings()
            db.add(u)
        r = client.post("/api/auth/login", json={"email": "admin@x.io", "password": "Password-12345"})
        csrf = {"x-csrf-token": r.json()["csrf_token"]}
        token = client.post("/api/mt5/token", headers=csrf).json()["token"]
        fake = FakeMT5()
        cfg = bridge_mod.Config({"AEGIS_URL": "http://localhost:8000", "AEGIS_BRIDGE_TOKEN": token, "SYMBOLS": "XAUUSD"})
        bridge = bridge_mod.Bridge(cfg, fake, api=ClientApi(client, token))
        bridge.connect()
        bridge.api.post("/mt5/bridge/snapshot", bridge.snapshot(include_candles=True))
        from app.runtime import get_runtime

        yield {"client": client, "csrf": csrf, "fake": fake, "bridge": bridge, "rt": get_runtime(), "store": store, "token": token}


def stub_all_approve(monkeypatch):
    for aid, agent in AGENTS.items():
        async def ok(ctx, _aid=aid):
            return approve(ctx.proposal.direction if DIRECTIONAL_RULES[_aid] == "required" else None, 0.7, ["stub"])
        monkeypatch.setattr(agent, "analyze", ok)


async def evaluate_gold(rt):
    from app.services.orchestrator import Candidate

    ctx = await rt.market.build_context("XAUUSD")
    ctx.snapshot_id = rt.orchestrator._store_snapshot(ctx)
    price = ctx.order_book.best_ask
    cand = Candidate("XAUUSD", "trend_following", "long", 80, ctx.candles["1h"][-1].open_time, price, price - 25, price + 70, 10)
    prop = rt.orchestrator.build_proposal(ctx, cand)
    assert not isinstance(prop, list), prop
    return prop, await rt.orchestrator.evaluate(prop, ctx)


def set_mode(env, venue, mode):
    r = env["client"].put("/api/execution/settings", json={"venue": venue, "mode": mode, "confirm": True}, headers=env["csrf"])
    assert r.status_code == 200, r.text


# ----------------------------------------------------------------------------- data path
async def test_bridge_data_feeds_platform_as_live_utc(env):
    ctx = await env["rt"].market.build_context("XAUUSD")
    assert ctx.data_mode.value == "LIVE" and ctx.asset_class == "metals"
    assert ctx.order_book.depth_available is False and ctx.ticker.quote_volume_24h is None
    ok, problems = env["rt"].market.critical_data_ok(ctx)
    assert ok, problems  # broker server time was converted to UTC (otherwise candles look 2h in the future/stale)
    rules = ctx.rules
    assert rules.contract_size == 100 and rules.min_qty == 1.0


def test_bad_bridge_token_rejected(env):
    r = env["client"].post("/api/mt5/bridge/snapshot", json={"bridge_version": "x"}, headers={"x-bridge-token": "wrong"})
    assert r.status_code == 401
    assert env["client"].get("/api/mt5/bridge/commands").status_code == 401


async def test_bridge_offline_makes_data_unavailable(env):
    from datetime import timedelta

    env["store"].last_seen -= timedelta(minutes=5)
    env["rt"].market._cache.clear()
    ctx = await env["rt"].market.build_context("XAUUSD")
    assert ctx.data_mode.value == "UNAVAILABLE"


def test_history_upload_enables_backtests(env):
    env["bridge"].cfg.history_bars = 600
    env["bridge"].upload_history()
    r = env["client"].post("/api/backtests", headers=env["csrf"], json={"strategy": "trend_following", "symbol": "XAUUSD", "days": 30})
    assert r.status_code == 200, r.text
    assert r.json()["data_source"] == "HISTORICAL"


# ----------------------------------------------------------------------------- manual mode
async def test_manual_mode_waits_then_executes_on_mt5_demo(env, monkeypatch):
    stub_all_approve(monkeypatch)
    set_mode(env, "mt5", "manual")
    prop, res = await evaluate_gold(env["rt"])
    assert res["final_decision"] == "TRADE"
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "awaiting_manual"
        assert s.scalar(select(func.count()).select_from(BridgeCommand)) == 0  # nothing sent without the user
    pend = env["client"].get("/api/signals/pending").json()
    assert pend["mode"] == "manual" and pend["signals"][0]["lots"] > 0
    r = env["client"].post(f"/api/signals/{prop.id}/execute", headers=env["csrf"])
    assert r.status_code == 200 and r.json()["queued"], r.text
    assert env["bridge"].process_commands() == 1
    sent = env["fake"].sent[0]
    assert sent["sl"] < sent["price"] < sent["tp"] and sent["magic"] == get_settings().mt5_magic
    with session_scope() as s:
        pos = s.scalar(select(Position).where(Position.mode == "mt5_demo"))
        assert pos.status == "open" and pos.broker_ref and s.get(TradeProposal, prop.id).status == "executed"
        ticket = int(pos.broker_ref)
    # broker hits the stop-loss; the next snapshot reconciles the position with real deal data
    env["fake"].hit_stop(ticket)
    env["bridge"].api.post("/mt5/bridge/snapshot", env["bridge"].snapshot(False))
    closed, unexpected = env["rt"].mt5.reconcile()
    assert closed and closed[0]["reason"] == "stop_loss" and closed[0]["pnl"] < 0 and not unexpected


async def test_manual_dismiss_sends_nothing(env, monkeypatch):
    stub_all_approve(monkeypatch)
    set_mode(env, "mt5", "manual")
    prop, _ = await evaluate_gold(env["rt"])
    assert env["client"].post(f"/api/signals/{prop.id}/dismiss", headers=env["csrf"]).status_code == 200
    assert env["client"].post(f"/api/signals/{prop.id}/execute", headers=env["csrf"]).status_code == 409
    assert env["bridge"].process_commands() == 0 and not env["fake"].sent


# ----------------------------------------------------------------------------- auto mode
async def test_auto_mode_queues_immediately(env, monkeypatch):
    stub_all_approve(monkeypatch)
    set_mode(env, "mt5", "auto")
    prop, res = await evaluate_gold(env["rt"])
    assert res["report"]["execution"]["queued"]
    env["bridge"].process_commands()
    assert len(env["fake"].positions) == 1
    # replaying the same command is idempotent (comment check in the bridge)
    out = env["bridge"].execute({"kind": "open", "payload": {**env["fake"].sent[0], "broker_symbol": "XAUUSD", "side": "buy",
                                                              "reference_price": env["fake"].price, "comment": env["fake"].sent[0]["comment"]}})
    assert out["ok"] and "idempotent" in out["message"] and len(env["fake"].positions) == 1


async def test_auto_mode_requires_explicit_confirmation(env):
    r = env["client"].put("/api/execution/settings", json={"venue": "mt5", "mode": "auto"}, headers=env["csrf"])
    assert r.status_code == 400


async def test_failing_agent_sends_nothing_to_mt5(env, monkeypatch):
    from app.agents.base import reject

    stub_all_approve(monkeypatch)

    async def no(ctx):
        return reject(["stub"])
    monkeypatch.setattr(AGENTS["15"], "analyze", no)
    set_mode(env, "mt5", "auto")
    _, res = await evaluate_gold(env["rt"])
    assert res["final_decision"] == "NO_TRADE"
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(BridgeCommand)) == 0


# ----------------------------------------------------------------------------- safety
async def test_real_account_refused_by_server_and_bridge(env, monkeypatch):
    stub_all_approve(monkeypatch)
    set_mode(env, "mt5", "auto")
    env["fake"].trade_mode = 2  # REAL
    env["bridge"].api.post("/mt5/bridge/snapshot", env["bridge"].snapshot(False))
    _, res = await evaluate_gold(env["rt"])
    ex = res["report"]["execution"]
    assert ex["executed"] is False and any("only DEMO" in r for r in ex["reasons"])
    out = env["bridge"].execute({"kind": "open", "payload": {"broker_symbol": "XAUUSD", "side": "buy", "volume": 0.01, "sl": 1,
                                                              "tp": 3000, "reference_price": 2600, "magic": 1, "comment": "x"}})
    assert out["ok"] is False and "DEMO" in out["message"] and not env["fake"].sent


async def test_autotrading_disabled_and_currency_mismatch_refused(env, monkeypatch):
    stub_all_approve(monkeypatch)
    set_mode(env, "mt5", "auto")
    env["fake"].trade_allowed = False
    env["fake"].currency = "EUR"
    env["bridge"].api.post("/mt5/bridge/snapshot", env["bridge"].snapshot(False))
    _, res = await evaluate_gold(env["rt"])
    reasons = " ".join(res["report"]["execution"]["reasons"])
    assert "AutoTrading" in reasons and "currency" in reasons


async def test_price_drift_refused_by_bridge(env):
    out = env["bridge"].execute({"kind": "open", "payload": {"broker_symbol": "XAUUSD", "side": "buy", "volume": 0.01, "sl": 2500,
                                                              "tp": 2700, "reference_price": 2500.0, "max_price_drift_pct": 0.4,
                                                              "magic": 1, "comment": "aegis:x"}})
    assert out["ok"] is False and "moved" in out["message"] and not env["fake"].sent


async def test_small_account_below_min_lot_refused(env, monkeypatch):
    stub_all_approve(monkeypatch)
    env["fake"].balance = 500.0  # 0.5% of $500 cannot fund even 0.01 lot of gold
    env["bridge"].api.post("/mt5/bridge/snapshot", env["bridge"].snapshot(False))
    ctx = await env["rt"].market.build_context("XAUUSD")
    from app.services.orchestrator import Candidate

    price = ctx.order_book.best_ask
    res = env["rt"].orchestrator.build_proposal(ctx, Candidate("XAUUSD", "trend_following", "long", 80, ctx.captured_at, price,
                                                               price - 25, price + 70, 10))
    assert isinstance(res, list) and any("minimum" in r for r in res)


async def test_kill_switch_cancels_pending_mt5_orders(env, monkeypatch):
    stub_all_approve(monkeypatch)
    set_mode(env, "mt5", "auto")
    await evaluate_gold(env["rt"])
    r = env["client"].post("/api/killswitch/activate", json={"reason": "test"}, headers=env["csrf"])
    assert r.json()["cancelled_entry_orders"] == 1
    assert env["bridge"].process_commands() == 0 and not env["fake"].sent


async def test_unreported_order_is_adopted_not_duplicated(env, monkeypatch):
    stub_all_approve(monkeypatch)
    set_mode(env, "mt5", "auto")
    prop, _ = await evaluate_gold(env["rt"])
    cmds = env["bridge"].api.get("/mt5/bridge/commands")["commands"]
    env["bridge"].execute(cmds[0])  # executed in MT5, but the result never reaches the server
    env["bridge"].api.post("/mt5/bridge/snapshot", env["bridge"].snapshot(False))
    closed, unexpected = env["rt"].mt5.reconcile()
    assert not unexpected
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(Position).where(Position.mode == "mt5_demo")) == 1
        assert s.get(TradeProposal, prop.id).status == "executed"


async def test_foreign_position_with_aegis_magic_is_unexpected(env):
    import time as _t
    from types import SimpleNamespace as NS

    env["fake"].positions.append(NS(ticket=99, symbol="XAUUSD", type=0, volume=1.0, price_open=2600, price_current=2600, sl=0,
                                    tp=0, profit=0.0, magic=get_settings().mt5_magic, comment="manual", time=int(_t.time())))
    env["bridge"].api.post("/mt5/bridge/snapshot", env["bridge"].snapshot(False))
    _, unexpected = env["rt"].mt5.reconcile()
    assert unexpected and unexpected[0]["ticket"] == "99"


def test_mt5_venue_requires_mt5_provider(env, monkeypatch):
    monkeypatch.setattr(get_settings(), "market_data_provider", "binance")
    r = env["client"].put("/api/execution/settings", json={"venue": "mt5", "mode": "manual"}, headers=env["csrf"])
    assert r.status_code == 422


def test_bridge_config_requires_https_for_remote():
    c = bridge_mod.Config({"AEGIS_URL": "http://example.com", "AEGIS_BRIDGE_TOKEN": "t"})
    assert any("https" in p for p in c.validate())
    c2 = bridge_mod.Config({"AEGIS_URL": "https://example.com", "AEGIS_BRIDGE_TOKEN": "t", "SYMBOLS": "XAUUSD=GOLD"})
    assert not c2.validate() and c2.symbols == {"XAUUSD": "GOLD"}


def test_mt5_status_masks_login(env):
    st = env["client"].get("/api/mt5/status").json()
    assert st["online"] and st["account"]["mode"] == "DEMO" and st["account"]["login"].startswith("••••")
    assert "12345678" not in str(st)
    assert state.get_state("mt5_bridge_token")["hash"] != env["token"]
