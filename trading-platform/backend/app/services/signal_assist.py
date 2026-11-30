"""Signals-only assistant: everything that helps a person who places the trades by hand.

* Chart image for each signal (real candles + entry / stop-loss / take-profit lines).
* Sizing balance the owner sets from Telegram (/balance), used to compute lots.
* Broker symbol name shown in messages (e.g. XAUUSDm on Exness) - /broker.
* Live management alerts for open signals:
    - price reached +1R  -> suggest moving the stop-loss to the entry (break-even), once;
    - a high-impact economic event for the symbol's currencies within 30 minutes, once per event.
* Text for /open (open signals with live R) and /report (hypothetical track record).

All figures come from real market data; nothing is invented. Outcomes are labelled hypothetical because
the platform does not know the owner's actual fills.
"""
from __future__ import annotations

import io
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import session_scope
from app.models import ShadowTrade
from app.services import state

log = logging.getLogger(__name__)
PREFS = "signal_prefs"
ALERTS = "signal_alerts"


# ------------------------------------------------------------------ owner preferences
def prefs() -> dict:
    return {"balance": None, "broker_symbols": {}, "lang": "ar", **state.get_state(PREFS, {})}


def set_pref(key: str, value, by: str) -> dict:
    if key not in ("lang",):
        raise ValueError("unknown preference")
    new = {**prefs(), key: value}
    state.set_state(PREFS, new)
    state.audit("signals.pref", by, details={key: value})
    return new


def set_balance(value: float, by: str) -> dict:
    if not 50 <= value <= 10_000_000:
        raise ValueError("balance must be between 50 and 10,000,000")
    new = {**prefs(), "balance": round(float(value), 2)}
    state.set_state(PREFS, new)
    state.audit("signals.balance", by, details={"balance": new["balance"]})
    return new


def set_broker_symbol(symbol: str, broker_symbol: str, by: str) -> dict:
    p = prefs()
    p["broker_symbols"] = {**p["broker_symbols"], symbol.upper(): broker_symbol.strip()[:24]}
    state.set_state(PREFS, p)
    state.audit("signals.broker_symbol", by, details={symbol: broker_symbol})
    return p


def broker_symbol(symbol: str) -> str:
    return prefs()["broker_symbols"].get(symbol.upper(), symbol.upper())


async def apply_server_defaults(rt) -> list[str]:
    """Apply the owner's installer answers (.env) once, so the signals server needs no Telegram commands.

    * BROKER_SYMBOLS=XAUUSD:XAUUSDm -> broker names in messages
    * SIGNALS_AUTO_VALIDATE=true    -> automatic weekly validation (owner consent given in the installer)
    * SIGNALS_ALLOW_SELL=true       -> sell signals, only after a validation run that includes them
    Each item is applied once (recorded), so a later change made from Telegram is not overwritten.
    """
    from app.execution.router import set_execution_settings
    from app.services import auto_validation

    s = rt.settings
    done = state.get_state("server_defaults", {})
    applied = []
    if s.telegram_bot_token and rt.router.venue != "signals" and s.market_data_provider in ("twelvedata", "oanda") \
            and not done.get("venue"):
        set_execution_settings("signals", "manual", s, "installer")
        applied.append("venue")
    for pair in s.broker_symbols:
        sym, _, name = pair.partition(":")
        key = f"broker:{sym.upper()}"
        if name and not done.get(key):
            set_broker_symbol(sym, name, "installer")
            applied.append(key)
    if s.signals_auto_validate and not done.get("auto"):
        if not auto_validation.settings()["enabled"]:
            auto_validation.enable("installer")
        applied.append("auto")
    if s.signals_allow_sell and not done.get("sell"):
        if not state.risk_config().allow_short:
            state.update_risk_config({"allow_short": True}, "installer")
            state.set_state("shorts_validation", {"pending": True})
            st = auto_validation.settings()
            state.set_state(auto_validation.KEY, {**st, "last_run_at": None})  # re-validate both directions soon
        applied.append("sell")
    if applied:
        state.set_state("server_defaults", {**done, **{k: datetime.now(UTC).isoformat() for k in applied}})
        state.audit("signals.server_defaults", "installer", details={"applied": applied})
    return applied


