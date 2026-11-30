"""Signals-only assistant: chart, sizing balance, broker symbol, management alerts, /sell, /open, /report."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import session_scope
from app.market.types import Candle, Ticker
from app.models import EconomicEvent, ShadowTrade
from app.services import signal_assist, state
from tests.test_pipeline_proof import build, rt  # noqa: F401
from tests.test_signals_mode import send_signal, use_signals
from tests.test_telegram import sent, tg  # noqa: F401


def candles(n=100, p=2700.0):
    t0 = datetime(2026, 11, 1, tzinfo=UTC)
    return [Candle(t0 + timedelta(hours=i), p + i, p + i + 3, p + i - 3, p + i + 1, 1) for i in range(n)]


def test_chart_is_a_png():
    png = signal_assist.render_chart(candles(), {"entry": 2800, "stop_loss": 2790, "take_profit": 2820}, "XAUUSDm BUY")
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5000
    assert signal_assist.render_chart(candles(5), {"entry": 1, "stop_loss": 0.9, "take_profit": 1.2}, "x") is None


async def test_balance_and_broker_symbol_shape_the_signal(tg):  # noqa: F811
    use_signals()
    signal_assist.set_balance(20000, "t")
    signal_assist.set_broker_symbol("BTCUSDT", "BTCUSDm", "t")
    with session_scope() as s:
        pf = tg["rt"].router.portfolio_state(s, {"BTCUSDT": 100.0})
    assert pf.equity == 20000 and pf.cash == 20000
    prop = await send_signal(tg)
    assert prop.account_equity == 20000
    from tests.test_telegram import texts

    card = [x for x in texts(tg["calls"]) if "BTCUSDm" in x]
    assert card and "منطقة الدخول" in card[0]


async def test_break_even_and_news_alerts_sent_once(tg, monkeypatch):  # noqa: F811
    use_signals()
    prop = await send_signal(tg)
    with session_scope() as s:
        t = s.scalar(select(ShadowTrade).where(ShadowTrade.proposal_id == prop.id))
        entry, sl = t.entry_price, t.stop_loss
        s.add(EconomicEvent(title="CPI m/m", country="USD", impact="high", source="test",
                            scheduled_at=datetime.now(UTC) + timedelta(minutes=20)))
    price = entry + 1.2 * (entry - sl)

    async def ticker(symbol):
        return Ticker(symbol, price, price, price, 0, None, 0, datetime.now(UTC))

    monkeypatch.setattr(tg["rt"].market.provider, "get_ticker", ticker)
    before = len(sent(tg["calls"], "sendMessage"))
    keys = await signal_assist.management_alerts(tg["rt"])
    assert any(k.startswith("be:") for k in keys)
    msgs = [m["text"] for m in sent(tg["calls"], "sendMessage")[before:]]
    assert any("+1.2R" in m and "تعادل" in m for m in msgs)
    assert await signal_assist.management_alerts(tg["rt"]) == []  # never repeated
    assert "+1.20R" in await signal_assist.open_text(tg["rt"])


async def test_news_alert_for_open_signal(tg, monkeypatch):  # noqa: F811
    use_signals()
    await send_signal(tg)
    with session_scope() as s:
        s.add(EconomicEvent(title="Non-Farm Payrolls", country="USD", impact="high", source="test",
                            scheduled_at=datetime.now(UTC) + timedelta(minutes=15)))
        s.add(EconomicEvent(title="Minor data", country="USD", impact="low", source="test",
                            scheduled_at=datetime.now(UTC) + timedelta(minutes=10)))

    async def ticker(symbol):
        raise RuntimeError("no price")  # news alerts do not need a price

    monkeypatch.setattr(tg["rt"].market.provider, "get_ticker", ticker)
    keys = await signal_assist.management_alerts(tg["rt"])
    assert len([k for k in keys if k.startswith("news:")]) == 1  # high impact only
    assert "Non-Farm Payrolls" in sent(tg["calls"], "sendMessage")[-1]["text"]
    assert signal_assist._currencies("XAUUSD") == {"USD"} and signal_assist._currencies("EURJPY") == {"EUR", "JPY"}


async def test_sell_needs_confirmation_and_validation_first(tg, monkeypatch):  # noqa: F811
    from tests.test_fxdata import press, say

    use_signals()
    started = []

    async def fake_validate(chat_id, args):
        started.append(chat_id)

    monkeypatch.setattr(tg["rt"].telegram, "_validate", fake_validate)
    await say(tg, "/sell")
    assert sent(tg["calls"], "sendMessage")[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "s:on"
    assert not state.risk_config().allow_short  # nothing changes before the button
    await press(tg, "s:on")
    assert state.risk_config().allow_short and state.get_state("shorts_validation", {}).get("pending") is True
    assert started  # re-validation started

    # while pending, the scanner does not look for sell setups
    seen = {}

    async def fake_scan(sym, strat_status, allow_short):
        seen["allow_short"] = allow_short
        return {"candidates": 0}

    monkeypatch.setattr(tg["rt"].orchestrator, "_scan_symbol", fake_scan)
    monkeypatch.setattr(tg["rt"].market.provider, "is_market_open", lambda: True)
    await tg["rt"].orchestrator.scan_once(["BTCUSDT"])
    assert seen["allow_short"] is False
    # a completed validation run clears the flag
    await tg["rt"].telegram._send_validation(int(tg["rt"].settings.telegram_chat_id), {"status": "done", "results": []})
    await tg["rt"].orchestrator.scan_once(["BTCUSDT"])
    assert seen["allow_short"] is True
    await say(tg, "/sell off", 7)
    assert not state.risk_config().allow_short


async def test_report_and_commands(tg):  # noqa: F811
    from tests.test_fxdata import say

    use_signals()
    assert "تقرير الإشارات" in signal_assist.report_text()
    await say(tg, "/balance 12500")
    assert signal_assist.prefs()["balance"] == 12500
    await say(tg, "/balance abc", 2)
    assert "⛔" in sent(tg["calls"], "sendMessage")[-1]["text"]
    await say(tg, "/broker XAUUSDm", 3)
    assert signal_assist.broker_symbol("BTCUSDT") == "XAUUSDm"  # first watchlist symbol in tests is BTCUSDT
    await say(tg, "/open", 4)
    assert "لا توجد إشارات مفتوحة" in sent(tg["calls"], "sendMessage")[-1]["text"]
    await say(tg, "/report 7", 5)
    assert "آخر 7 يوم" in sent(tg["calls"], "sendMessage")[-1]["text"]


def test_volume_filter_neutral_when_data_has_no_volume():
    import numpy as np

    from app import strategies as st

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    cs = [Candle(t0 + timedelta(hours=i), 100 + i * 0.1, 100.5 + i * 0.1, 99.5 + i * 0.1, 100.2 + i * 0.1, 0) for i in range(300)]
    pre = st.precompute(cs)
    assert np.isinf(pre.vol_ratio).all()
    with_vol = st.precompute([Candle(c.open_time, c.open, c.high, c.low, c.close, 10) for c in cs])
    assert not np.isinf(with_vol.vol_ratio[25:]).any()  # real volume data keeps the real filter


async def test_command_menu_registered(tg):  # noqa: F811
    await tg["rt"].telegram.poll_once()
    menu = sent(tg["calls"], "setMyCommands")
    assert menu and any(c["command"] == "why" for c in menu[0]["commands"])


async def test_server_defaults_applied_once_without_commands(rt, monkeypatch):  # noqa: F811
    from app.services import auto_validation

    monkeypatch.setattr(rt.settings, "telegram_bot_token", "1:x")
    monkeypatch.setattr(rt.settings, "market_data_provider", "twelvedata")
    monkeypatch.setattr(rt.settings, "broker_symbols", ["XAUUSD:XAUUSDm"])
    monkeypatch.setattr(rt.settings, "watchlist", ["XAUUSD"])
    monkeypatch.setattr(rt.settings, "signals_auto_validate", True)
    monkeypatch.setattr(rt.settings, "signals_allow_sell", True)
    state.set_state("execution", {"venue": "internal_paper", "mode": "auto"})
    applied = await signal_assist.apply_server_defaults(rt)
    assert set(applied) == {"venue", "broker:XAUUSD", "auto", "sell"}
    assert rt.router.venue == "signals" and signal_assist.broker_symbol("XAUUSD") == "XAUUSDm"
    assert auto_validation.settings()["enabled"] and auto_validation.due()
    assert state.risk_config().allow_short and state.get_state("shorts_validation", {}).get("pending")
    # the owner later turns sells off from Telegram: a restart does not turn them back on
    state.update_risk_config({"allow_short": False}, "owner")
    assert await signal_assist.apply_server_defaults(rt) == []
    assert not state.risk_config().allow_short
    text = signal_assist.setup_summary(rt)
    assert "XAUUSDm" in text and "لا تحتاج تسوي أي شيء" in text


def test_performance_costs_drawdown_and_breakdowns():
    from app.services.shadow import performance

    base = {"symbol": "XAUUSD", "strategy": "trend_following", "entry": 2000.0, "stop_loss": 1990.0, "direction": "long"}
    items = [
        {**base, "status": "win", "r": 2.0, "sent_at": "2026-11-02T10:00:00+00:00", "exit_time": "2026-11-02T15:00:00+00:00"},
        {**base, "status": "loss", "r": -1.0, "sent_at": "2026-11-03T10:00:00+00:00", "exit_time": "2026-11-03T12:00:00+00:00"},
        {**base, "status": "loss", "r": -1.0, "sent_at": "2026-11-04T10:00:00+00:00", "exit_time": "2026-11-04T12:00:00+00:00"},
        {**base, "status": "open", "r": None, "sent_at": "2026-11-05T10:00:00+00:00", "exit_time": None},
    ]
    p = performance(items, 10000, 0.5, spread_pct=0.01, slippage_pct=0.02)
    cost = (0.01 + 0.04) / 100 * 2000 / 10  # 0.1 R per trade
    assert abs(items[0]["net_r"] - (2.0 - cost)) < 0.01
    assert abs(p["net_r"] - (0.0 - 3 * cost)) < 0.02
    assert p["profit_factor"] == round((2 - cost) / (2 + 2 * cost), 2)
    assert p["max_drawdown_r"] == round(2 * (1 + cost), 2)
    assert p["balance"] < 10000 * 1.01 and len(p["curve"]) == 3
    assert p["by_asset"][0]["n"] == 3 and p["monthly"][0]["key"] == "2026-11"
