"""Telegram user interface: main menu with buttons, market analysis, agents, history, risk, news, settings, pause.

Arabic by default; English via /settings. All numbers come from stored or live market data; when data is
missing the bot says so instead of guessing. Analysis commands (/gold, /btc, /forex, /market) never send
signals: only the scanner + unanimous agents can.
"""
from __future__ import annotations

import html
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.db import session_scope
from app.models import AgentDecision, ConsensusResult, NewsItem, ShadowTrade, TradeProposal
from app.services import state

ANALYSIS = {"gold": "XAUUSD", "btc": "BTCUSD", "forex": "EURUSD"}


def _e(x) -> str:
    return html.escape(str(x))


def lang() -> str:
    from app.services.signal_assist import prefs

    return prefs().get("lang", "ar")


def L(ar: str, en: str) -> str:
    return en if lang() == "en" else ar


def paused() -> bool:
    return bool(state.get_state("signals_pause", {}).get("paused"))


def set_paused(value: bool, by: str) -> None:
    state.set_state("signals_pause", {"paused": value, "at": datetime.now(UTC).isoformat(), "by": by})
    state.audit("signals.pause" if value else "signals.unpause", by)


# ------------------------------------------------------------------ menus
def main_menu() -> dict:
    b = lambda ar, en, cmd: {"text": L(ar, en), "callback_data": f"m:{cmd}"}  # noqa: E731
    return {"inline_keyboard": [
        [b("📊 السوق", "📊 Market", "market"), b("🥇 الذهب", "🥇 Gold", "gold")],
        [b("🔔 الإشارات النشطة", "🔔 Active signals", "signals"), b("📈 الأداء", "📈 Performance", "performance")],
        [b("🤖 قرارات الوكلاء", "🤖 Agents", "agents"), b("🔎 ليش ما في صفقة؟", "🔎 Why no trade?", "why")],
        [b("📰 الأخبار", "📰 News", "news"), b("🛡 المخاطر", "🛡 Risk", "risk")],
        [b("⚙️ الإعدادات", "⚙️ Settings", "settings"), b("📜 السجل", "📜 History", "history")],
    ]}


def start_text(rt) -> str:
    from app.services import signal_assist

    return L("🟡 <b>VX Trading</b> — بوت إشارات بالذكاء الاصطناعي\n"
             "يحلل السوق باستمرار بـ 21 وكيلاً مستقلاً، ولا يرسل إشارة إلا إذا وافقت كل الوكلاء المطلوبة.\n"
             "عند الشك: لا صفقة. هدفه حماية رأس المال، لا كثرة الإشارات.\n\n",
             "🟡 <b>VX Trading</b> — AI multi-agent signal bot\n"
             "It watches the market continuously with 21 independent agents and sends a signal only when every "
             "required agent approves. When uncertain: NO TRADE. Capital protection first.\n\n") + \
        signal_assist.setup_summary(rt).split("\n", 1)[1]


def help_text() -> str:
    rows = [("/start", "القائمة الرئيسية", "main menu"), ("/market", "نظرة على السوق", "market overview"),
            ("/scan", "فحص كل الأسواق الآن", "scan all markets now"), ("/gold", "تحليل الذهب", "analyze gold"),
            ("/btc", "تحليل البيتكوين", "analyze Bitcoin"), ("/forex", "تحليل اليورو/دولار", "analyze EUR/USD"),
            ("/signals", "الإشارات النشطة", "active signals"), ("/agents", "قرارات الوكلاء", "agent decisions"),
            ("/performance", "الأداء", "performance"), ("/history", "الإشارات السابقة", "previous signals"),
            ("/risk", "إعدادات المخاطرة", "risk settings"), ("/news", "الأخبار والأحداث", "news & events"),
            ("/settings", "الإعدادات", "settings"), ("/why", "ليش ما في صفقة؟", "why no trade?"),
            ("/pause", "إيقاف الإشارات مؤقتاً", "pause signals"), ("/resume", "استئناف الإشارات", "resume signals"),
            ("/status", "حالة النظام", "system status"), ("/validate", "اختبار الاستراتيجيات", "validate strategies"),
            ("/auto", "الوضع التلقائي", "auto mode"), ("/sell", "إشارات البيع", "sell signals"),
            ("/stop", "إيقاف طارئ", "emergency stop")]
    return "🟡 <b>VX Trading</b>\n" + "\n".join(f"{c} — {L(a, e)}" for c, a, e in rows)


