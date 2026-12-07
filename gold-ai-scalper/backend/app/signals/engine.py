"""Signal engine: gates -> strategies -> risk plan -> score -> decision.

The engine is a pure function of its inputs so the *same code* runs live, in
paper trading and in backtests (no separate "backtest-only" logic).
Signals are only produced when every mandatory data-quality and risk gate
passes. Otherwise the decision is WAIT (a setup is forming) or NO_TRADE.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from app.analysis.mtf import MarketAnalysis
from app.core.timeutils import ensure_utc, iso
from app.core.trading_settings import TradingSettings
from app.domain import DataClass, Decision, Direction, SignalStatus
from app.market_hours import GoldMarketHours, kill_zone, session_label
from app.signals.risk import TradePlan, build_plan, position_size
from app.signals.scoring import CrossView, NewsView, ScoreResult, score_setup
from app.strategies.base import Setup
from app.strategies.modules import STRATEGIES

SESSION_SETTING = {"asian": "asian", "london": "london", "new_york": "new_york", "overlap": "overlap"}


@dataclass
class Gate:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class EngineContext:
    now: datetime
    bid: float | None
    ask: float | None
    data_class: DataClass
    data_ok: bool
    data_reasons: list[str]
    hours: GoldMarketHours
    news_for: Callable[[Direction], NewsView]
    cross_for: Callable[[Direction], CrossView]
    blackout: tuple[bool, str]  # (active, reason)
    calendar_ok: bool
    signals_today: int = 0
    risk_used_pct_today: float = 0.0
    consecutive_losses: int = 0
    last_loss_at: datetime | None = None
    open_signals: int = 0
    recent_signals: list[dict] = field(default_factory=list)  # for duplicate prevention
    model_predict: Callable[[dict], float | None] | None = None
    origin: str = "engine"  # engine | backtest | paper
    provider: str | None = None
    account_balance: float = 10000.0

    @property
    def spread(self) -> float | None:
        if self.bid is None or self.ask is None:
            return None
        return self.ask - self.bid

    @property
    def mid(self) -> float | None:
        if self.bid is None or self.ask is None:
            return None
        return (self.bid + self.ask) / 2


@dataclass
class Candidate:
    setup: Setup
    plan: TradePlan | None
    score: ScoreResult | None
    rejected: str | None = None
    ml_probability: float | None = None

    def to_dict(self) -> dict:
        return {"setup": self.setup.to_dict(), "plan": self.plan.to_dict() if self.plan else None,
                "score": self.score.to_dict() if self.score else None, "rejected": self.rejected,
                "ml_probability": self.ml_probability}


@dataclass
class EngineResult:
    decision: Decision
    signal: dict | None
    gates: list[Gate]
    candidates: list[Candidate]
    reasons: list[str]
    watch: Candidate | None = None

    def to_dict(self) -> dict:
        return {"decision": self.decision.value, "signal": self.signal,
                "gates": [g.__dict__ for g in self.gates],
                "candidates": [c.to_dict() for c in self.candidates], "reasons": self.reasons,
                "watch": self.watch.to_dict() if self.watch else None}


def new_signal_id(now: datetime) -> str:
    return f"GAS-{ensure_utc(now).strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2).upper()}"


class SignalEngine:
    def __init__(self, strategies: dict | None = None):
        self.strategies = strategies or STRATEGIES

    # ------------------------------------------------------------ gates
    def pre_gates(self, ma: MarketAnalysis | None, ctx: EngineContext, ts: TradingSettings) -> list[Gate]:
        rs = ts.risk
        g: list[Gate] = []
        g.append(Gate("kill_switch", not ts.kill_switch, ts.kill_switch_reason or ""))
        g.append(Gate("signals_not_paused", not ts.signals_paused))
        live_needed = ctx.origin == "engine"
        if live_needed:
            g.append(Gate("live_data", ctx.data_ok and ctx.data_class == DataClass.LIVE,
                          "; ".join(ctx.data_reasons) or ctx.data_class.value))
        else:
            g.append(Gate("historical_data", ctx.bid is not None, ctx.origin))
        open_now = ctx.hours.is_open(ctx.now)
        g.append(Gate("market_open", open_now))
        if open_now:
            since_open = (ctx.now - ctx.hours.last_open(ctx.now)).total_seconds()
            to_close = (ctx.hours.next_close(ctx.now) - ctx.now).total_seconds()
            g.append(Gate("after_open_buffer", since_open >= rs.min_seconds_after_open, f"{since_open/60:.0f} min since open"))
            g.append(Gate("before_close_buffer", to_close >= rs.min_seconds_before_close, f"{to_close/60:.0f} min to close"))
        sess = session_label(ctx.now)
        enabled = ts.sessions.allow_outside_sessions if sess == "off_hours" else getattr(ts.sessions, SESSION_SETTING[sess])
        g.append(Gate("session_enabled", bool(enabled), sess))
        m5 = ma.get("M5") if ma else None
        g.append(Gate("analysis_ready", m5 is not None and ma is not None and ma.get("H1") is not None,
                      "insufficient multi-timeframe history" if m5 is None else ""))
        if m5 is not None and ctx.spread is not None:
            atr5 = m5.atr
            g.append(Gate("spread", ctx.spread <= rs.max_spread_points and ctx.spread <= rs.max_spread_atr_fraction * atr5,
                          f"spread {ctx.spread:.2f} (max {min(rs.max_spread_points, rs.max_spread_atr_fraction * atr5):.2f})"))
            g.append(Gate("volatility_not_excessive", atr5 <= rs.max_atr_m5_points, f"ATR(M5) {atr5:.2f}"))
            g.append(Gate("liquidity_not_too_low", atr5 >= rs.min_atr_m5_points, f"ATR(M5) {atr5:.2f}"))
        g.append(Gate("news_blackout", not ctx.blackout[0], ctx.blackout[1]))
        if ts.news.require_calendar:
            g.append(Gate("calendar_available", ctx.calendar_ok, "economic calendar data required"))
        g.append(Gate("daily_signal_limit", ctx.signals_today < rs.max_signals_per_day,
                      f"{ctx.signals_today}/{rs.max_signals_per_day}"))
        g.append(Gate("daily_risk_budget", ctx.risk_used_pct_today + rs.risk_per_trade_pct <= rs.max_daily_risk_pct + 1e-9,
                      f"{ctx.risk_used_pct_today:.2f}% used of {rs.max_daily_risk_pct}%"))
        cooldown_ok = True
        if ctx.consecutive_losses >= rs.consecutive_loss_cooldown and ctx.last_loss_at is not None:
            cooldown_ok = ctx.now - ensure_utc(ctx.last_loss_at) >= timedelta(minutes=rs.cooldown_minutes)
        g.append(Gate("loss_cooldown", cooldown_ok, f"{ctx.consecutive_losses} consecutive losses"))
        g.append(Gate("max_open_signals", ctx.open_signals < rs.max_open_signals, f"{ctx.open_signals} open"))
        return g

    def is_duplicate(self, setup: Setup, plan: TradePlan, ctx: EngineContext, ts: TradingSettings, atr5: float) -> bool:
        window = timedelta(minutes=ts.risk.duplicate_window_minutes)
        for s in ctx.recent_signals:
            created = s.get("created_at")
            if created is None:
                continue
            t = ensure_utc(datetime.fromisoformat(created)) if isinstance(created, str) else ensure_utc(created)
            if ctx.now - t > window:
                continue
            if s.get("direction") != setup.direction.value:
                continue
            if s.get("setup_key") == setup.key or abs(float(s.get("entry", 0)) - plan.entry) <= ts.risk.duplicate_price_atr * atr5:
                return True
        return False

    # --------------------------------------------------------- evaluate
    def evaluate(self, ma: MarketAnalysis | None, ctx: EngineContext, ts: TradingSettings) -> EngineResult:
        gates = self.pre_gates(ma, ctx, ts)
        failed = [g for g in gates if not g.passed]
        candidates: list[Candidate] = []
        if ma is None or ma.get("M5") is None or ctx.bid is None:
            return EngineResult(Decision.NO_TRADE, None, gates, [], [f"{g.name}: {g.detail}" for g in failed] or ["no analysis"])
        atr5 = ma.get("M5").atr
        spread = ctx.spread or 0.0
        for name, strat in self.strategies.items():
            cfg = getattr(ts.strategies, name, None)
            if cfg is None or not cfg.enabled:
                continue
            try:
                setups = strat.evaluate(ma, cfg.params)
            except Exception as e:  # a buggy strategy must not stop the others
                setups = []
                candidates.append(Candidate(Setup(name, Direction.BUY, 0, 0, 0, 0, 0, 0, ma.as_of), None, None,
                                            rejected=f"strategy error: {e.__class__.__name__}"))
            for s in setups:
                plan, why = build_plan(s, spread, atr5, ts.risk)
                if plan is None:
                    candidates.append(Candidate(s, None, None, rejected=why))
                    continue
                # never publish a level the market has already passed
                if s.direction is Direction.BUY and ctx.bid <= plan.stop_loss:
                    candidates.append(Candidate(s, plan, None, rejected="price already at/below stop"))
                    continue
                if s.direction is Direction.SELL and ctx.ask is not None and ctx.ask >= plan.stop_loss:
                    candidates.append(Candidate(s, plan, None, rejected="price already at/above stop"))
                    continue
                if s.direction is Direction.BUY and ctx.bid >= plan.tp1:
                    candidates.append(Candidate(s, plan, None, rejected="price already beyond TP1"))
                    continue
                if s.direction is Direction.SELL and ctx.bid <= plan.tp1:
                    candidates.append(Candidate(s, plan, None, rejected="price already beyond TP1"))
                    continue
                sc = score_setup(s, plan, ma, ctx.news_for(s.direction), ctx.cross_for(s.direction), ts.scoring,
                                 ts.thresholds)
                cand = Candidate(s, plan, sc)
                if ts.ml.use_model and ctx.model_predict is not None:
                    from app.ml.features import features_from_candidate

                    p = ctx.model_predict(features_from_candidate(cand, ma, ctx))
                    cand.ml_probability = p
                if self.is_duplicate(s, plan, ctx, ts, atr5):
                    cand.rejected = "duplicate of a recent signal"
                candidates.append(cand)

        viable = [c for c in candidates if c.rejected is None and c.score is not None]

        def final_score(c: Candidate) -> float:
            base = c.score.total
            if ts.ml.use_model and c.ml_probability is not None and ts.ml.model_score_weight > 0:
                base = (1 - ts.ml.model_score_weight) * base + ts.ml.model_score_weight * 100 * c.ml_probability
            return base

        viable.sort(key=final_score, reverse=True)
        best = viable[0] if viable else None
        reasons = [f"{g.name}: {g.detail}".strip(": ") for g in failed]
        if best is None:
            return EngineResult(Decision.NO_TRADE, None, gates, candidates, reasons or ["no qualifying setup"])
        fscore = final_score(best)
        if ts.ml.use_model and best.ml_probability is not None and best.ml_probability < ts.ml.min_probability:
            best.rejected = f"model probability {best.ml_probability:.2f} below {ts.ml.min_probability}"
            return EngineResult(Decision.WAIT, None, gates, candidates, reasons + [best.rejected], watch=best)
        if fscore < ts.thresholds.watch:
            return EngineResult(Decision.NO_TRADE, None, gates, candidates,
                                reasons + [f"best setup score {fscore:.0f} < {ts.thresholds.watch:.0f}"])
        if fscore < ts.thresholds.strong:
            return EngineResult(Decision.WAIT, None, gates, candidates,
                                reasons + [f"setup forming: score {fscore:.0f}, waiting for confirmation"], watch=best)
        if failed:
            # a strong setup exists but a mandatory gate failed -> do not publish
            return EngineResult(Decision.NO_TRADE, None, gates, candidates, reasons, watch=best)
        signal = self.build_signal(best, fscore, ma, ctx, ts)
        return EngineResult(Decision(best.setup.direction.value), signal, gates, candidates, [])

    # ------------------------------------------------------------ build
    def build_signal(self, c: Candidate, score: float, ma: MarketAnalysis, ctx: EngineContext,
                     ts: TradingSettings) -> dict:
        s, p, sc = c.setup, c.plan, c.score
        assert p is not None and sc is not None
        now = ensure_utc(ctx.now)
        news = ctx.news_for(s.direction)
        from app.ml.features import features_from_candidate

        sizing = position_size(ctx.account_balance, ts.risk.risk_per_trade_pct, p.entry, p.stop_loss, ts.risk, p.spread)
        sess = session_label(now)
        strategy_label = getattr(self.strategies.get(s.strategy), "label", s.strategy)
        return {
            "id": new_signal_id(now),
            "symbol": "XAUUSD",
            "direction": s.direction.value,
            "entry": p.entry,
            "entry_zone": [p.entry_low, p.entry_high],
            "stop_loss": p.stop_loss,
            "initial_stop_loss": p.stop_loss,
            "tp1": p.tp1, "tp2": p.tp2, "tp3": p.tp3,
            "risk_points": p.risk_points,
            "rr": list(p.rr), "rr_net": list(p.rr_net),
            "score": round(score, 1),
            "rule_score": sc.total,
            "classification": sc.classification,
            "score_breakdown": sc.to_dict(),
            "ml_probability": c.ml_probability,
            "created_at": iso(now),
            "expires_at": iso(now + timedelta(minutes=ts.risk.signal_ttl_minutes)),
            "max_close_at": iso(now + timedelta(minutes=ts.risk.signal_ttl_minutes + ts.risk.max_trade_minutes)),
            "spread_at_creation": p.spread,
            "session": sess,
            "kill_zone": kill_zone(now),
            "market_direction": ma.bias,
            "strategy": s.strategy,
            "strategy_label": strategy_label,
            "setup_key": s.key,
            "confirmed": s.confirmed,
            "technical_explanation": s.reasons,
            "news_explanation": news.summary,
            "news_risk": news.risk_level,
            "invalidation_conditions": s.invalidation_conditions + [
                f"not reached entry by expiry ({ts.risk.signal_ttl_minutes} min)",
                "kill switch, data outage or news blackout before entry"],
            "recommended_risk": {"risk_per_trade_pct": ts.risk.risk_per_trade_pct, "sizing_example": sizing,
                                 "balance_example": ctx.account_balance},
            "costs": {"spread": p.spread, "slippage_each_way": p.slippage, "commission_per_oz": p.commission_per_oz,
                      "total_points": p.cost_points},
            "plan_notes": p.notes,
            "tags": s.tags,
            "status": SignalStatus.READY.value,
            "data_class": ctx.data_class.value,
            "provider": ctx.provider,
            "origin": ctx.origin,
            "price_at_creation": {"bid": ctx.bid, "ask": ctx.ask},
            "tp_hits": 0,
            "realized_r": 0.0,
            "remaining_weight": 1.0,
            "fill_price": None,
            "activated_at": None,
            "closed_at": None,
            "close_reason": None,
            "disclaimer": "Signal for analysis only. Not financial advice. No outcome is guaranteed.",
            "features": features_from_candidate(c, ma, ctx),  # point-in-time features for ML / drift monitoring
        }
