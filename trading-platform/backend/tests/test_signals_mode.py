"""Signals-only venue: approved trades become phone notifications; nothing is ever executed."""
from sqlalchemy import func, select

from app.db import session_scope
from app.execution.router import execution_settings, set_execution_settings
from app.models import BridgeCommand, Order, Position, ShadowTrade, TradeProposal
from app.services import shadow, state
from tests.test_api_security import client, login  # noqa: F401  (fixture re-use)
from tests.test_pipeline_proof import build, rt  # noqa: F401
from tests.test_telegram import CHAT, sent, tg  # noqa: F401


def use_signals():
    state.set_state("execution", {"venue": "signals", "mode": "manual"})


def count(model):
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(model))


async def send_signal(t):
    prop, ctx = await build(t["rt"])
    res = await t["rt"].orchestrator.evaluate(prop, ctx)
    assert res["final_decision"] == "TRADE", res
    return prop


async def test_signal_is_notified_and_nothing_is_executed(tg):  # noqa: F811
    use_signals()
    prop = await send_signal(tg)
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "signaled"
        rows = list(s.scalars(select(ShadowTrade).where(ShadowTrade.proposal_id == prop.id)))
        assert [r.kind for r in rows] == ["signal"] and rows[0].status == "open"
    assert count(Order) == 0 and count(Position) == 0 and count(BridgeCommand) == 0
    photos = sent(tg["calls"], "sendPhoto")  # chart image, then the full card as a message
    assert photos and "image/png" in photos[0]["multipart"]
    from tests.test_telegram import texts

    cards = [x for x in texts(tg["calls"]) if prop.symbol in x]
    assert len(cards) == 1 and "inline_keyboard" not in str(tg["calls"])  # no Execute button in signals-only mode
    text = cards[0]
    for part in ("منطقة الدخول", "الهدف 1", "الهدف 2", "الهدف 3", "العائد للمخاطرة", "تحقق الوكلاء", "سبب الصفقة",
                 "✅ إدارة المخاطر", "✅ تحليل الأموال الذكية"):
        assert part in text, part


async def test_no_duplicate_signal_while_one_is_open(rt):  # noqa: F811
    """An open signal counts as exposure, so the deterministic risk engine blocks a second one on the same symbol."""
    from app.risk import portfolio_checks

    use_signals()
    prop, ctx = await build(rt)
    await rt.orchestrator.evaluate(prop, ctx)
    assert prop.symbol in shadow.open_signal_symbols()
    with session_scope() as s:
        pf = rt.router.portfolio_state(s, {prop.symbol: prop.current_price})
    assert prop.symbol in pf.pending_symbols and pf.open_positions == []
    checks = {c.name: c for c in portfolio_checks(state.risk_config(), pf, prop.symbol, prop.direction, prop.notional, None, None)}
    assert not checks["no_duplicate_position"].passed


async def test_signal_outcome_notification_and_track_record(tg, monkeypatch):  # noqa: F811
    use_signals()
    prop = await send_signal(tg)
    with session_scope() as s:
        row = s.scalar(select(ShadowTrade).where(ShadowTrade.proposal_id == prop.id))
        row.status, row.exit_price = "win", row.take_profit
        resolved = [{"id": row.id, "kind": "signal", "symbol": row.symbol, "direction": row.direction, "status": "win",
                     "entry": row.entry_price, "exit": row.exit_price, "r": shadow.r_multiple(row), "pnl": 1.0}]

    async def fake_resolve(_market):
        return resolved

    monkeypatch.setattr(shadow, "resolve_open", fake_resolve)
    before = len(sent(tg["calls"], "sendMessage"))
    await tg["rt"].monitor.resolve_shadow()
    out = sent(tg["calls"], "sendMessage")[before:]
    assert out and "🎯" in out[-1]["text"] and "+3.00R" in out[-1]["text"]

    rec = shadow.track_record()
    assert rec["total"] == 1 and rec["wins"] == 1 and rec["hit_rate"] == 100.0 and rec["total_r"] == 3.0
    assert "HYPOTHETICAL" in rec["label"]
    assert not shadow.open_signal_symbols()


async def test_rejected_shadow_outcomes_send_no_signal_notification(tg, monkeypatch):  # noqa: F811
    async def fake_resolve(_market):
        return [{"id": "x", "kind": "rejected", "symbol": "BTCUSDT", "direction": "long", "status": "win",
                 "entry": 1.0, "exit": 1.1, "r": 2.0, "pnl": 1.0}]

    monkeypatch.setattr(shadow, "resolve_open", fake_resolve)
    await tg["rt"].monitor.resolve_shadow()
    assert not sent(tg["calls"], "sendMessage")


def test_signals_venue_forces_manual_mode(rt):  # noqa: F811
    assert set_execution_settings("signals", "auto", rt.settings, None) == {"venue": "signals", "mode": "manual"}
    assert execution_settings()["venue"] == "signals"


def test_api_signals_venue_and_track_record(client):  # noqa: F811
    h = login(client, "admin@x.io")
    r = client.put("/api/execution/settings", json={"venue": "signals", "mode": "auto"}, headers=h)
    assert r.status_code == 200 and r.json() == {"venue": "signals", "mode": "manual"}
    assert "signals" in client.get("/api/execution/settings").json()["venues"]
    rec = client.get("/api/signals/track-record").json()
    assert rec["total"] == 0 and rec["items"] == []
    assert client.get("/api/shadow").status_code == 200
    v = login(client, "viewer@x.io")
    assert client.put("/api/execution/settings", json={"venue": "mt5", "mode": "manual"}, headers=v).status_code == 403


async def test_signals_mode_phone_gets_trades_only(tg):  # noqa: F811
    use_signals()
    n = tg["rt"].notifier
    await n.notify("daily_summary", "Daily performance summary (paper)", "x")
    await n.notify("trade_rejected", "No trade: XAUUSD long", "x")
    assert not sent(tg["calls"], "sendMessage")  # stored in-app only
    await n.notify("api_disconnect", "Market data disconnected", "down", "warning")
    await n.notify("api_disconnect", "Market data disconnected", "down", "warning")
    assert len(sent(tg["calls"], "sendMessage")) == 1  # throttled: one alert, not one per minute
    await n.notify("take_profit", "Signal XAUUSD BUY: win", "x")
    assert len(sent(tg["calls"], "sendMessage")) == 2


async def test_why_command_explains_no_trade(tg):  # noqa: F811
    use_signals()
    rt_ = tg["rt"]
    text = rt_.telegram.why_text()
    assert "لا توجد استراتيجية مفعّلة" in text and "لم يكتمل أي فحص" in text
    rt_.orchestrator.last_scan = {"at": "2026-11-30T10:00:00+00:00", "results": {"XAUUSD": {"data_mode": "LIVE", "candidates": 0}}}
    assert "لم يحقق شروط الاستراتيجية" in rt_.telegram.why_text()
    rt_.orchestrator.last_scan = {"at": "2026-11-30T10:00:00+00:00", "skipped": "market closed"}
    assert "السوق مغلق" in rt_.telegram.why_text()
    prop, ctx = await build(rt_)
    await rt_.orchestrator.evaluate(prop, ctx)
    assert "أُرسلت" in rt_.telegram.why_text()
