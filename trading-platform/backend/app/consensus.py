"""Deterministic Unanimous Consensus Engine.

Pure function, no I/O, no LLM. A trade is allowed ONLY if every rule passes.
There is no majority voting, no override, and no re-asking an agent to reconsider.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.agents.base import AgentReport, Decision, ProposalView

VETO_AGENTS = {"13": "Market Manipulation Detection", "15": "Risk Management", "16": "Critical Review"}


@dataclass
class ConsensusOutcome:
    final_decision: str  # TRADE | NO_TRADE
    required: list[str]
    approved: list[str]
    rejected: list[str]
    other: dict[str, str]  # agent -> ABSTAIN/ERROR/MISSING/EXPIRED/STALE_VERSION/DIRECTION_CONFLICT
    reasons: list[str] = field(default_factory=list)

    @property
    def trade(self) -> bool:
        return self.final_decision == "TRADE"


def evaluate(proposal: ProposalView, required: list[str], reports: dict[str, AgentReport],
             directional_rules: dict[str, str], risk_checks_passed: bool, critical_data_ok: bool,
             now: datetime, still_valid: bool = True, kill_switch_active: bool = False) -> ConsensusOutcome:
    reasons: list[str] = []
    approved, rejected, other = [], [], {}
    expected_hash = proposal.version_hash

    if not required:
        reasons.append("no required agents resolved - refusing to trade")
    for v in VETO_AGENTS:
        if v not in required:
            reasons.append(f"veto agent {v} ({VETO_AGENTS[v]}) is not in the required list")

    for agent_id in required:
        r = reports.get(agent_id)
        if r is None:
            other[agent_id] = "MISSING"
            reasons.append(f"agent {agent_id}: no response")
            continue
        if r.proposal_id != proposal.id or r.proposal_version_hash != expected_hash:
            other[agent_id] = "STALE_VERSION"
            reasons.append(f"agent {agent_id}: evaluated a different proposal version")
            continue
        if r.expires_at <= now:
            other[agent_id] = "EXPIRED"
            reasons.append(f"agent {agent_id}: approval expired at {r.expires_at.isoformat()}")
            continue
        if r.decision == Decision.APPROVE:
            rule = directional_rules.get(agent_id, "none")
            if rule == "required" and r.direction != proposal.direction:
                other[agent_id] = "DIRECTION_CONFLICT"
                reasons.append(f"agent {agent_id}: direction {r.direction} != proposal {proposal.direction}")
                continue
            if rule == "optional" and r.direction not in (None, "neutral", proposal.direction):
                other[agent_id] = "DIRECTION_CONFLICT"
                reasons.append(f"agent {agent_id}: direction {r.direction} conflicts with proposal {proposal.direction}")
                continue
            approved.append(agent_id)
        elif r.decision == Decision.REJECT:
            rejected.append(agent_id)
            reasons.append(f"agent {agent_id} REJECT: {'; '.join(r.rejection_reasons[:3])}")
        else:
            # ABSTAIN, ERROR, and NOT_APPLICABLE from a *required* agent all block.
            other[agent_id] = r.decision.value
            reasons.append(f"agent {agent_id} {r.decision.value}: {'; '.join(r.rejection_reasons[:2])}")

    if not risk_checks_passed:
        reasons.append("deterministic risk checks failed")
    if not critical_data_ok:
        reasons.append("critical market data unavailable or stale")
    if not still_valid:
        reasons.append("opportunity no longer valid (proposal expired or materially changed)")
    if proposal.data_mode == "UNAVAILABLE":
        reasons.append("data mode UNAVAILABLE")
    if kill_switch_active:
        reasons.append("emergency kill switch active")

    unanimous = bool(required) and len(approved) == len(required)
    trade = unanimous and not reasons
    return ConsensusOutcome("TRADE" if trade else "NO_TRADE", list(required), approved, rejected, other, reasons)
