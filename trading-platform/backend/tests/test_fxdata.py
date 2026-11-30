"""Twelve Data / OANDA gold data providers (APIs mocked with respx) and headless Telegram administration."""
import json
from itertools import pairwise
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
import respx

from app.market.fxdata import CreditLimiter, OandaProvider, TwelveDataProvider
from app.market.service import build_provider
from app.market.types import MarketDataUnavailable
from app.services import state


def cfg(**kw):
    base = dict(twelvedata_api_key="TDKEY", twelvedata_daily_credits=800, twelvedata_minute_credits=8,
                oanda_api_token="OTOKEN", oanda_environment="practice", assumed_spread_pct=0.01,
                signal_contract_size_metals=100.0, signal_contract_size_forex=100000.0, signal_lot_step=0.01,
                watchlist=["XAUUSD"], market_data_provider="twelvedata")
    base.update(kw)
    return SimpleNamespace(**base)


def td_values(n, step_min=60, start=None, price=2650.0):
    start = start or (datetime.now(UTC) - timedelta(minutes=step_min * (n - 1) + 5)).replace(second=0, microsecond=0)
    out = []
    for i in range(n):
        t = start + timedelta(minutes=step_min * i)
        p = price + i * 0.5
        out.append({"datetime": t.strftime("%Y-%m-%d %H:%M:%S"), "open": f"{p}", "high": f"{p + 2}", "low": f"{p - 2}",
                    "close": f"{p + 1}"})
    return out


async def test_twelvedata_candles_quote_and_caching():
    with respx.mock(assert_all_called=False) as m:
        ts = m.get("https://api.twelvedata.com/time_series").mock(
            return_value=httpx.Response(200, json={"status": "ok", "values": td_values(300)}))
        q = m.get("https://api.twelvedata.com/quote").mock(return_value=httpx.Response(200, json={
            "symbol": "XAU/USD", "close": "2800.50", "percent_change": "0.4", "is_market_open": True,
            "timestamp": int(datetime.now(UTC).timestamp())}))
        p = TwelveDataProvider(cfg())
        cs = await p.get_candles("XAUUSD", "1h", 200)
        assert len(cs) == 200 and cs[-1].close > cs[0].close and not cs[-1].closed and cs[-2].closed
        assert ts.calls[0].request.url.params["symbol"] == "XAU/USD"
        assert ts.calls[0].request.url.params["interval"] == "1h"
        await p.get_candles("XAUUSD", "1h", 300)  # same cached request
        assert ts.call_count == 1
        book = await p.get_order_book("XAUUSD")
        tick = await p.get_ticker("XAUUSD")
        assert q.call_count == 1  # quote shared by ticker and order book
        assert tick.last == 2800.50 and book.depth_available is False
        assert book.best_ask - book.best_bid == pytest.approx(2800.50 * 0.0001)  # declared spread assumption
        assert p.is_market_open() is True
        assert p.usage()["day_used"] == 2
        rules = await p.get_symbol_rules("XAUUSD")
        assert rules.contract_size == 100 and rules.min_qty == pytest.approx(1.0)


async def test_twelvedata_errors_are_unavailable_never_invented():
    with respx.mock() as m:
        m.get("https://api.twelvedata.com/quote").mock(return_value=httpx.Response(
            200, json={"status": "error", "code": 401, "message": "**apikey** parameter is incorrect"}))
        p = TwelveDataProvider(cfg())
        with pytest.raises(MarketDataUnavailable, match="apikey"):
            await p.get_ticker("XAUUSD")
    with pytest.raises(MarketDataUnavailable, match="TWELVEDATA_API_KEY"):
        await TwelveDataProvider(cfg(twelvedata_api_key=None)).get_ticker("XAUUSD")


async def test_twelvedata_market_closed_flag():
    with respx.mock() as m:
        m.get("https://api.twelvedata.com/quote").mock(return_value=httpx.Response(200, json={
            "close": "2800", "is_market_open": False, "timestamp": 1}))
        p = TwelveDataProvider(cfg())
        await p.get_ticker("XAUUSD")
        assert p.is_market_open() is False