def setup_summary(rt) -> str:
    """One message telling the owner what the server is doing - nothing for them to configure."""
    from app.services import auto_validation, learning

    s = rt.settings
    sym = (s.watchlist or ["XAUUSD"])[0]
    active = [k for k, v in learning.strategy_status().items() if v["status"] == "validated"]
    pending_sell = state.get_state("shorts_validation", {}).get("pending")
    auto = auto_validation.settings()
    bal = prefs()["balance"] or s.paper_starting_balance
    lines = [
        "✅ <b>VX Trading جاهز ويعمل 24 ساعة</b>",
        f"• الرمز: {broker_symbol(sym)} · الرصيد لحساب اللوت: ${bal:,.0f} · مخاطرة 0.5% لكل صفقة",
        f"• الوضع: {'🔔 إشارات فقط (لا يُنفَّذ أي شيء)' if rt.router.venue == 'signals' else rt.router.venue}",
        f"• الاختبار التلقائي: {'🤖 يعمل (أسبوعياً)' if auto['enabled'] else 'متوقف'}",
        "• الاتجاه: " + ("شراء وبيع" + (" (البيع يبدأ بعد انتهاء الاختبار)" if pending_sell else "")
                         if state.risk_config().allow_short else "شراء فقط"),
        "• الاستراتيجيات المفعّلة: " + (", ".join(active) if active else "بانتظار نتيجة الاختبار"),
        "",
        "لا تحتاج تسوي أي شيء. ستصلك الإشارات مع الرسم، ومتابعة كل صفقة، ونتيجتها.",
        "الأوامر موجودة في القائمة ( / ) إذا احتجتها.",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ chart
def render_chart(candles, info: dict, title: str) -> bytes | None:
    """PNG candlestick chart (last ~80 bars) with entry / SL / TP. Returns None if rendering is unavailable."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
    except Exception:  # noqa: BLE001 - charts are optional
        return None
    cs = list(candles)[-80:]
    if len(cs) < 10:
        return None
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=110)
    bg, grid, txt = "#0b0d12", "#1f2430", "#c9ced8"
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)
    for i, c in enumerate(cs):
        up = c.close >= c.open
        col = "#16c784" if up else "#ea3943"
        ax.plot([i, i], [c.low, c.high], color=col, linewidth=0.8)
        ax.add_patch(Rectangle((i - 0.32, min(c.open, c.close)), 0.64, max(abs(c.close - c.open), 1e-9), color=col))
    n = len(cs)
    # projected reward (green) and risk (red) zones to the right of the last candle
    ax.add_patch(Rectangle((n - 0.5, min(info["entry"], info["take_profit"])), 12,
                           abs(info["take_profit"] - info["entry"]), color="#16c784", alpha=0.14))
    ax.add_patch(Rectangle((n - 0.5, min(info["entry"], info["stop_loss"])), 12,
                           abs(info["stop_loss"] - info["entry"]), color="#ea3943", alpha=0.14))
    from app.services.signal_format import levels as _levels

    lv = _levels(info["entry"], info["stop_loss"], info["take_profit"], info.get("direction", "long"))
    ax.add_patch(Rectangle((n - 0.5, min(lv["zone_low"], lv["zone_high"])), 12, abs(lv["zone_high"] - lv["zone_low"]),
                           color="#f5b301", alpha=0.22))
    marks = [(lv["tp3"], "TP3", "#7fe3b8"), (lv["tp2"], "TP2", "#16c784"), (lv["tp1"], "TP1", "#16c784"),
             (info["entry"], "ENTRY", "#f5b301"), (info["stop_loss"], "SL", "#ea3943")]
    for price, label, col in marks:
        ax.axhline(price, color=col, linewidth=1.1, linestyle="--", alpha=0.9)
        ax.text(n + 11.3, price, f"{label} {price:.5g}", color=col, va="center", ha="right", fontsize=9, fontweight="bold",
                bbox={"facecolor": bg, "edgecolor": col, "boxstyle": "round,pad=0.25", "linewidth": 0.8})
    lo = min(min(c.low for c in cs), info["stop_loss"], lv["tp3"])
    hi = max(max(c.high for c in cs), info["stop_loss"], lv["tp3"])
    pad = (hi - lo) * 0.06
    ax.set_ylim(lo - pad, hi + pad)
    ax.set_xlim(-1, n + 11.5)
    ax.grid(color=grid, linewidth=0.6)
    ax.tick_params(colors=txt, labelsize=8)
    ax.set_xticks([0, n // 2, n - 1])
    ax.set_xticklabels([cs[0].open_time.strftime("%d %b %H:%M"), cs[n // 2].open_time.strftime("%d %b %H:%M"),
                        cs[-1].open_time.strftime("%d %b %H:%M")])
    for sp in ax.spines.values():
        sp.set_color(grid)
    ax.set_title(title, color="#f5b301", fontsize=12, fontweight="bold", loc="left")
    fig.text(0.99, 0.01, "VX Trading · UTC · not financial advice", color="#5b6273", fontsize=7, ha="right")
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png", facecolor=bg)
    plt.close(fig)
    return buf.getvalue()


# ------------------------------------------------------------------ live management alerts
def _alerted() -> dict:
    return state.get_state(ALERTS, {})


def _mark(key: str) -> None:
    a = _alerted()
    a[key] = datetime.now(UTC).isoformat()
    if len(a) > 500:  # keep the newest entries only
        a = dict(sorted(a.items(), key=lambda kv: kv[1])[-300:])
    state.set_state(ALERTS, a)


def open_signals() -> list[ShadowTrade]:
    with session_scope() as s:
        rows = list(s.scalars(select(ShadowTrade).where(ShadowTrade.kind == "signal", ShadowTrade.status == "open")
                              .order_by(ShadowTrade.decision_time)))
        s.expunge_all()
        return rows


def r_now(t: ShadowTrade, price: float) -> float | None:
    risk = abs(t.entry_price - t.stop_loss)
    if not risk:
        return None
    d = 1 if t.direction == "long" else -1
    return round(d * (price - t.entry_price) / risk, 2)


def _currencies(symbol: str) -> set[str]:
    s = symbol.upper()
    out = {s[3:6]} if len(s) >= 6 else set()
    if s[:3] not in ("XAU", "XAG", "XPT", "XPD"):
        out.add(s[:3])
    return out or {"USD"}


async def _tp3_watch(rt, done: dict, sent: list[str]) -> None:
    """After TP2 (the validated target) the signal is closed as a win; keep watching 72 h for the TP3 extension."""
    from app.services.signal_format import levels

    since = datetime.now(UTC) - timedelta(hours=72)
    with session_scope() as s:
        rows = list(s.scalars(select(ShadowTrade).where(ShadowTrade.kind == "signal", ShadowTrade.status == "win",
                                                        ShadowTrade.exit_time >= since)))
        s.expunge_all()
    for t in rows:
        if f"tp3:{t.id}" in done:
            continue
        lv = levels(t.entry_price, t.stop_loss, t.take_profit, t.direction)
        try:
            price = (await rt.market.provider.get_ticker(t.symbol)).last
        except Exception:  # noqa: BLE001
            continue
        if (t.direction == "long" and price >= lv["tp3"]) or (t.direction == "short" and price <= lv["tp3"]):
            await rt.notifier.notify("take_profit", f"{t.symbol}: TP3 extension reached", f"price {price:.5g}",
                                     telegram_text=(f"🚀 <b>{broker_symbol(t.symbol)}</b>: وصل السعر <b>الهدف 3 (TP3)</b> "
                                                    f"<code>{lv['tp3']:.5g}</code> بعد الهدف 2.\n<i>امتداد غير مختبر تاريخياً</i>"))
            _mark(f"tp3:{t.id}")
            sent.append(f"tp3:{t.id}")


async def management_alerts(rt) -> list[str]:
    """Open-signal lifecycle: TP1, invalidation, high-impact news, TP3. Returns the alert keys sent."""
    sent: list[str] = []
    done = _alerted()
    await _tp3_watch(rt, done, sent)
    rows = open_signals()
    if not rows:
        return sent
    from app.intel.calendar import CalendarEngine

    now = datetime.now(UTC)
    events = [e for e in CalendarEngine.upcoming(hours=1, now=now) if (e.impact or "").lower() == "high"]
    for t in rows:
        side = "شراء BUY" if t.direction == "long" else "بيع SELL"
        bsym = broker_symbol(t.symbol)
        try:
            ticker = await rt.market.provider.get_ticker(t.symbol)
            price = ticker.last
        except Exception:  # noqa: BLE001 - no price, no price-based alert (never guess)
            price = None
        r = r_now(t, price) if price is not None else None
        # TP1 (= +1R): partial profit and move the stop to break-even
        if r is not None and r >= 1.0 and f"be:{t.id}" not in done:
            await rt.notifier.notify(
                "take_profit", f"{t.symbol}: TP1 (+1R) reached - consider moving SL to entry",
                f"Price {price:.5g}, entry {t.entry_price:.5g}.",
                telegram_text=(f"🎯 <b>{bsym}</b> {side}: وصلت <b>الهدف 1 (TP1)</b> = +{r:.1f}R\n"
                               f"السعر الحالي <code>{price:.5g}</code>\n"
                               f"💡 اقتراح: اجنِ جزءاً من الربح وحرّك وقف الخسارة إلى سعر الدخول <code>{t.entry_price:.5g}</code> "
                               f"(تعادل) لتحمي الصفقة.\n<i>اقتراح إدارة صفقة، ليس نصيحة مالية</i>"))
            _mark(f"be:{t.id}")
            sent.append(f"be:{t.id}")
        # invalidation: a fresh change of character against the trade before TP1
        if f"be:{t.id}" not in done and f"inv:{t.id}" not in done and (r is None or r < 1.0):
            try:
                from app.agents.smc_agent import analyze_smc

                h1 = [c for c in await rt.market.get_candles(t.symbol, "1h", 300) if c.closed]
                dt = t.decision_time if t.decision_time.tzinfo else t.decision_time.replace(tzinfo=UTC)
                smc = analyze_smc(h1)
                n = len(h1[-150:])
                against = "CHoCH_down" if t.direction == "long" else "CHoCH_up"
                hit = [i for i, k in smc.events if k == against and h1[-150:][i].open_time >= dt]
            except Exception:  # noqa: BLE001
                hit, n = [], 0
            if hit and n:
                await rt.notifier.notify(
                    "stop_loss", f"{t.symbol}: setup invalidated (structure turned against the trade)", "CHoCH",
                    telegram_text=(f"⚠️ <b>{bsym}</b> {side}: <b>الإعداد لم يعد صالحاً</b>\n"
                                   f"تغيّر هيكل السوق على الساعة ضد الصفقة (CHoCH)"
                                   + (f"، والصفقة الآن {r:+.2f}R" if r is not None else "") + ".\n"
                                   "💡 فكّر في الخروج أو تقليل المخاطرة. إذا لم تدخل بعد: لا تدخل."))
                _mark(f"inv:{t.id}")
                sent.append(f"inv:{t.id}")
        # high-impact news within 30 minutes
        for e in events:
            at = e.scheduled_at if e.scheduled_at.tzinfo else e.scheduled_at.replace(tzinfo=UTC)
            mins = (at - now).total_seconds() / 60
            key = f"news:{t.id}:{e.id}"
            if 0 <= mins <= 30 and (e.country or "").upper() in _currencies(t.symbol) and key not in done:
                await rt.notifier.notify(
                    "risk_limit", f"High-impact event in {int(mins)} min while {t.symbol} signal is open", e.title,
                    telegram_text=(f"⚠️ <b>خبر قوي بعد {int(mins)} دقيقة</b>: {e.title} ({e.country})\n"
                                   f"عندك إشارة مفتوحة على <b>{bsym}</b> {side}. الأخبار القوية تسبب حركة سريعة "
                                   f"وانزلاق سعري؛ فكّر في تقليل المخاطرة أو تحريك الوقف للتعادل."))
                _mark(key)
                sent.append(key)
    return sent


# ------------------------------------------------------------------ texts
async def open_text(rt) -> str:
    rows = open_signals()
    if not rows:
        return "📭 لا توجد إشارات مفتوحة الآن."
    lines = ["📂 <b>الإشارات المفتوحة</b> (افتراضية بسعر الإشارة)"]
    for t in rows:
        try:
            price = (await rt.market.provider.get_ticker(t.symbol)).last
            r = r_now(t, price)
            now_txt = f"الآن <code>{price:.5g}</code> → <b>{r:+.2f}R</b>"
        except Exception:  # noqa: BLE001
            now_txt = "السعر غير متاح الآن"
        dt = t.decision_time if t.decision_time.tzinfo else t.decision_time.replace(tzinfo=UTC)
        hrs = (datetime.now(UTC) - dt).total_seconds() / 3600
        lines.append(f"• <b>{broker_symbol(t.symbol)}</b> {'🟢 شراء' if t.direction == 'long' else '🔴 بيع'} "
                     f"دخول <code>{t.entry_price:.5g}</code> · SL <code>{t.stop_loss:.5g}</code> · "
                     f"TP <code>{t.take_profit:.5g}</code>\n  {now_txt} · منذ {hrs:.1f} ساعة")
    return "\n".join(lines)


def report_text(days: int = 30) -> str:
    from app.config import get_settings
    from app.services.shadow import track_record_full

    tr = track_record_full(get_settings())
    perf = tr["performance"]
    since = datetime.now(UTC) - timedelta(days=days)
    recent = [i for i in tr["items"] if datetime.fromisoformat(i["sent_at"]).replace(tzinfo=UTC) >= since
              and i["status"] in ("win", "loss", "expired")]
    rs = [i.get("net_r", i["r"]) for i in recent if i["r"] is not None]
    wins = sum(1 for r in rs if r > 0)
    pf = "∞" if perf["profit_factor_infinite"] else (perf["profit_factor"] if perf["profit_factor"] is not None else "—")
    lines = [f"📊 <b>تقرير الإشارات — آخر {days} يوم</b> (افتراضي، بعد تقدير السبريد والانزلاق)",
             f"المنتهية: {len(recent)} · ✅ {wins} · ❌ {len(recent) - wins}",
             f"نسبة النجاح: {round(wins / len(recent) * 100) if recent else 0}% · المجموع: {sum(rs):+.2f}R",
             f"المفتوحة الآن: {tr['open']}",
             "",
             "<b>منذ البداية</b>",
             f"عامل الربح PF: {pf} · أقصى تراجع: {perf['max_drawdown_pct']}% ({perf['max_drawdown_r']}R)",
             f"رصيد محاكاة: ${perf['start_balance']:,.0f} → <b>${perf['balance']:,.2f}</b> ({perf['return_pct']:+.2f}%) "
             f"بمخاطرة {perf['risk_pct']}% لكل إشارة"]
    for a in perf["by_asset"][:4]:
        lines.append(f"• {broker_symbol(a['key'])}: {a['n']} إشارة · {a['wins']} رابحة · {a['r']:+.2f}R")
    for i in recent[:6]:
        icon = "🎯" if i["status"] == "win" else ("❌" if i["status"] == "loss" else "⌛")
        lines.append(f"{icon} {broker_symbol(i['symbol'])} {'BUY' if i['direction'] == 'long' else 'SELL'} "
                     f"{i.get('net_r', i['r'] or 0):+.2f}R · {i['sent_at'][:10]}")
    lines.append("<i>R = مضاعف المخاطرة: +2R تعني ربح ضعف المبلغ المخاطَر به. نتائج افتراضية وليست صفقات منفّذة؛ "
                 "النتائج السابقة لا تضمن المستقبل.</i>")
    return "\n".join(lines)
