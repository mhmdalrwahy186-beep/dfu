"""Telegram message formatting (HTML parse mode, all dynamic text escaped).

Times are shown in Oman time (Asia/Muscat, GST = UTC+4).
"""
from __future__ import annotations

import html

from app.core.timeutils import fmt_muscat, parse_iso

STATUS_LABEL = {
    "ready": "Waiting for Entry", "active": "Active", "tp1_reached": "TP1 reached", "tp2_reached": "TP2 reached",
    "tp3_reached": "TP3 reached", "stop_loss_reached": "Stop Loss reached", "expired": "Expired",
    "cancelled": "Cancelled", "invalidated": "Invalidated", "watching": "Watching",
    "waiting_confirmation": "Waiting for confirmation",
}
SESSION_LABEL = {"asian": "Asian", "london": "London", "new_york": "New York", "overlap": "London–New York overlap",
                 "off_hours": "Off-hours"}


def e(x) -> str:
    return html.escape(str(x), quote=False)


def _p(x: float | None) -> str:
    return "-" if x is None else f"{x:.2f}"


def signal_message(s: dict, base_url: str, paper: bool = False) -> str:
    tag = "🧪 <b>PAPER / TEST</b>\n" if paper else ""
    lo, hi = s["entry_zone"]
    reason = s["technical_explanation"][0] if s.get("technical_explanation") else ""
    lines = [
        f"{tag}<b>GOLD AI SCALPER</b>",
        "",
        f"<b>XAUUSD — {e(s['direction'])}</b>",
        "",
        f"Entry Zone: {_p(lo)}–{_p(hi)}",
        f"Stop Loss: {_p(s['stop_loss'])}",
        f"TP1: {_p(s['tp1'])}",
        f"TP2: {_p(s['tp2'])}",
        f"TP3: {_p(s['tp3'])}",
        f"R:R (net of costs): {s['rr_net'][0]:.2f} / {s['rr_net'][1]:.2f} / {s['rr_net'][2]:.2f}",
        "",
        f"Setup Score: {s['score']:.0f}/100 <i>(quality rating, not a win probability)</i>",
        f"Session: {e(SESSION_LABEL.get(s.get('session'), s.get('session')))}",
        f"Strategy: {e(s.get('strategy_label', s.get('strategy')))}",
        f"News Risk: {e(str(s.get('news_risk', 'unknown')).title())}",
        f"Spread: {_p(s.get('spread_at_creation'))}",
        f"Status: {e(STATUS_LABEL.get(s['status'], s['status']))}",
        f"Valid until: {e(fmt_muscat(parse_iso(s['expires_at']), '%H:%M'))}",
        "",
        f"Reason: {e(reason)}",
        f"Risk: {s['recommended_risk']['risk_per_trade_pct']}% per trade suggested",
        "",
        f'<a href="{e(base_url.rstrip("/"))}/signals/{e(s["id"])}">Signal details</a> · ID <code>{e(s["id"])}</code>',
        "<i>Analysis only — not financial advice. No outcome is guaranteed. Trades are never executed by this system.</i>",
    ]
    return "\n".join(lines)


def update_message(s: dict, event: str, note: str, price: float | None, paper: bool = False) -> str:
    icons = {"activated": "✅", "tp1": "🎯", "tp2": "🎯", "tp3": "🏆", "stop_loss": "🛑", "expired": "⌛",
             "invalidated": "⚠️", "cancelled": "✖️", "approaching": "👀", "time_exit": "⏱", "market_close": "🔔",
             "confirmed": "☑️"}
    tag = "🧪 PAPER · " if paper else ""
    head = f"{icons.get(event, 'ℹ️')} {tag}<b>XAUUSD {e(s['direction'])}</b> · <code>{e(s['id'])}</code>"
    body = [head, e(note)]
    if price is not None:
        body.append(f"Price: {price:.2f}")
    if event in ("tp3", "stop_loss", "time_exit", "market_close") and s.get("fill_price") is not None:
        body.append(f"Result: {s.get('realized_r', 0):+.2f}R (net of estimated costs)")
    if event == "tp1":
        body.append("Suggestion: consider moving the stop to break-even. (Not executed.)")
    return "\n".join(body)


def news_message(item: dict) -> str:
    return (f"📰 <b>{e(item.get('impact', '').upper())} impact</b> · {e(item.get('source_name'))}"
            f"{' ✔︎ verified' if item.get('verified') else ' (unverified)'}\n"
            f"{e(item.get('title'))}\nGold read: {e(item.get('sentiment'))}\n"
            f'<a href="{e(item.get("url"))}">Original source</a>')


def event_line(ev: dict) -> str:
    t = fmt_muscat(parse_iso(ev.get("scheduled_at")), "%a %H:%M")
    vals = " · ".join(f"{k}: {e(ev[k])}" for k in ("actual", "forecast", "previous") if ev.get(k))
    return f"• {e(t)} {e(ev.get('country'))} <b>{e(ev.get('name'))}</b> [{e(ev.get('impact'))}] {vals}"


def report_message(r: dict) -> str:
    m = r.get("metrics", {})
    lines = [f"📊 <b>{e(r['kind'].title())} report</b> ({e(r['period_label'])})",
             f"Signals: {r['counts']['total']} · wins {r['counts']['wins']} · losses {r['counts']['losses']} · "
             f"expired {r['counts']['expired']} · cancelled {r['counts']['cancelled']}"]
    if m.get("trades"):
        pf = m.get("profit_factor")
        lines += [f"Win rate: {100 * m['win_rate']:.1f}% · PF: {pf if pf is not None else '-'} · "
                  f"Expectancy: {m['expectancy_r']:+.2f}R · Max DD: {m['max_drawdown_pct']:.2f}%"]
    else:
        lines.append("No filled signals in this period.")
    if r.get("best_strategy"):
        lines.append(f"Best strategy: {e(r['best_strategy'])} · Worst: {e(r.get('worst_strategy'))}")
    lines.append(f"Data availability: {r.get('data_availability', '-')}")
    lines.append("<i>Engine signal statistics (paper/live as labelled). Past results do not guarantee future results.</i>")
    return "\n".join(lines)