async def test_twelvedata_history_pages_backwards():
    end = datetime(2026, 11, 1, tzinfo=UTC)
    start = end - timedelta(hours=7000)
    calls = []

    def handler(request):
        calls.append(dict(request.url.params))
        hi = datetime.strptime(request.url.params["end_date"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        lo = datetime.strptime(request.url.params["start_date"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        n = min(5000, int((hi - lo).total_seconds() // 3600))
        first = hi - timedelta(hours=n - 1)  # newest bars of the window, like the API
        return httpx.Response(200, json={"status": "ok", "values": td_values(n, 60, first.replace(minute=0, second=0))})

    with respx.mock() as m:
        m.get("https://api.twelvedata.com/time_series").mock(side_effect=handler)
        cs = await TwelveDataProvider(cfg()).get_historical_candles("XAUUSD", "1h", start, end)
    assert len(calls) == 2
    assert 6900 <= len(cs) <= 7001 and all(a.open_time < b.open_time for a, b in pairwise(cs))


async def test_credit_limiter_respects_daily_limit():
    lim = CreditLimiter(per_minute=100, per_day=2)
    await lim.acquire()
    await lim.acquire()
    with pytest.raises(MarketDataUnavailable, match="daily"):
        await lim.acquire()
    lim2 = CreditLimiter(per_minute=1, per_day=100)
    await lim2.acquire()
    with pytest.raises(MarketDataUnavailable, match="per-minute"):
        await lim2.acquire(wait_max=0.1)


def oanda_candle(t, o, complete=True, price="mid"):
    v = {"o": f"{o}", "h": f"{o + 2}", "l": f"{o - 2}", "c": f"{o + 1}"}
    c = {"time": f"{t.timestamp():.9f}", "volume": 10, "complete": complete}
    if price == "BA":
        c["bid"] = {**v, "c": f"{o}"}
        c["ask"] = {**v, "c": f"{o + 0.3}"}
    else:
        c["mid"] = v
    return c


async def test_oanda_candles_and_real_bid_ask():
    now = datetime.now(UTC).replace(microsecond=0)

    def handler(request):
        assert request.headers["Authorization"] == "Bearer OTOKEN"
        g = request.url.params["granularity"]
        if g == "S5":
            return httpx.Response(200, json={"candles": [oanda_candle(now - timedelta(seconds=5), 2700, False, "BA")]})
        cs = [oanda_candle(now - timedelta(hours=300 - i), 2600 + i, i < 299) for i in range(300)]
        return httpx.Response(200, json={"instrument": "XAU_USD", "granularity": g, "candles": cs})

    with respx.mock() as m:
        route = m.get(url__startswith="https://api-fxpractice.oanda.com/v3/instruments/XAU_USD/candles").mock(side_effect=handler)
        p = OandaProvider(cfg(market_data_provider="oanda"))
        cs = await p.get_candles("XAUUSD", "1h", 100)
        assert len(cs) == 100 and not cs[-1].closed
        book = await p.get_order_book("XAUUSD")
        assert book.best_bid == 2700 and book.best_ask == pytest.approx(2700.3)
        t = await p.get_ticker("XAUUSD")
        assert t.last == pytest.approx(2700.15) and p.is_market_open()
        assert route.called
    with pytest.raises(MarketDataUnavailable, match="OANDA_API_TOKEN"):
        await OandaProvider(cfg(oanda_api_token=None)).get_ticker("XAUUSD")


def test_build_provider_selects_fx_providers():
    assert isinstance(build_provider(cfg(market_data_provider="twelvedata")), TwelveDataProvider)
    assert isinstance(build_provider(cfg(market_data_provider="oanda")), OandaProvider)


# ----------------------------------------------------------------------------- Telegram headless admin
from tests.test_pipeline_proof import rt  # noqa: E402,F401
from tests.test_telegram import CHAT, TOKEN, sent  # noqa: E402


@pytest.fixture
def bot(rt, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rt.settings, "telegram_bot_token", TOKEN)
    monkeypatch.setattr(rt.settings, "telegram_chat_id", CHAT)
    with respx.mock(assert_all_called=False) as mock:
        calls, updates = [], {"result": []}

        def handler(request):
            method = request.url.path.rsplit("/", 1)[-1]
            calls.append((method, json.loads(request.content or b"{}")))
            if method == "getUpdates":
                res, updates["result"] = updates["result"], []
                return httpx.Response(200, json={"ok": True, "result": res})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})

        mock.route(host="api.telegram.org").mock(side_effect=handler)
        yield {"rt": rt, "calls": calls, "updates": updates}


async def say(b, text, uid=1):
    b["updates"]["result"] = [{"update_id": uid, "message": {"chat": {"id": int(CHAT)}, "from": {"id": 42}, "text": text}}]
    await b["rt"].telegram.poll_once()


async def press(b, data, uid=2):
    b["updates"]["result"] = [{"update_id": uid, "callback_query": {
        "id": "cb", "data": data, "from": {"id": 42}, "message": {"message_id": 5, "chat": {"id": int(CHAT)}}}}]
    await b["rt"].telegram.poll_once()


async def test_signals_command_and_help(bot):
    await say(bot, "/help")
    help_msg = sent(bot["calls"], "sendMessage")[-1]
    assert "/validate" in help_msg["text"] and "/gold" in help_msg["text"] and help_msg["reply_markup"]["inline_keyboard"]
    await say(bot, "/signals", 2)
    assert "لا توجد إشارات مفتوحة" in sent(bot["calls"], "sendMessage")[-1]["text"]
    state.set_state("execution", {"venue": "signals", "mode": "manual"})
    await say(bot, "/status", 3)
    assert "إشارات مفتوحة" in sent(bot["calls"], "sendMessage")[-1]["text"]


async def test_validate_then_activate_button(bot, monkeypatch):
    import asyncio

    from app.api import routes
    from app.services import learning

    finished = asyncio.Event()
    real = routes.start_validate_all

    async def wrapped(body, user, on_done=None):
        async def done(job):
            await on_done(job)
            finished.set()
        return await real(body, user, on_done=done)

    monkeypatch.setattr(routes, "start_validate_all", wrapped)
    monkeypatch.setattr(routes, "_load_history", lambda *a: _hist())

    def fake_report(cs, cfg_, source):
        passed = cfg_.strategy == "trend_following"
        return {"validation": {"passed": passed, "checks": [{"name": "x", "passed": passed}], "data_source": source},
                "metrics": {"trades": 40, "total_return_pct": 12.0, "profit_factor": 1.6, "win_rate": 45, "max_drawdown_pct": 4.0,
                            "expectancy_r": 0.3},
                "out_of_sample": {"profit_factor": 1.4}, "in_sample": {}, "walk_forward": {}, "monte_carlo": {}, "baselines": {},
                "sensitivity": {}, "equity_curve": [], "trades": [], "limitations": []}

    monkeypatch.setattr("app.services.backtest.full_report", fake_report)
    await say(bot, "/validate xauusd")
    await asyncio.wait_for(finished.wait(), 10)
    res = [b for b in sent(bot["calls"], "sendMessage") if "reply_markup" in b][-1]
    btn = res["reply_markup"]["inline_keyboard"][0][0]
    assert btn["callback_data"].startswith("a:trend_following:")
    assert learning.strategy_status()["trend_following"]["status"] != "validated"  # nothing active before approval
    await press(bot, btn["callback_data"])
    assert learning.strategy_status()["trend_following"]["status"] == "validated"
    assert "تم تفعيل" in sent(bot["calls"], "sendMessage")[-1]["text"]
    await press(bot, "a:momentum:1", 3)  # a failed version cannot be activated from Telegram
    assert learning.strategy_status()["momentum"]["status"] != "validated"


async def _hist():
    from app.market.types import Candle

    t0 = datetime(2025, 1, 1, tzinfo=UTC)
    return [Candle(t0 + timedelta(hours=i), 100, 101, 99, 100.5, 1) for i in range(500)], "HISTORICAL"


async def test_resume_only_in_signals_mode(bot):
    from app.services.monitor import activate_kill_switch

    state.set_state("execution", {"venue": "mt5", "mode": "manual"})
    await activate_kill_switch(bot["rt"], "test", by="test")
    await say(bot, "/resume")
    assert "لوحة التحكم" in sent(bot["calls"], "sendMessage")[-1]["text"]
    await press(bot, "r:yes")
    assert state.kill_switch_active()
    state.set_state("execution", {"venue": "signals", "mode": "manual"})
    await say(bot, "/resume", 3)
    assert sent(bot["calls"], "sendMessage")[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "r:yes"
    await press(bot, "r:yes", 4)
    assert not state.kill_switch_active()


async def test_twelvedata_snapshot_passes_data_quality_checks():
    """A full MarketContext built from Twelve Data (all analysis timeframes + quote) is usable by the agents."""
    from app.market.service import MarketDataService

    mins = {"15min": 15, "1h": 60, "4h": 240, "1day": 1440}

    def handler(request):
        step = mins[request.url.params["interval"]]
        now = datetime.now(UTC)
        start = now - timedelta(minutes=step * 299)
        start = start.replace(second=0, microsecond=0) - timedelta(minutes=start.minute % min(step, 60))
        return httpx.Response(200, json={"status": "ok", "values": td_values(300, step, start)})

    with respx.mock() as m:
        m.get("https://api.twelvedata.com/time_series").mock(side_effect=handler)
        m.get("https://api.twelvedata.com/quote").mock(return_value=httpx.Response(200, json={
            "close": "2800.5", "is_market_open": True, "percent_change": "0.1"}))
        svc = MarketDataService(TwelveDataProvider(cfg()))
        ctx = await svc.build_context("XAUUSD")
    assert ctx.asset_class == "metals" and not ctx.errors, ctx.errors
    ok, problems = svc.critical_data_ok(ctx)
    assert ok, problems


async def test_closed_flag_expires_so_scans_resume(monkeypatch):
    import time as _t

    with respx.mock() as m:
        m.get("https://api.twelvedata.com/quote").mock(return_value=httpx.Response(200, json={"close": "2800", "is_market_open": False}))
        p = TwelveDataProvider(cfg())
        await p.get_ticker("XAUUSD")
    assert p.is_market_open() is False
    real = _t.monotonic
    monkeypatch.setattr("app.market.fxdata.time.monotonic", lambda: real() + 700)
    assert p.is_market_open() is True


def test_broker_suffix_symbols_map_to_plain_pair():
    assert TwelveDataProvider.td_symbol("XAUUSDm") == "XAU/USD"
    assert TwelveDataProvider.td_symbol("XAUUSDM") == "XAU/USD"
    assert TwelveDataProvider.td_symbol("EURUSD.pro") == "EUR/USD"
    assert OandaProvider.instrument("XAUUSDc") == "XAU_USD"


async def test_auto_mode_activates_passing_and_deactivates_failing(bot, monkeypatch):
    import asyncio

    from app.api import routes
    from app.services import auto_validation, learning

    state.set_state("execution", {"venue": "internal_paper", "mode": "manual"})
    monkeypatch.setattr(routes, "_load_history", lambda *a: _hist())
    passing = {"trend_following"}
    finished = asyncio.Event()

    def fake_report(cs, cfg_, source):
        ok = cfg_.strategy in passing
        return {"validation": {"passed": ok, "checks": [{"name": "x", "passed": ok}], "data_source": source},
                "metrics": {"trades": 40, "total_return_pct": 12.0, "profit_factor": 1.6, "win_rate": 45, "max_drawdown_pct": 4.0,
                            "expectancy_r": 0.3},
                "out_of_sample": {"profit_factor": 1.4}, "in_sample": {}, "walk_forward": {}, "monte_carlo": {}, "baselines": {},
                "sensitivity": {}, "equity_curve": [], "trades": [], "limitations": []}

    monkeypatch.setattr("app.services.backtest.full_report", fake_report)
    real_send = bot["rt"].telegram._send_validation

    async def send(chat_id, job):
        await real_send(chat_id, job)
        finished.set()

    monkeypatch.setattr(bot["rt"].telegram, "_send_validation", send)
    await say(bot, "/auto")
    assert sent(bot["calls"], "sendMessage")[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "u:yes"
    assert not auto_validation.settings()["enabled"]  # nothing changes before the owner's explicit approval
    await press(bot, "u:yes")
    await asyncio.wait_for(finished.wait(), 10)
    assert auto_validation.settings()["enabled"] and state.get_state("execution")["venue"] == "signals"
    assert learning.strategy_status()["trend_following"]["status"] == "validated"
    assert learning.strategy_status()["momentum"]["status"] != "validated"
    assert "فُعّلت تلقائياً" in sent(bot["calls"], "sendMessage")[-1]["text"]
    assert "reply_markup" not in sent(bot["calls"], "sendMessage")[-1]
    assert not auto_validation.due()

    # next week: trend_following fails re-validation -> deactivated automatically
    passing.clear()
    finished.clear()
    await bot["rt"].telegram.run_auto_validation()
    await asyncio.wait_for(finished.wait(), 10)
    assert learning.strategy_status()["trend_following"]["status"] != "validated"
    assert "أُوقفت" in sent(bot["calls"], "sendMessage")[-1]["text"]

    await say(bot, "/auto off", 9)
    assert not auto_validation.settings()["enabled"]


def test_auto_due_and_venue_guard(rt):  # noqa: F811
    from datetime import UTC, datetime, timedelta

    from app.services import auto_validation

    assert not auto_validation.due()
    auto_validation.enable("t")
    assert auto_validation.due()
    auto_validation.mark_run()
    assert not auto_validation.due()
    assert auto_validation.due(datetime.now(UTC) + timedelta(days=8))
    state.set_state("execution", {"venue": "mt5", "mode": "manual"})
    assert not auto_validation.applies(rt)  # never auto-activates when trades could be executed
    state.set_state("execution", {"venue": "signals", "mode": "manual"})
    assert auto_validation.applies(rt)
