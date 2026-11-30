"""Learning & Optimization (Agent 20).

Generates evidence-based recommendations. It NEVER modifies production strategies,
risk limits or voting rules. Every recommendation must pass five gates:
backtest -> out-of-sample -> walk-forward -> paper trading -> explicit human approval.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import select

from app.db import session_scope
from app.models import AgentDecision, LearningRecommendation, Position, ShadowTrade, Strategy, StrategyVersion
from app.services.shadow import agent_effectiveness

GATES = ["backtest", "out_of_sample", "walk_forward", "paper_trading", "human_approval"]


def performance_report() -> dict:
    with session_scope() as s:
        closed = list(s.scalars(select(Position).where(Position.status == "closed", Position.realized_pnl.is_not(None))))
        shadow = list(s.scalars(select(ShadowTrade).where(ShadowTrade.status != "open", ShadowTrade.kind == "rejected")))
        decisions = list(s.scalars(select(AgentDecision)))
    pnl = np.array([p.realized_pnl for p in closed]) if closed else np.array([])
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    by_strategy = defaultdict(list)
    for p in closed:
        by_strategy[p.strategy].append(p.realized_pnl)
    agent_stats = defaultdict(lambda: {"APPROVE": 0, "REJECT": 0, "ABSTAIN": 0, "ERROR": 0, "NOT_APPLICABLE": 0})
    conf_bins = defaultdict(lambda: [0, 0])  # bin -> [approvals on executed trades, wins]
    outcome_by_proposal = {p.proposal_id: (p.realized_pnl or 0) > 0 for p in closed}
    for d in decisions:
        agent_stats[d.agent_id][d.decision] += 1
        if d.decision == "APPROVE" and d.proposal_id in outcome_by_proposal:
            b = min(9, int(d.confidence * 10))
            conf_bins[b][0] += 1
            conf_bins[b][1] += outcome_by_proposal[d.proposal_id]
    rets = pnl
    sharpe = float(rets.mean() / rets.std() * math.sqrt(len(rets))) if len(rets) > 1 and rets.std() > 0 else None
    down = rets[rets < 0]
    sortino = float(rets.mean() / math.sqrt((down ** 2).mean()) * math.sqrt(len(rets))) if len(down) else None
    cum = np.cumsum(pnl) if len(pnl) else np.array([0.0])
    mdd = float((np.maximum.accumulate(cum) - cum).max()) if len(cum) else 0.0
    return {
        "paper": {"closed_trades": len(closed), "win_rate": round(len(wins) / len(closed) * 100, 2) if closed else None,
                  "total_pnl": round(float(pnl.sum()), 6) if closed else 0.0,
                  "profit_factor": round(float(wins.sum() / -losses.sum()), 4) if len(losses) and losses.sum() < 0 else None,
                  "expected_value": round(float(pnl.mean()), 6) if closed else None,
                  "max_drawdown_abs": round(mdd, 6), "sharpe_per_trade_scaled": sharpe, "sortino_per_trade_scaled": sortino,
                  "fees": round(sum(p.fees for p in closed), 6),
                  "by_strategy": {k: {"trades": len(v), "pnl": round(sum(v), 6)} for k, v in by_strategy.items()}},
        "shadow_hypothetical": {"resolved": len(shadow), "wins": sum(1 for t in shadow if t.status == "win"),
                                "losses": sum(1 for t in shadow if t.status == "loss"),
                                "hypothetical_pnl": round(sum(t.hypothetical_pnl or 0 for t in shadow), 6),
                                "label": "HYPOTHETICAL - rejected trades were never executed"},
        "agent_decisions": dict(agent_stats),
        "agent_effectiveness": agent_effectiveness(),
        "confidence_calibration": {f"{b / 10:.1f}-{(b + 1) / 10:.1f}": {"n": n, "win_rate": round(w / n, 3) if n else None}
                                   for b, (n, w) in sorted(conf_bins.items())},
        "sample_size_warning": len(closed) < 30,
    }


def generate_recommendations(min_samples: int = 20) -> list[int]:
    """Rule-based, evidence-backed suggestions. Creates records only; changes nothing."""
    created = []
    eff = agent_effectiveness()
    with session_scope() as s:
        existing = {(r.target, r.title) for r in s.scalars(select(LearningRecommendation).where(
            LearningRecommendation.status.in_(["proposed", "validating", "awaiting_approval"])))}
        for aid, st in eff.items():
            n = st["rejections_resolved"]
            if n >= min_samples and st["rejection_precision"] is not None and st["rejection_precision"] < 0.35:
                title = f"Review agent {aid} rejection thresholds"
                if (aid, title) in existing:
                    continue
                rec = LearningRecommendation(
                    title=title, target=f"agent:{aid}",
                    description=(f"Over {n} resolved shadow trades, only {st['rejection_precision']:.0%} of agent {aid}'s "
                                 f"rejections avoided a loss (hypothetical missed P&L {st['pnl_missed']:.2f}). "
                                 "Investigate whether its thresholds are too strict. Sample may be small."),
                    proposed_change={"type": "investigate_thresholds", "agent_id": aid},
                    evidence=st, validation={g: "pending" for g in GATES})
                s.add(rec)
                s.flush()
                created.append(rec.id)
        perf = performance_report()["paper"]["by_strategy"]
        for key, v in perf.items():
            if v["trades"] >= min_samples and v["pnl"] < 0:
                title = f"Re-validate strategy {key}"
                if (key, title) in existing:
                    continue
                rec = LearningRecommendation(
                    title=title, target=f"strategy:{key}",
                    description=f"Strategy {key} has negative paper P&L over {v['trades']} trades. Re-run validation; "
                                "consider retiring the current version.",
                    proposed_change={"type": "revalidate", "strategy": key}, evidence=v,
                    validation={g: "pending" for g in GATES})
                s.add(rec)
                s.flush()
                created.append(rec.id)
    return created


def set_gate(rec_id: int, gate: str, result: str, evidence: dict | None = None) -> LearningRecommendation:
    if gate not in GATES or gate == "human_approval":
        raise ValueError("invalid gate (human approval uses approve())")
    with session_scope() as s:
        rec = s.get(LearningRecommendation, rec_id)
        if rec is None:
            raise ValueError("not found")
        v = dict(rec.validation)
        v[gate] = result
        rec.validation = v
        rec.evidence = {**rec.evidence, f"gate_{gate}": evidence or {}}
        auto_gates = GATES[:-1]
        rec.status = "awaiting_approval" if all(v.get(g) == "passed" for g in auto_gates) else "validating"
        return rec


def approve(rec_id: int, user_id: str) -> LearningRecommendation:
    with session_scope() as s:
        rec = s.get(LearningRecommendation, rec_id)
        if rec is None:
            raise ValueError("not found")
        missing = [g for g in GATES[:-1] if rec.validation.get(g) != "passed"]
        if missing:
            raise PermissionError(f"cannot approve: gates not passed: {missing}")
        rec.validation = {**rec.validation, "human_approval": "passed"}
        rec.status, rec.decided_by, rec.decided_at = "approved", user_id, datetime.now(UTC)
        return rec


# ---------------------------------------------------------------------- strategy versions
def record_validation(strategy_key: str, params: dict, report: dict, user_id: str | None) -> dict:
    """Store a validation run as a new strategy version (status: validated_pending_approval or failed)."""
    with session_scope() as s:
        strat = s.scalar(select(Strategy).where(Strategy.key == strategy_key))
        last = s.scalar(select(StrategyVersion).where(StrategyVersion.strategy_id == strat.id)
                        .order_by(StrategyVersion.version.desc()))
        version = (last.version + 1) if last else 1
        passed = report["validation"]["passed"]
        sv = StrategyVersion(strategy_id=strat.id, version=version, params=params,
                             validation={"checks": report["validation"]["checks"], "data_source": report["validation"]["data_source"],
                                         "metrics": report["metrics"], "out_of_sample": report["out_of_sample"],
                                         "walk_forward": {k: v for k, v in report["walk_forward"].items() if k != "rows"}},
                             status="awaiting_approval" if passed else "failed",
                             notes=f"validation run by {user_id or 'system'}")
        s.add(sv)
        s.flush()
        return {"strategy": strategy_key, "version": version, "status": sv.status}


def activate_version(strategy_key: str, version: int, user_id: str) -> dict:
    """Human approval step: activate a version that passed validation."""
    with session_scope() as s:
        strat = s.scalar(select(Strategy).where(Strategy.key == strategy_key))
        sv = s.scalar(select(StrategyVersion).where(StrategyVersion.strategy_id == strat.id, StrategyVersion.version == version))
        if not sv or sv.status not in ("awaiting_approval", "retired", "active"):
            raise PermissionError("version has not passed validation")
        for other in s.scalars(select(StrategyVersion).where(StrategyVersion.strategy_id == strat.id, StrategyVersion.status == "active")):
            other.status = "retired"
        sv.status, sv.approved_by, sv.approved_at = "active", user_id, datetime.now(UTC)
        strat.current_version, strat.status = version, "validated"
        return {"strategy": strategy_key, "active_version": version}


def rollback(strategy_key: str, user_id: str) -> dict:
    with session_scope() as s:
        strat = s.scalar(select(Strategy).where(Strategy.key == strategy_key))
        prev = s.scalar(select(StrategyVersion).where(StrategyVersion.strategy_id == strat.id, StrategyVersion.status == "retired")
                        .order_by(StrategyVersion.approved_at.desc()))
    if not prev:
        raise ValueError("no previous approved version to roll back to")
    return activate_version(strategy_key, prev.version, user_id)


def strategy_status() -> dict:
    """Map strategy key -> {status, params, metrics, data_source} for the active version."""
    out = {}
    with session_scope() as s:
        for strat in s.scalars(select(Strategy)):
            sv = s.scalar(select(StrategyVersion).where(StrategyVersion.strategy_id == strat.id, StrategyVersion.status == "active"))
            if strat.status == "validated" and sv:
                out[strat.key] = {"status": "validated", "version": sv.version, "params": sv.params,
                                  "metrics": sv.validation.get("metrics", {}), "data_source": sv.validation.get("data_source")}
            else:
                out[strat.key] = {"status": strat.status if strat.status != "validated" else "experimental"}
    return out
