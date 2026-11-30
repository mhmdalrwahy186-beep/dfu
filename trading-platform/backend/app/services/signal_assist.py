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
    return {"balance": None, "broker_symbols": {}, **state.get_state(PREFS, {})}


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
    for price, label, col in ((info["take_profit"], "TP", "#16c784"), (info["entry"], "ENTRY", "#f5b301"),
                              (info["stop_loss"], "SL", "#ea3943")):
        ax.axhline(price, color=col, linewidth=1.1, linestyle="--", alpha=0.9)
        ax.text(n + 11.3, price, f"{label} {price:.5g}", color=col, va="center", ha="right", fontsize=9, fontweight="bold",
                bbox={"facecolor": bg, "edgecolor": col, "boxstyle": "round,pad=0.25", "linewidth": 0.8})
    lo = min(min(c.low for c in cs), info["stop_loss"], info["take_profit"])
    hi = max(max(c.high for c in cs), info["stop_loss"], info["take_profit"])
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


async def management_alerts(rt) -> list[str]:
    """Check open signals and send break-even / news alerts. Returns the alert keys sent (for tests/logs)."""
    sent: list[str] = []
    rows = open_signals()
    if not rows:
        return sent
    done = _alerted()
    from app.intel.calendar import CalendarEngine

    now = datetime.now(UTC)
    events = [e for e in CalendarEngine.upcoming(hours=1, now=now) if (e.impact or "").lower() == "high"]
    for t in rows:
        side = "شراء BUY" if t.direction == "long" else "بيع SELL"
        bsym = broker_symbol(t.symbol)
        # break-even suggestion at +1R
        if f"be:{t.id}" not in done:
            try:
                ticker = await rt.market.provider.get_ticker(t.symbol)
                r = r_now(t, ticker.last)
            except Exception:  # noqa: BLE001 - no price, no alert (never guess)
                r = None
            if r is not None and r >= 1.0:
                await rt.notifier.notify(
                    "take_profit", f"{t.symbol}: +1R - consider moving SL to entry",
                    f"Price {ticker.last:.5g}, entry {t.entry_price:.5g}.",
                    telegram_text=(f"📈 <b>{bsym}</b> {side}: الصفقة وصلت <b>+{r:.1f}R</b>\n"
                                   f"السعر الحالي <code>{ticker.last:.5g}</code>\n"
                                   f"💡 اقتراح: حرّك وقف الخسارة إلى سعر الدخول <code>{t.entry_price:.5g}</code> "
                                   f"(تعادل) لتحمي الصفقة من الخسارة.\n<i>اقتراح إدارة صفقة، ليس نصيحة مالية</i>"))
                _mark(f"be:{t.id}")
                sent.append(f"be:{t.id}")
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
    from app.services.shadow import track_record

    tr = track_record(limit=1000)
    since = datetime.now(UTC) - timedelta(days=days)
    recent = [i for i in tr["items"] if datetime.fromisoformat(i["sent_at"]).replace(tzinfo=UTC) >= since
              and i["status"] in ("win", "loss", "expired")]
    rs = [i["r"] for i in recent if i["r"] is not None]
    wins = sum(1 for i in recent if (i["r"] or 0) > 0)
    lines = [f"📊 <b>تقرير الإشارات — آخر {days} يوم</b> (افتراضي)",
             f"المنتهية: {len(recent)} · ✅ {wins} · ❌ {len(recent) - wins}",
             f"نسبة النجاح: {round(wins / len(recent) * 100) if recent else 0}% · المجموع: {sum(rs):+.2f}R",
             f"المفتوحة الآن: {tr['open']}",
             f"منذ البداية: {tr['resolved']} منتهية · {tr['total_r']:+.2f}R"]
    for i in recent[:8]:
        icon = "🎯" if i["status"] == "win" else ("❌" if i["status"] == "loss" else "⌛")
        lines.append(f"{icon} {i['symbol']} {'BUY' if i['direction'] == 'long' else 'SELL'} "
                     f"{(i['r'] or 0):+.2f}R · {i['sent_at'][:10]}")
    lines.append("<i>R = مضاعف المخاطرة: +2R تعني ربح ضعف المبلغ المخاطَر به. النتائج السابقة لا تضمن المستقبل.</i>")
    return "\n".join(lines)
