"""Feature engineering for the meta-model (filters/re-ranks rule-based setups).

Every feature is computed from information available at the candidate's
creation time (closed bars, current quote, scheduled news) — no leakage.
"""
from __future__ import annotations

import math

from app.market_hours import kill_zone, session_label

FEATURES = [
    "score_total", "f_market_direction", "f_market_structure", "f_liquidity", "f_entry_zone", "f_momentum",
    "f_news_sentiment", "f_cross_market", "f_risk_reward", "rr_net_tp1", "rr_net_tp2", "risk_atr", "spread_atr",
    "atr_m5", "atr_h1_ratio", "adx_m15", "rsi_m5", "is_buy", "confirmed", "bias_aligned", "hour_sin", "hour_cos",
    "sess_asian", "sess_london", "sess_new_york", "sess_overlap", "in_kill_zone", "strat_sweep", "strat_ote",
    "strat_breakout", "strat_meanrev", "zone_width_atr", "pd_position",
]


def features_from_candidate(c, ma, ctx) -> dict:
    s, p, sc = c.setup, c.plan, c.score
    comps = {x.name: x.fraction for x in sc.components} if sc else {}
    m5, h1, m15 = ma.get("M5"), ma.get("H1"), ma.get("M15")
    atr5 = m5.atr if m5 else float("nan")
    t = ctx.now
    hour = t.hour + t.minute / 60
    sess = session_label(t)
    want = "bullish" if s.direction.value == "BUY" else "bearish"
    pd_pos = (ma.ict.get("premium_discount") or {}).get("position")
    f = {
        "score_total": sc.total if sc else 0.0,
        **{f"f_{k}": comps.get(k, 0.0) for k in ("market_direction", "market_structure", "liquidity", "entry_zone",
                                                 "momentum", "news_sentiment", "cross_market", "risk_reward")},
        "rr_net_tp1": p.rr_net[0] if p else 0.0, "rr_net_tp2": p.rr_net[1] if p else 0.0,
        "risk_atr": (p.risk_points / atr5) if p and atr5 else 0.0,
        "spread_atr": ((ctx.spread or 0) / atr5) if atr5 else 0.0,
        "atr_m5": atr5,
        "atr_h1_ratio": (h1.atr / atr5) if h1 and atr5 else 0.0,
        "adx_m15": (m15.last("adx") or 0.0) if m15 else 0.0,
        "rsi_m5": (m5.last("rsi") or 50.0) if m5 else 50.0,
        "is_buy": 1.0 if s.direction.value == "BUY" else 0.0,
        "confirmed": 1.0 if s.confirmed else 0.0,
        "bias_aligned": 1.0 if ma.bias == want else (0.5 if ma.bias == "neutral" else 0.0),
        "hour_sin": math.sin(2 * math.pi * hour / 24), "hour_cos": math.cos(2 * math.pi * hour / 24),
        "sess_asian": float(sess == "asian"), "sess_london": float(sess == "london"),
        "sess_new_york": float(sess == "new_york"), "sess_overlap": float(sess == "overlap"),
        "in_kill_zone": float(kill_zone(t) is not None),
        "strat_sweep": float(s.strategy == "liquidity_sweep_reversal"), "strat_ote": float(s.strategy == "trend_pullback_ote"),
        "strat_breakout": float(s.strategy == "breakout_retest"), "strat_meanrev": float(s.strategy == "mean_reversion"),
        "zone_width_atr": ((s.entry_high - s.entry_low) / atr5) if atr5 else 0.0,
        "pd_position": pd_pos if pd_pos is not None else 0.5,
    }
    return {k: (0.0 if (v is None or (isinstance(v, float) and math.isnan(v))) else float(v)) for k, v in f.items()}
