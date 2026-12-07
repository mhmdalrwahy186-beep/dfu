"""Multi-timeframe analysis snapshot.

Roles: H4 overall direction, H1 main bias, M30 intermediate trend, M15 market
structure, M5 primary setups, M3 short-term momentum, M1 entry confirmation.
Only closed bars are passed in (see :func:`app.data.resample.build_timeframes`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from app.analysis import classical, ict, smc
from app.analysis.indicators import compute_all, volume_profile
from app.analysis.structure import StructureState, analyze_structure, dealing_range, ema_trend, premium_discount
from app.domain import Zone

ROLES = {"H4": "direction", "H1": "bias", "M30": "intermediate", "M15": "structure", "M5": "setup",
         "M3": "momentum", "M1": "confirmation"}
FULL_SMC = {"M15", "M5", "M1"}
STRUCT_PARAMS = {"H4": (2, 2), "H1": (3, 3), "M30": (3, 3), "M15": (3, 3), "M5": (3, 3), "M3": (2, 2), "M1": (2, 2)}


@dataclass
class TFAnalysis:
    tf: str
    df: pd.DataFrame
    ind: pd.DataFrame
    state: StructureState
    atr: float
    trend: str
    ema_trend: str
    fvgs: list[Zone] = field(default_factory=list)
    order_blocks: list[Zone] = field(default_factory=list)
    sd_zones: list[Zone] = field(default_factory=list)
    liquidity: list[smc.LiquidityLevel] = field(default_factory=list)
    dealing_range: tuple[float, float] | None = None
    sr: list[dict] = field(default_factory=list)
    patterns: list[dict] = field(default_factory=list)
    chart_patterns: list[dict] = field(default_factory=list)
    range: dict = field(default_factory=dict)
    trendlines: dict = field(default_factory=dict)

    def last(self, col: str) -> float | None:
        if col not in self.ind or self.ind.empty:
            return None
        v = self.ind[col].iloc[-1]
        return None if pd.isna(v) else float(v)

    def prev(self, col: str, k: int = 1) -> float | None:
        if col not in self.ind or len(self.ind) <= k:
            return None
        v = self.ind[col].iloc[-1 - k]
        return None if pd.isna(v) else float(v)

    @property
    def close(self) -> float:
        return float(self.df["close"].iloc[-1])

    def to_dict(self, zones: bool = True) -> dict:
        ev = self.state.events[-6:]
        d = {
            "timeframe": self.tf, "role": ROLES.get(self.tf), "bars": len(self.df),
            "last_bar": self.df.index[-1].isoformat() if len(self.df) else None,
            "close": self.close if len(self.df) else None, "atr": self.atr,
            "structure_trend": self.trend, "ema_trend": self.ema_trend,
            "indicators": {k: self.last(k) for k in ("ema9", "ema20", "ema50", "ema100", "ema200", "rsi", "macd_hist",
                                                       "adx", "plus_di", "minus_di", "stoch_k", "stoch_d", "bb_upper",
                                                       "bb_lower", "vwap", "dc_upper", "dc_lower", "roc")},
            "events": [{"time": e.time.isoformat(), "kind": e.kind, "direction": e.direction, "level": e.level,
                        "displacement": e.displacement} for e in ev],
            "dealing_range": list(self.dealing_range) if self.dealing_range else None,
            "patterns": self.patterns, "chart_patterns": self.chart_patterns, "range": self.range,
            "trendlines": self.trendlines,
        }
        if zones:
            d["fvgs"] = [z.to_dict() for z in self.fvgs if not z.mitigated][-6:]
            d["order_blocks"] = [z.to_dict() for z in self.order_blocks][-6:]
            d["supply_demand"] = [z.to_dict() for z in self.sd_zones if not z.mitigated][-6:]
            d["liquidity"] = [lv.to_dict() for lv in self.liquidity if not lv.swept][-10:]
            d["support_resistance"] = self.sr
        return d


def analyze_tf(tf: str, df: pd.DataFrame) -> TFAnalysis | None:
    if df is None or len(df) < 30:
        return None
    ind = compute_all(df)
    left, right = STRUCT_PARAMS.get(tf, (3, 3))
    state = analyze_structure(df, left, right)
    atr_v = float(ind["atr"].iloc[-1]) if not pd.isna(ind["atr"].iloc[-1]) else float((df["high"] - df["low"]).tail(14).mean())
    ema200_prev = ind["ema200"].iloc[-6] if len(ind) > 6 else None
    et = ema_trend(float(df["close"].iloc[-1]), ind["ema50"].iloc[-1], ind["ema200"].iloc[-1], ema200_prev)
    a = TFAnalysis(tf, df, ind, state, atr_v, state.trend, et)
    a.dealing_range = dealing_range(state, df)
    if tf in FULL_SMC or tf in ("H1",):
        a.fvgs = smc.find_fvgs(df, ind["atr"], tf)
        a.order_blocks = smc.find_order_blocks(df, state, tf)
        a.liquidity = smc.liquidity_levels(df, state, atr_v, a.dealing_range)
        a.sd_zones = classical.supply_demand(df, ind["atr"], tf)
        a.sr = classical.support_resistance(state, atr_v, a.close)
        a.chart_patterns = classical.double_top_bottom(state, atr_v)
        a.range = classical.range_state(df, ind["atr"])
        a.trendlines = classical.trendlines(state, len(df))
    a.patterns = classical.candle_patterns(df, atr_v)
    return a


def combine_trend(structure: str, ema: str) -> str:
    if structure == ema:
        return structure
    if structure == "neutral":
        return ema
    if ema == "neutral":
        return structure
    return "neutral"  # conflict


@dataclass
class MarketAnalysis:
    as_of: datetime
    tfs: dict[str, TFAnalysis]
    bias: str
    bias_detail: dict
    ict: dict
    price: float | None = None

    def get(self, tf: str) -> TFAnalysis | None:
        return self.tfs.get(tf)

    def momentum_score(self, direction: str) -> tuple[float, dict]:
        """One composite momentum confirmation in [0,1].

        RSI, MACD histogram slope, Stochastic RSI and ROC are correlated, so
        they are averaged into ONE component rather than counted separately."""
        m5, m3 = self.get("M5"), self.get("M3") or self.get("M5")
        if m5 is None:
            return 0.0, {}
        sgn = 1 if direction == "bullish" else -1
        parts = {}
        r = m5.last("rsi")
        if r is not None:
            # favour room to move: 45-65 for longs (not overbought), mirrored for shorts
            x = r if sgn > 0 else 100 - r
            parts["rsi"] = 1.0 if 45 <= x <= 65 else 0.6 if 38 <= x < 45 or 65 < x <= 72 else 0.2
        h0, h1 = m5.last("macd_hist"), m5.prev("macd_hist")
        if h0 is not None and h1 is not None:
            parts["macd"] = 1.0 if sgn * (h0 - h1) > 0 and sgn * h0 > 0 else 0.6 if sgn * (h0 - h1) > 0 else 0.15
        k, d = m5.last("stoch_k"), m5.last("stoch_d")
        if k is not None and d is not None:
            parts["stoch_rsi"] = 1.0 if sgn * (k - d) > 0 and (k < 80 if sgn > 0 else k > 20) else 0.3
        rc = m3.last("roc") if m3 else None
        if rc is not None:
            parts["roc_m3"] = 1.0 if sgn * rc > 0 else 0.25
        if not parts:
            return 0.0, {}
        return float(np.mean(list(parts.values()))), parts

    def to_dict(self) -> dict:
        return {
            "as_of": self.as_of.isoformat(), "price": self.price, "bias": self.bias, "bias_detail": self.bias_detail,
            "ict": self.ict,
            "timeframes": {tf: a.to_dict(zones=tf in FULL_SMC or tf == "H1") for tf, a in self.tfs.items()},
            "volume_profile": volume_profile(self.tfs["M5"].df.tail(288)) if "M5" in self.tfs else None,
        }


def build_analysis(frames: dict[str, pd.DataFrame], as_of: datetime, price: float | None = None) -> MarketAnalysis:
    tfs: dict[str, TFAnalysis] = {}
    for tf, df in frames.items():
        a = analyze_tf(tf, df)
        if a is not None:
            tfs[tf] = a
    h4, h1, m30 = tfs.get("H4"), tfs.get("H1"), tfs.get("M30")
    detail = {}
    votes = []
    for name, a, w in (("H4", h4, 1.0), ("H1", h1, 1.5), ("M30", m30, 0.5)):
        if a is None:
            continue
        t = combine_trend(a.trend, a.ema_trend)
        detail[name] = {"structure": a.trend, "ema": a.ema_trend, "combined": t}
        votes.append(w if t == "bullish" else -w if t == "bearish" else 0.0)
    total = sum(votes)
    bias = "bullish" if total >= 1.5 else "bearish" if total <= -1.5 else "neutral"
    detail["vote"] = total
    m5 = frames.get("M5", pd.DataFrame())
    h1df = frames.get("H1", pd.DataFrame())
    ict_ctx = ict.ict_context(m5, h1df, as_of) if not m5.empty else {}
    if h1 is not None and "pdh" in ict_ctx.get("levels", {}):
        lv = ict_ctx["levels"]
        if "pdc" in lv:
            ict_ctx["pivots"] = classical.pivots(lv["pdh"], lv["pdl"], lv["pdc"])
    if price is not None and "M15" in tfs:
        zone, pos = premium_discount(price, tfs["M15"].dealing_range)
        ict_ctx["premium_discount"] = {"zone": zone, "position": pos}
    return MarketAnalysis(as_of, tfs, bias, detail, ict_ctx, price)
