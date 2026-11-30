"""Professional signal card (Arabic / English) built only from stored, verified data.

Levels (all derived deterministically from the approved proposal):
* Entry zone  : entry +/- 0.15 R (R = distance entry -> stop-loss)
* TP1         : 1 R   - partial profit / move stop to break-even
* TP2         : the validated take-profit of the strategy (>= minimum reward:risk)
* TP3         : extension at 1.5 x the TP2 distance - NOT part of the backtest validation (labelled so)
* Expiration  : entry is valid for 2 bars of the signal timeframe
The setup quality score is the strategy's deterministic signal score (0-100). It is NOT a probability of profit.
"""
from __future__ import annotations

import html
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import session_scope
from app.models import AgentDecision, TradeProposal, TradingSignal

TIMEFRAME = "H1"
ENTRY_VALID_BARS = 2
TP3_FACTOR = 1.5

# Spec categories -> agents that back them
CATEGORIES = [
    ("market", ["01", "10"]),
    ("technical", ["02"]),
    ("news", ["03", "04", "05", "06", "07", "11", "12"]),
    ("risk", ["15"]),
    ("smc", ["21"]),
    ("history", ["14"]),
    ("conditions", ["09", "13"]),
    ("final", ["16"]),
]

T = {
    "ar": {
        "title": "🚨 <b>إشارة تداول بالذكاء الاصطناعي</b>", "asset": "الأصل", "dir": "الاتجاه", "buy": "شراء 🟢 BUY",
        "sell": "بيع 🔴 SELL", "zone": "منطقة الدخول", "sl": "وقف الخسارة", "tp1": "الهدف 1", "tp2": "الهدف 2",
        "tp3": "الهدف 3", "tp1n": "(1R: جني جزئي + تعادل)", "tp2n": "(الهدف المختبر)", "tp3n": "(امتداد، غير مختبر)",
        "rr": "العائد للمخاطرة", "score": "جودة الإعداد", "score_n": "(تقييم وليس احتمال ربح)", "tf": "الإطار",
        "exp": "صلاحية الدخول حتى", "trend": "اتجاه السوق", "risk": "مستوى المخاطرة", "lots": "اللوت",
        "money": "المخاطرة ~${r:,.2f} · الهدف 2 ~${t:,.2f}", "verify": "<b>تحقق الوكلاء</b>",
        "reason": "<b>سبب الصفقة</b>", "footer": "📲 نفّذها بنفسك إذا قررت · ليست نصيحة مالية ولا ربح مضمون",
        "market": "تحليل السوق", "technical": "التحليل الفني", "news": "الأخبار والمشاعر", "risk_c": "إدارة المخاطر",
        "smc": "تحليل الأموال الذكية", "history": "التحليل التاريخي", "conditions": "ظروف السوق", "final": "القرار النهائي",
        "na": "غير مفعّل", "low": "منخفض", "medium": "متوسط", "high": "مرتفع",
    },
    "en": {
        "title": "🚨 <b>AI TRADING SIGNAL</b>", "asset": "Asset", "dir": "Direction", "buy": "BUY 🟢", "sell": "SELL 🔴",
        "zone": "Entry Zone", "sl": "Stop Loss", "tp1": "Take Profit 1", "tp2": "Take Profit 2", "tp3": "Take Profit 3",
        "tp1n": "(1R: partial + break-even)", "tp2n": "(validated target)", "tp3n": "(extension, not validated)",
        "rr": "Risk-to-Reward", "score": "Setup Quality Score", "score_n": "(a score, not a win probability)",
        "tf": "Timeframe", "exp": "Signal Expiration", "trend": "Market Trend", "risk": "Risk Level", "lots": "Lots",
        "money": "Risk ~${r:,.2f} · TP2 ~${t:,.2f}", "verify": "<b>AGENT VERIFICATION</b>", "reason": "<b>Trade Reason</b>",
        "footer": "📲 Place it yourself if you decide · not financial advice, no profit guaranteed",
        "market": "Market Analysis", "technical": "Technical Analysis", "news": "News & Sentiment", "risk_c": "Risk Management",
        "smc": "Smart Money Analysis", "history": "Historical Analysis", "conditions": "Market Conditions",
        "final": "Final Decision", "na": "not configured", "low": "Low", "medium": "Medium", "high": "High",
    },
}
TREND = {"strong_bull": ("صاعد قوي", "Strong uptrend"), "weak_bull": ("صاعد", "Uptrend"),
         "strong_bear": ("هابط قوي", "Strong downtrend"), "weak_bear": ("هابط", "Downtrend"),
         "sideways": ("عرضي", "Sideways"), "high_volatility": ("تذبذب عالٍ", "High volatility"),
         "low_volatility": ("هادئ", "Low volatility")}


def _e(x) -> str:
    return html.escape(str(x))


def levels(entry: float, sl: float, tp: float, direction: str) -> dict:
    d = 1 if direction == "long" else -1
    r = abs(entry - sl)
    return {"entry": entry, "zone_low": entry - 0.15 * r, "zone_high": entry + 0.15 * r, "stop_loss": sl,
            "tp1": entry + d * r, "tp2": tp, "tp3": entry + d * TP3_FACTOR * abs(tp - entry), "r": r,
            "limit": entry + d * 0.25 * r}


