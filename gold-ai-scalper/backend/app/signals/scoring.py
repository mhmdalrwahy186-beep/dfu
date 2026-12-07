"""Signal quality score (0-100).

The score is a *setup quality* rating from configurable weights. It is NOT a
win probability. A probability is only shown when a separately calibrated and
validated ML model is active, and it is labelled as such.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from app.analysis.mtf import MarketAnalysis, combine_trend
from app.core.trading_settings import ScoringThresholds, ScoringWeights
from app.domain import Direction
from app.signals.risk import TradePlan
from app.strategies.base import Setup, clamp01


@dataclass
class ComponentScore:
    name: str
    fraction: float  # 0..1
    weight: float
    points: float
    detail: str
    available: bool = True


@dataclass
class ScoreResult:
    total: float
    components: list[ComponentScore]
    classification: str  # very_strong / strong / watch / reject
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"total": round(self.total, 1), "classification": self.classification,
                "components": [c.__dict__ for c in self.components], "notes": self.notes}


@dataclass
class NewsView:
    """News context for one direction, produced by the news engine."""

    fraction: float  # 0..1 support for the direction
    risk_level: str  # low / medium / high
    summary: str
    available: bool = True


@dataclass
class CrossView:
    fraction: float
    summary: str
    available: bool = True


def direction_fraction(ma: MarketAnalysis, d: Direction) -> tuple[float, str]:
    want = "bullish" if d is Direction.BUY else "bearish"
    against = "bearish" if want == "bullish" else "bullish"
    parts = []
    trends = {}
    for tf in ("H4", "H1"):
        a = ma.get(tf)
        trends[tf] = combine_trend(a.trend, a.ema_trend) if a else "neutral"
    agree = sum(1 for t in trends.values() if t == want)
    oppose = sum(1 for t in trends.values() if t == against)
    if agree == 2:
        f = 1.0
    elif agree == 1 and oppose == 0:
        f = 0.65
    elif agree == 0 and oppose == 0:
        f = 0.35
    elif agree == 1 and oppose == 1:
        f = 0.2
    else:
        f = 0.0
    parts = [f"{tf} {t}" for tf, t in trends.items()]
    return f, ", ".join(parts)


def rr_fraction(plan: TradePlan) -> float:
    r = plan.rr_net[1]  # net R to TP2
    if r >= 3.0:
        return 1.0
    if r >= 2.0:
        return 0.7 + 0.3 * (r - 2.0)
    if r >= 1.5:
        return 0.4 + 0.6 * (r - 1.5)
    return clamp01(r / 1.5 * 0.4)


def classify(total: float, th: ScoringThresholds) -> str:
    if total >= th.very_strong:
        return "very_strong"
    if total >= th.strong:
        return "strong"
    if total >= th.watch:
        return "watch"
    return "reject"


def score_setup(setup: Setup, plan: TradePlan, ma: MarketAnalysis, news: NewsView, cross: CrossView,
                weights: ScoringWeights, th: ScoringThresholds) -> ScoreResult:
    w = weights.model_dump()
    comps: list[ComponentScore] = []

    def add(name: str, frac: float, detail: str, available: bool = True):
        if not available:
            frac = th.unavailable_fraction
            detail = f"unavailable — {detail}"
        frac = clamp01(frac)
        comps.append(ComponentScore(name, round(frac, 3), w[name], round(frac * w[name], 2), detail, available))

    f, detail = direction_fraction(ma, setup.direction)
    add("market_direction", f, detail)
    add("market_structure", setup.structure_score, "; ".join(setup.reasons[:2]))
    add("liquidity", setup.liquidity_score, setup.meta.get("sweep_kind", "") or "liquidity context")
    add("entry_zone", setup.zone_score, f"{plan.entry_low:.2f}-{plan.entry_high:.2f}")
    mom, parts = ma.momentum_score("bullish" if setup.direction is Direction.BUY else "bearish")
    add("momentum", mom, ", ".join(f"{k}:{v:.2f}" for k, v in parts.items()) or "n/a", available=bool(parts))
    add("news_sentiment", news.fraction, news.summary, news.available)
    add("cross_market", cross.fraction, cross.summary, cross.available)
    add("risk_reward", rr_fraction(plan), f"net R:R TP1 {plan.rr_net[0]} / TP2 {plan.rr_net[1]} / TP3 {plan.rr_net[2]}")
    total = sum(c.points for c in comps)
    notes = []
    if not setup.confirmed:
        notes.append("no M1 confirmation yet")
    return ScoreResult(round(total, 1), comps, classify(total, th), notes)
