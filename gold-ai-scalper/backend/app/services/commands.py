"""Telegram command implementations. None of them can place or manage trades."""
from __future__ import annotations

from datetime import timedelta

from app.core.timeutils import fmt_muscat, parse_iso, utcnow
from app.news.events import upcoming
from app.telegram import formatter as fmt

HELP = ("<b>GOLD AI SCALPER</b> — XAUUSD scalping signals (analysis only, never executes trades)\n\n"
        "/status – system & data status\n/gold – live price, spread, session\n/signals – latest signals\n"
        "/active – open signals\n/news – high-impact gold news\n/calendar – upcoming events\n"
        "/performance – signal statistics (30 days)\n/report – latest daily report\n"
        "Admin: /settings · /pause · /resume")


async def run_command(c, cmd: str, args: list[str], user_id: int, admin: bool) -> str:
    e = fmt.e
    ts = c.settings_store.get()
    if cmd in ("/start", "/help"):
        return HELP
    if cmd == "/status":
        q = c.data.quality
        lines = [f"<b>Status</b> · mode {e(c.settings.app_mode)}{' · PAPER' if not c.notifier.production else ''}",
                 f"Market: {'open' if q.market_open else 'closed'} · data {e(q.data_class.value)} via {e(q.provider or '-')}",
                 f"Live-signal eligible: {'yes' if q.live_ok else 'no'}"]
        if q.reasons:
            lines.append("Reasons: " + e("; ".join(q.reasons[:4])))
        lines.append(f"Kill switch: {'ON' if ts.kill_switch else 'off'} · paused: {'yes' if ts.signals_paused else 'no'}")
        if c.monitor.last_analysis:
            lines.append(f"Last analysis: {e(fmt_muscat(c.monitor.last_analysis, '%H:%M:%S'))}")
        return "\n".join(lines)
    if cmd == "/gold":
        t = c.data.last_good_tick
        if t is None:
            return "No valid price available right now."
        q = c.data.quality
        lbl = {"live": "LIVE", "delayed": "DELAYED (reference only)"}.get(t.data_class.value, t.data_class.value.upper())
        bias = (c.latest_analysis or {}).get("bias", "-")
        from app.market_hours import session_label

        return (f"<b>XAUUSD</b> [{e(lbl)}]\nBid {t.bid:.2f} · Ask {t.ask:.2f} · Spread {t.spread:.2f}\n"
                f"Session: {e(session_label(utcnow()))} · HTF bias: {e(bias)}\n"
                f"Quote time: {e(fmt_muscat(t.time, '%H:%M:%S'))} (age {q.tick_age_seconds}s)")
    if cmd == "/signals":
        sigs, _ = c.repo.list(limit=5)
        if not sigs:
            return "No signals yet."
        return "<b>Latest signals</b>\n" + "\n".join(
            f"• <code>{e(s['id'])}</code> {e(s['direction'])} {s['entry']:.2f} · {s['score']:.0f}/100 · "
            f"{e(fmt.STATUS_LABEL.get(s['status'], s['status']))}" for s in sigs)
    if cmd == "/active":
        sigs = c.repo.open_signals()
        if not sigs:
            return "No open signals."
        return "<b>Open signals</b>\n" + "\n".join(
            f"• <code>{e(s['id'])}</code> {e(s['direction'])} zone {s['entry_zone'][0]:.2f}-{s['entry_zone'][1]:.2f} "
            f"SL {s['stop_loss']:.2f} TP1 {s['tp1']:.2f} · {e(fmt.STATUS_LABEL.get(s['status'], s['status']))}" for s in sigs)
    if cmd == "/news":
        items, _ = c.news.list_items(limit=5, filters={"impact": "high"})
        if not items:
            return "No high-impact gold news stored in the last period."
        return "<b>High-impact news</b>\n" + "\n\n".join(fmt.news_message(i) for i in items)
    if cmd == "/calendar":
        evs = upcoming(c.news.events(), utcnow(), hours=72, min_impact="medium")
        if not evs:
            ok = c.news.calendar_ok(utcnow(), ts.news)
            return "No medium/high-impact events in the next 72h." if ok else "⚠️ Calendar data unavailable — signals are blocked."
        return "<b>Upcoming events (Oman time)</b>\n" + "\n".join(fmt.event_line(ev.to_dict()) for ev in evs[:12])
    if cmd == "/performance":
        from app.backtest.metrics import compute_metrics

        sigs, _ = c.repo.list(limit=500, start=utcnow() - timedelta(days=30))
        filled = [s for s in sigs if s.get("fill_price") is not None and s.get("closed_at")]
        if not filled:
            return f"{len(sigs)} signals in 30 days, none closed after a fill yet."
        m = compute_metrics(filled, c.settings.paper_initial_balance, ts.risk.risk_per_trade_pct)
        return (f"<b>30-day signal performance</b> ({'paper' if not c.notifier.production else 'live signals'})\n"
                f"Trades {m['trades']} · win rate {100 * m['win_rate']:.1f}% · PF {m.get('profit_factor') or '-'}\n"
                f"Expectancy {m['expectancy_r']:+.2f}R · max DD {m['max_drawdown_pct']:.2f}%\n"
                "<i>Past results do not guarantee future results.</i>")
    if cmd == "/report":
        reps = c.reports.list("daily", limit=1)
        return fmt.report_message(reps[0]) if reps else "No report generated yet."
    if cmd == "/settings":
        r, th = ts.risk, ts.thresholds
        return (f"<b>Settings</b>\nPublish ≥ {th.strong:.0f} · watch ≥ {th.watch:.0f}\n"
                f"Risk/trade {r.risk_per_trade_pct}% · max daily {r.max_daily_risk_pct}% · max signals/day {r.max_signals_per_day}\n"
                f"Max spread {r.max_spread_points} · SL {r.min_sl_points}-{r.max_sl_points}\n"
                f"Sessions: " + ", ".join(k for k, v in ts.sessions.model_dump().items() if v is True) +
                f"\nML model in use: {'yes' if ts.ml.use_model else 'no (rule-based)'}")
    if cmd == "/pause":
        c.settings_store.patch({"signals_paused": True}, f"telegram:{user_id}")
        c.events.audit(f"telegram:{user_id}", "signals_paused")
        return "⏸ New signal generation paused. Open signals keep being tracked. /resume to continue."
    if cmd == "/resume":
        c.settings_store.patch({"signals_paused": False}, f"telegram:{user_id}")
        c.events.audit(f"telegram:{user_id}", "signals_resumed")
        msg = "▶️ Signal generation resumed."
        if ts.kill_switch:
            msg += " Note: the emergency kill switch is still ON (dashboard Admin page)."
        return msg
    return "Unknown command."