# ------------------------------------------------------------------ market analysis (never sends signals)
async def analysis_text(rt, symbol: str) -> str:
    from app import indicators as ind
    from app import regime as rg
    from app.agents.market_agents import TechnicalAnalysisAgent, closed
    from app.agents.smc_agent import analyze_smc
    from app.intel.calendar import CalendarEngine
    from app.services import learning, signal_assist
    from app.services.orchestrator import generate_candidates

    ctx = await rt.market.build_context(symbol)
    ok, problems = rt.market.critical_data_ok(ctx)
    name = signal_assist.broker_symbol(symbol)
    if ctx.price is None or not ctx.candles.get("1h"):
        return L(f"⚠️ لا توجد بيانات كافية لـ {_e(name)} الآن (لن أخمّن): ", f"⚠️ No usable data for {_e(name)} now (no guessing): ") + \
            _e("; ".join(ctx.errors)[:300] or "unavailable")
    lines = [f"📊 <b>{_e(name)}</b> — {L('تحليل', 'analysis')} ({ctx.data_mode.value})",
             f"{L('السعر', 'Price')}: <code>{ctx.price:.5g}</code>" +
             (f" · {ctx.ticker.change_pct_24h:+.2f}% (24h)" if ctx.ticker else "")]
    for tf in ("15m", "1h", "4h", "1d"):
        cs = closed(ctx.candles.get(tf, []))
        if len(cs) >= 210:
            sc, _ = TechnicalAnalysisAgent.tf_score(ind.compute(cs))
            arrow = "🟢" if sc > 0.15 else "🔴" if sc < -0.15 else "⚪"
            lines.append(f"{arrow} {tf}: {sc:+.2f}")
        else:
            lines.append(f"⚪ {tf}: {L('بيانات غير كافية', 'insufficient data')}")
    h1 = closed(ctx.candles.get("1h", []))
    if len(h1) >= 210:
        reg = rg.classify(h1)
        iset = ind.compute(h1)
        lines.append(f"{L('حالة السوق', 'Regime')}: {_e(reg.get('regime'))}")
        lines.append(f"RSI {iset.rsi:.0f} · ATR {iset.atr:.4g} · ADX {iset.adx:.0f}")
        sup = [f"{x['price']:.5g}" for x in iset.support[:2]]
        res = [f"{x['price']:.5g}" for x in iset.resistance[:2]]
        lines.append(f"{L('دعم', 'Support')}: {', '.join(sup) or '—'} · {L('مقاومة', 'Resistance')}: {', '.join(res) or '—'}")
    if len(h1) >= 60:
        smc = analyze_smc(h1)
        last = smc.events[-1][1] if smc.events else "—"
        zone = "—" if smc.position is None else (L("منطقة غالية (Premium)", "premium") if smc.position > 0.5 else L("منطقة رخيصة (Discount)", "discount"))
        lines.append(f"SMC: {L('الهيكل', 'structure')} {smc.trend} · {L('آخر حدث', 'last event')} {last} · {zone}")
    if ok:
        cands = generate_candidates(ctx, state.risk_config().allow_short, learning.strategy_status())
        active = {k for k, v in learning.strategy_status().items() if v["status"] == "validated"}
        mine = [c for c in cands if c.strategy in active]
        lines.append(L("الإعداد الآن: ", "Setup now: ") + (
            ", ".join(f"{c.strategy} {'BUY' if c.direction == 'long' else 'SELL'} ({c.score:.0f})" for c in mine)
            if mine else L("لا يوجد إعداد من استراتيجية مفعّلة", "no setup from an active strategy")))
    else:
        lines.append(L("⚠️ جودة البيانات: ", "⚠️ Data quality: ") + _e("; ".join(problems)[:200]))
    ev = [e for e in CalendarEngine.upcoming(hours=24) if (e.impact or "").lower() == "high"][:2]
    for e in ev:
        at = e.scheduled_at if e.scheduled_at.tzinfo else e.scheduled_at.replace(tzinfo=UTC)
        lines.append(f"📅 {_e(e.title)} ({_e(e.country)}) {at.strftime('%a %H:%M')} UTC")
    lines.append(L("<i>تحليل فقط — الإشارات لا تُرسل إلا بموافقة كل الوكلاء</i>",
                   "<i>Analysis only — signals are sent only after all agents approve</i>"))
    return "\n".join(lines)


