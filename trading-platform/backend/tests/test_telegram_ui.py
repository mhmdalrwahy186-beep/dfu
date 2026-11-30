"""Telegram menu commands, buttons, pause/resume, risk & settings, and the Smart Money (SMC) agent."""
from datetime import UTC, datetime, timedelta

from app.agents.smc_agent import analyze_smc, swings
from app.market.types import Candle
from app.services import signal_assist, state
from app.services import telegram_ui as ui
from tests.test_fxdata import press, say
from tests.test_pipeline_proof import build, rt  # noqa: F401
from tests.test_signals_mode import send_signal, use_signals
from tests.test_telegram import sent, tg  # noqa: F401


def last(t):
    return sent(t["calls"], "sendMessage")[-1]


async def test_start_menu_and_menu_buttons(tg):  # noqa: F811
    await say(tg, "/start")
    m = last(tg)
    assert "VX Trading" in m["text"]
    datas = [b["callback_data"] for row in m["reply_markup"]["inline_keyboard"] for b in row]
    assert {"m:market", "m:gold", "m:signals", "m:performance", "m:agents", "m:why", "m:news", "m:risk", "m:settings",
            "m:history"} <= set(datas)
    await press(tg, "m:history")
    assert "لا توجد إشارات سابقة" in last(tg)["text"]


async def test_analysis_never_sends_a_signal(tg):  # noqa: F811
    use_signals()
    await say(tg, "/gold BTCUSDT")
    text = last(tg)["text"]
    assert "BTCUSDT" in text and ("السعر" in text) and "تحليل فقط" in text
    assert not sent(tg["calls"], "sendPhoto")  # no signal


async def test_pause_blocks_scans_until_resume(tg):  # noqa: F811
    use_signals()
    await say(tg, "/pause")
    assert ui.paused()
    res = await tg["rt"].orchestrator.scan_once()
    assert res["skipped"].startswith("paused")
    await say(tg, "/scan", 2)
    assert "متوقفة مؤقتاً" in last(tg)["text"]
    await say(tg, "/resume", 3)
    assert not ui.paused()


async def test_agents_history_after_a_signal(tg):  # noqa: F811
    use_signals()
    await send_signal(tg)
    await say(tg, "/agents")
    text = last(tg)["text"]
    assert "TRADE" in text and "21 Smart Money Concepts" in text and "15 Risk Management" in text
    await say(tg, "/history", 2)
    assert "BUY @" in last(tg)["text"]
    await say(tg, "/signals", 3)
    assert "الإشارات المفتوحة" in last(tg)["text"]


async def test_risk_buttons_bounded(tg):  # noqa: F811
    await say(tg, "/risk")
    datas = [b["callback_data"] for row in last(tg)["reply_markup"]["inline_keyboard"] for b in row]
    assert "k:risk_per_trade_pct:1.0" in datas
    await press(tg, "k:risk_per_trade_pct:1.0")
    assert state.risk_config().risk_per_trade_pct == 1.0
    await press(tg, "k:risk_per_trade_pct:5.0", 3)  # not offered -> refused
    assert state.risk_config().risk_per_trade_pct == 1.0
    await press(tg, "k:leverage:10", 4)
    assert state.risk_config().leverage == 1


async def test_settings_language_toggle_and_news(tg):  # noqa: F811
    await say(tg, "/settings")
    await press(tg, "g:lang")
    assert signal_assist.prefs()["lang"] == "en"
    await say(tg, "/help", 3)
    assert "analyze gold" in last(tg)["text"]
    await say(tg, "/news", 4)
    assert "News & events" in last(tg)["text"]
    await press(tg, "g:pause", 5)
    assert ui.paused()


# ----------------------------------------------------------------------------- SMC detection
def bars(prices):
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    out = []
    for i, (o, c) in enumerate(prices):
        out.append(Candle(t0 + timedelta(hours=i), o, max(o, c) + 0.2, min(o, c) - 0.2, c, 1))
    return out


def test_smc_bos_choch_fvg_and_sweep():
    up = [(100 + i, 101 + i) for i in range(15)]
    pull = [(115 - i * 0.5, 114.5 - i * 0.5) for i in range(6)]
    up2 = [(112 + i * 2, 114 + i * 2) for i in range(8)]                     # breaks the prior high -> BOS_up
    crash = [(128 - i * 3, 125 - i * 3) for i in range(10)]                    # breaks the swing low -> CHoCH_down
    st = analyze_smc(bars(up + pull + up2 + crash))
    kinds = [k for _, k in st.events]
    assert "BOS_up" in kinds and "CHoCH_down" in kinds and st.trend == "bearish"
    assert st.order_blocks and st.position is not None and 0 <= st.position <= 1
    gap = bars([(100, 101), (101, 102), (104, 105), (105, 106)] + [(106 + i, 107 + i) for i in range(30)])
    assert any(g["type"] == "bullish" for g in analyze_smc(gap).fvgs)
    h, low = [1, 2, 5, 2, 1, 1, 1], [0, 1, 4, 1, 0, 0, 0]
    assert swings(h, low, n=2)[0] == [2]


async def test_smc_agent_rejects_fresh_choch_against_trade(rt, monkeypatch):  # noqa: F811
    from app.agents.smc_agent import SmartMoneyAgent

    prop, ctx = await build(rt)
    seq, p = [], 100.0
    for _ in range(12):  # zig-zag uptrend: higher highs and higher lows (swing points exist)
        for _ in range(4):
            seq.append((p, p + 1))
            p += 1
        for _ in range(2):
            seq.append((p, p - 0.6))
            p -= 0.6
    drop = [(p - i * 1.5, p - (i + 1) * 1.5) for i in range(4)]  # breaks the last swing low now -> CHoCH_down
    candles = bars(seq + drop) + [Candle(datetime(2030, 1, 1, tzinfo=UTC), 1, 1, 1, 1, 1, closed=False)]

    class Ctx:
        pass

    actx = Ctx()
    actx.proposal, actx.agent_params, actx.now, actx.settings = prop, {}, datetime.now(UTC), rt.settings
    actx.market = ctx
    ctx.candles = {"1h": candles, "4h": candles}
    out = await SmartMoneyAgent().analyze(actx)  # the real agent (the fixture stubs the registered ones)
    assert out["decision"].value == "REJECT" and any("CHoCH" in r or "sweep" in r or "discount" in r
                                                      for r in out["rejection_reasons"])
