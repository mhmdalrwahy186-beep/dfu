"""Deterministic market regime classification (shared by agents and backtests)."""
from __future__ import annotations

import numpy as np

from app import indicators as ind


def classify(candles) -> dict:
    if len(candles) < 210:
        return {"regime": "undetermined", "reason": f"need >=210 candles, have {len(candles)}"}
    a = ind.arrays(candles)
    h, low, c = a["high"], a["low"], a["close"]
    adx, pdi, mdi = ind.adx(h, low, c)
    atr = ind.atr(h, low, c)
    atr_pct = atr / c * 100
    hist = atr_pct[-200:]
    hist = hist[~np.isnan(hist)]
    pctile = float((hist < atr_pct[-1]).mean() * 100) if len(hist) else 50.0
    e50, e200 = ind.ema(c, 50), ind.ema(c, 200)
    slope50 = (e50[-1] / e50[-11] - 1) * 100
    last_range = (h[-1] - low[-1]) / atr[-2] if atr[-2] > 0 else 0
    a_last = float(adx[-1])
    if pctile >= 97 or last_range > 4:
        regime = "abnormal"
    elif a_last >= 25 and e50[-1] > e200[-1] and slope50 > 0 and pdi[-1] > mdi[-1]:
        regime = "strong_bull"
    elif a_last >= 25 and e50[-1] < e200[-1] and slope50 < 0 and mdi[-1] > pdi[-1]:
        regime = "strong_bear"
    elif a_last >= 18 and c[-1] > e200[-1] and slope50 > 0:
        regime = "weak_bull"
    elif a_last >= 18 and c[-1] < e200[-1] and slope50 < 0:
        regime = "weak_bear"
    elif pctile >= 85:
        regime = "high_volatility"
    elif pctile <= 20:
        regime = "low_volatility"
    else:
        regime = "sideways"
    direction = "long" if regime in ("strong_bull", "weak_bull") else "short" if regime in ("strong_bear", "weak_bear") else "neutral"
    return {"regime": regime, "direction": direction, "adx": round(a_last, 2), "atr_percentile": round(pctile, 1),
            "ema50_slope_pct": round(float(slope50), 3), "last_range_atr": round(float(last_range), 2)}