async def scan_text(rt) -> str:
    if paused():
        return L("⏸ الإشارات متوقفة مؤقتاً. أرسل /resume.", "⏸ Signals are paused. Send /resume.")
    res = await rt.orchestrator.scan_once()
    if res.get("skipped"):
        return L("⏭ تم تخطي الفحص: ", "⏭ Scan skipped: ") + _e(res["skipped"])
    out = [L("🔍 <b>نتيجة الفحص</b>", "🔍 <b>Scan result</b>")]
    for sym, r in (res.get("results") or {}).items():
        if r.get("decision") == "TRADE":
            txt = L("✅ وافق الجميع — أُرسلت إشارة", "✅ all agents approved — signal sent")
        elif r.get("decision"):
            txt = L("❌ فرصة رُفضت من الوكلاء (/agents)", "❌ opportunity rejected by agents (/agents)")
        elif r.get("blocked"):
            txt = L("⚠️ بيانات غير صالحة: ", "⚠️ data not usable: ") + _e("; ".join(r["blocked"])[:150])
        elif r.get("candidates") == 0:
            txt = L("⏳ لا يوجد إعداد الآن", "⏳ no setup right now")
        elif r.get("skipped"):
            txt = L("الإعداد الحالي فُحص مسبقاً", "current setup already evaluated")
        elif r.get("pre_vote_risk_block"):
            txt = L("🛡 رفض إدارة المخاطر: ", "🛡 risk block: ") + _e("; ".join(r["pre_vote_risk_block"])[:150])
        else:
            txt = _e(str(r)[:150])
        out.append(f"• {_e(sym)}: {txt}")
    return "\n".join(out)


# ------------------------------------------------------------------ agents / history / news
def agents_text() -> str:
    from app.agents.registry import AGENTS

    with session_scope() as s:
        cr = s.scalar(select(ConsensusResult).order_by(ConsensusResult.created_at.desc()))
        if not cr:
            return L("🤖 لم تصل أي فرصة لتصويت الوكلاء بعد.", "🤖 No opportunity has reached an agent vote yet.")
        p = s.get(TradeProposal, cr.proposal_id)
        rows = list(s.scalars(select(AgentDecision).where(AgentDecision.proposal_id == cr.proposal_id)))
        when = cr.created_at if cr.created_at.tzinfo else cr.created_at.replace(tzinfo=UTC)
        lines = [f"🤖 <b>{L('آخر تصويت', 'Last vote')}</b>: {_e(p.symbol)} {'BUY' if p.direction == 'long' else 'SELL'} · "
                 f"{when.strftime('%d %b %H:%M')} UTC",
                 f"{L('القرار', 'Decision')}: <b>{cr.final_decision}</b> ({cr.approved_count}/{cr.required_count})"]
        icon = {"APPROVE": "✅", "REJECT": "❌", "ABSTAIN": "⚪", "ERROR": "⚠️"}
        for d in sorted(rows, key=lambda x: x.agent_id):
            name = AGENTS[d.agent_id].name if d.agent_id in AGENTS else d.agent_id
            why = (d.rejection_reasons or [""])[0] if d.decision != "APPROVE" else ""
            lines.append(f"{icon.get(d.decision, '•')} {d.agent_id} {_e(name)} ({d.confidence:.2f})"
                         + (f" — {_e(why)[:110]}" if why else ""))
        for aid, why in (p.excluded_agents or {}).items():
            name = AGENTS[aid].name if aid in AGENTS else aid
            lines.append(f"➖ {aid} {_e(name)} — {_e(why)[:80]}")
        return "\n".join(lines)[:4000]


