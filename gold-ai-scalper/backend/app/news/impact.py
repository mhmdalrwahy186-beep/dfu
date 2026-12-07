"""Historical news impact analysis: how did gold actually move after news?

For each stored item with a verified publication time, measures the M5
close-to-close move over the next 15 and 60 minutes and aggregates by
category, sentiment label and event key. "Direction agreement" = share of
bullish/bearish items followed by a move in the predicted direction.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd

from app.core.timeutils import parse_iso


def news_impact(items: list[dict], m5: pd.DataFrame, horizons: tuple[int, ...] = (15, 60)) -> dict:
    if m5.empty or not items:
        return {"groups": [], "n": 0}
    closes = m5["close"]
    idx = closes.index
    rows = []
    for it in items:
        t = parse_iso(it.get("published_at"))
        if t is None or not it.get("publish_time_verified", True):
            continue
        pos = idx.searchsorted(pd.Timestamp(t))
        if pos >= len(idx) or pos == 0:
            continue
        base = float(closes.iloc[pos - 1])
        rec = {"category": it.get("category", "other"), "sentiment": it.get("sentiment", "neutral"),
               "impact": it.get("impact", "low")}
        for h in horizons:
            j = idx.searchsorted(pd.Timestamp(t) + pd.Timedelta(minutes=h))
            if j >= len(idx):
                break
            rec[f"move_{h}"] = float(closes.iloc[j]) - base
        if f"move_{horizons[-1]}" in rec:
            rows.append(rec)
    groups = defaultdict(list)
    for r in rows:
        groups[("category", r["category"])].append(r)
        groups[("sentiment", r["sentiment"])].append(r)
        groups[("impact", r["impact"])].append(r)
    out = []
    for (kind, name), rs in groups.items():
        g = {"group": kind, "name": name, "n": len(rs)}
        for h in horizons:
            mv = np.array([r[f"move_{h}"] for r in rs])
            g[f"mean_abs_move_{h}"] = round(float(np.abs(mv).mean()), 3)
            g[f"mean_move_{h}"] = round(float(mv.mean()), 3)
        if kind == "sentiment" and name in ("bullish", "bearish"):
            sgn = 1 if name == "bullish" else -1
            mv = np.array([r[f"move_{horizons[-1]}"] for r in rs])
            g["direction_agreement"] = round(float((np.sign(mv) == sgn).mean()), 3)
        out.append(g)
    return {"groups": sorted(out, key=lambda g: (g["group"], -g["n"])), "n": len(rows)}