def risk_level(entry: float, sl: float, regime: str | None) -> str:
    pct = abs(entry - sl) / entry * 100 if entry else 0
    if regime == "high_volatility" or pct > 1.5:
        return "high"
    return "low" if pct < 0.5 else "medium"


def regime_key(raw) -> str | None:
    txt = str(raw or "")
    return next((k for k in TREND if k in txt), None)


def build(proposal_id: str, size: str, broker_symbol: str) -> dict:
    """Collect everything for the card from the database (proposal, agent decisions, strategy signal score)."""
    from app import strategies as st

    with session_scope() as s:
        p = s.get(TradeProposal, proposal_id)
        decisions = {d.agent_id: d for d in s.scalars(select(AgentDecision).where(AgentDecision.proposal_id == proposal_id))}
        sig = s.scalar(select(TradingSignal).where(TradingSignal.symbol == p.symbol, TradingSignal.strategy == p.strategy,
                                                   TradingSignal.direction == p.direction).order_by(TradingSignal.id.desc()))
        required = set(p.required_agents or [])
        checks = []
        for key, ids in CATEGORIES:
            mine = [i for i in ids if i in required]
            if not mine:
                checks.append((key, "na"))
            else:
                ok = all(decisions.get(i) is not None and decisions[i].decision == "APPROVE" for i in mine)
                checks.append((key, "ok" if ok else "no"))
        reason = []
        tech = decisions.get("02")
        if tech:
            reason += [e for e in tech.evidence if "weighted MTF score" in e or e.startswith("1h:")][:2]
        smc = decisions.get("21")
        if smc:
            reason += [e for e in smc.evidence if "structure" in e or "order block" in e or "FVG" in e][:2]
        regime = regime_key((p.context_summary or {}).get("regime"))
        spec = st.SPECS.get(p.strategy)
        created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=UTC)
        return {
            "proposal_id": p.id, "symbol": p.symbol, "broker_symbol": broker_symbol, "direction": p.direction,
            "levels": levels(p.entry_price, p.stop_loss, p.take_profit, p.direction), "reward_risk": p.reward_risk,
            "max_risk": p.max_risk, "size": size, "score": round(sig.score) if sig else None,
            "strategy": spec.name if spec else p.strategy, "strategy_desc": spec.description if spec else "",
            "regime": regime, "risk_level": risk_level(p.entry_price, p.stop_loss, regime), "checks": checks,
            "reason": reason, "expires": created + timedelta(hours=ENTRY_VALID_BARS), "data_mode": p.data_mode,
        }


def card(sig: dict, lang: str = "ar") -> str:
    t = T["en" if lang == "en" else "ar"]
    lv = sig["levels"]
    buy = sig["direction"] == "long"
    f = lambda x: f"{x:.5g}"  # noqa: E731
    trend = TREND.get(sig["regime"] or "", (None, None))[0 if lang != "en" else 1] or "—"
    lines = [
        t["title"], "",
        f"{t['asset']}: <b>{_e(sig['broker_symbol'])}</b>",
        f"{t['dir']}: <b>{t['buy'] if buy else t['sell']}</b>",
        f"{t['zone']}: <code>{f(min(lv['zone_low'], lv['zone_high']))} – {f(max(lv['zone_low'], lv['zone_high']))}</code>",
        f"{t['sl']}: <code>{f(lv['stop_loss'])}</code>",
        f"{t['tp1']}: <code>{f(lv['tp1'])}</code> {t['tp1n']}",
        f"{t['tp2']}: <code>{f(lv['tp2'])}</code> {t['tp2n']}",
        f"{t['tp3']}: <code>{f(lv['tp3'])}</code> {t['tp3n']}",
        f"{t['rr']}: <b>1:{sig['reward_risk']:.2f}</b>",
        f"{t['lots']}: <code>{_e(sig['size'])}</code>",
    ]
    if sig.get("max_risk"):
        lines.append(t["money"].format(r=sig["max_risk"], t=sig["max_risk"] * (sig["reward_risk"] or 0)))
    if sig.get("score") is not None:
        lines.append(f"{t['score']}: <b>{sig['score']}/100</b> {t['score_n']}")
    lines += [
        f"{t['tf']}: {TIMEFRAME} · {_e(sig['strategy'])}",
        f"{t['exp']}: {sig['expires'].strftime('%H:%M')} UTC",
        f"{t['trend']}: {_e(trend)}",
        f"{t['risk']}: {t[sig['risk_level']]}",
        "", t["verify"],
    ]
    names = {"risk": "risk_c"}
    for key, status in sig["checks"]:
        icon = {"ok": "✅", "no": "❌", "na": "➖"}[status]
        lines.append(f"{icon} {t[names.get(key, key)]}" + (f" ({t['na']})" if status == "na" else ""))
    lines += ["", t["reason"]]
    lines += [f"• {_e(r)[:160]}" for r in sig["reason"]] or [f"• {_e(sig['strategy_desc'])[:200]}"]
    lines += ["", f"<i>{t['footer']}</i>"]
    return "\n".join(lines)


def is_expired(sig_expires: datetime, now: datetime | None = None) -> bool:
    return (now or datetime.now(UTC)) > sig_expires