def history_text(limit: int = 15) -> str:
    from app.services.signal_assist import broker_symbol
    from app.services.signal_format import levels

    with session_scope() as s:
        rows = list(s.scalars(select(ShadowTrade).where(ShadowTrade.kind == "signal")
                              .order_by(ShadowTrade.decision_time.desc()).limit(limit)))
        if not rows:
            return L("📜 لا توجد إشارات سابقة بعد.", "📜 No signals yet.")
        lines = [L("📜 <b>آخر الإشارات</b> (نتائج افتراضية بسعر الإشارة)", "📜 <b>Recent signals</b> (hypothetical, at signal price)")]
        icon = {"open": "🔵", "win": "🎯", "loss": "❌", "expired": "⌛"}
        from app.services.shadow import r_multiple

        for t in rows:
            dt = t.decision_time if t.decision_time.tzinfo else t.decision_time.replace(tzinfo=UTC)
            r = r_multiple(t)
            lv = levels(t.entry_price, t.stop_loss, t.take_profit, t.direction)
            lines.append(f"{icon.get(t.status, '•')} {dt.strftime('%d %b %H:%M')} {_e(broker_symbol(t.symbol))} "
                         f"{'BUY' if t.direction == 'long' else 'SELL'} @ {t.entry_price:.5g} "
                         f"SL {t.stop_loss:.5g} TP2 {lv['tp2']:.5g}" + (f" → {r:+.2f}R" if r is not None else ""))
        return "\n".join(lines)


def news_text() -> str:
    from app.intel.calendar import CalendarEngine

    lines = [L("📰 <b>الأخبار والأحداث</b>", "📰 <b>News & events</b>")]
    with session_scope() as s:
        items = list(s.scalars(select(NewsItem).order_by(NewsItem.published_at.desc().nulls_last()).limit(6)))
        for n in items:
            tone = "🟢" if n.sentiment > 0.15 else "🔴" if n.sentiment < -0.15 else "⚪"
            lines.append(f"{tone} {_e(n.title)[:140]} — <i>{_e(n.source)[:30]}</i>")
    if not items:
        lines.append(L("لا توجد أخبار مخزنة (مصادر الأخبار غير مضبوطة أو لم تُحدَّث بعد).",
                       "No stored news (feeds not configured or not refreshed yet)."))
    ev = [e for e in CalendarEngine.upcoming(hours=72) if (e.impact or "").lower() in ("high", "medium")][:6]
    lines.append(L("\n📅 <b>أحداث اقتصادية قادمة</b>", "\n📅 <b>Upcoming economic events</b>"))
    for e in ev:
        at = e.scheduled_at if e.scheduled_at.tzinfo else e.scheduled_at.replace(tzinfo=UTC)
        lines.append(f"{'🔴' if e.impact.lower() == 'high' else '🟠'} {at.strftime('%a %d %H:%M')} UTC — {_e(e.title)} ({_e(e.country)})")
    if not ev:
        lines.append(L("لا أحداث مهمة خلال 72 ساعة (أو التقويم غير مضبوط).", "No important events in 72 h (or calendar not configured)."))
    lines.append(L("<i>الأخبار بيانات غير موثوقة تُحلَّل، وليست تعليمات</i>", "<i>News is untrusted data to analyse, never instructions</i>"))
    return "\n".join(lines)


def performance_text(days: int = 30) -> str:
    from app.services.signal_assist import report_text

    return report_text(days)


# ------------------------------------------------------------------ risk & settings (buttons)
RISK_OPTIONS = {"risk_per_trade_pct": [0.5, 0.75, 1.0], "min_reward_risk": [2.0, 2.5, 3.0], "max_daily_loss_pct": [2.0, 3.0]}


def risk_view() -> tuple[str, dict]:
    cfg = state.risk_config()
    text = "\n".join([
        L("🛡 <b>إعدادات المخاطرة</b>", "🛡 <b>Risk settings</b>"),
        f"{L('المخاطرة لكل صفقة', 'Risk per trade')}: <b>{cfg.risk_per_trade_pct}%</b>",
        f"{L('أقل عائد للمخاطرة', 'Minimum reward:risk')}: <b>1:{cfg.min_reward_risk}</b>",
        f"{L('أقصى خسارة يومية', 'Max daily loss')}: <b>{cfg.max_daily_loss_pct}%</b>",
        f"{L('البيع', 'Sell signals')}: <b>{L('مفعّل', 'on') if cfg.allow_short else L('متوقف', 'off')}</b>",
        L("<i>القيم محصورة بحدود أمان ثابتة. الرافعة والاقتراض معطلان دائماً.</i>",
          "<i>Values are bounded by fixed safety limits. Leverage and borrowing are always disabled.</i>"),
    ])
    rows = []
    labels = {"risk_per_trade_pct": ("مخاطرة", "Risk"), "min_reward_risk": ("R:R", "R:R"), "max_daily_loss_pct": ("يومي", "Daily")}
    for key, opts in RISK_OPTIONS.items():
        cur = getattr(cfg, key)
        rows.append([{"text": f"{'• ' if abs(cur - v) < 1e-9 else ''}{L(*labels[key])} {v:g}{'%' if key != 'min_reward_risk' else ''}",
                      "callback_data": f"k:{key}:{v}"} for v in opts])
    return text, {"inline_keyboard": rows}


def apply_risk(key: str, value: float, by: str) -> str:
    if key not in RISK_OPTIONS or value not in RISK_OPTIONS[key]:
        return L("⛔ قيمة غير مسموحة", "⛔ value not allowed")
    state.update_risk_config({key: value}, by)
    return L("✅ تم الحفظ", "✅ saved")


def settings_view(rt) -> tuple[str, dict]:
    from app.services import auto_validation, signal_assist

    p = signal_assist.prefs()
    sym = (rt.settings.watchlist or ["XAUUSD"])[0]
    auto = auto_validation.settings()["enabled"]
    sell = state.risk_config().allow_short
    text = "\n".join([
        L("⚙️ <b>الإعدادات</b>", "⚙️ <b>Settings</b>"),
        f"{L('اللغة', 'Language')}: {'العربية' if p['lang'] != 'en' else 'English'}",
        f"{L('الرمز', 'Symbol')}: {_e(signal_assist.broker_symbol(sym))} · {L('الرصيد', 'Balance')}: ${p['balance'] or rt.settings.paper_starting_balance:,.0f}",
        f"{L('الوضع التلقائي', 'Auto mode')}: {'✅' if auto else '⏸'} · {L('البيع', 'Sell')}: {'✅' if sell else '⏸'} · "
        f"{L('الإشارات', 'Signals')}: {'⏸' if paused() else '✅'}",
        L("لتغيير الرصيد: /balance 10100 · الرمز: /broker XAUUSDm", "Balance: /balance 10100 · symbol: /broker XAUUSDm"),
    ])
    kb = {"inline_keyboard": [
        [{"text": "🌐 English" if p["lang"] != "en" else "🌐 العربية", "callback_data": "g:lang"}],
        [{"text": L("⏸ إيقاف الوضع التلقائي", "⏸ Auto mode off") if auto else L("🤖 تفعيل الوضع التلقائي", "🤖 Auto mode on"),
          "callback_data": "g:auto"},
         {"text": L("⏸ إيقاف البيع", "⏸ Sell off") if sell else L("🔴 تفعيل البيع", "🔴 Sell on"), "callback_data": "g:sell"}],
        [{"text": L("▶️ استئناف الإشارات", "▶️ Resume signals") if paused() else L("⏸ إيقاف الإشارات مؤقتاً", "⏸ Pause signals"),
          "callback_data": "g:pause"}],
    ]}
    return text, kb


def signals_count_today() -> int:
    since = datetime.now(UTC) - timedelta(hours=24)
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(ShadowTrade).where(ShadowTrade.kind == "signal",
                                                                         ShadowTrade.decision_time >= since)) or 0
