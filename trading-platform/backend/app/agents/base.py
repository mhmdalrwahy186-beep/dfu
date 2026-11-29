"""Agent contract: structured, schema-validated reports with evidence and expiry."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.market.types import MarketContext


class Decision(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    ABSTAIN = "ABSTAIN"
    ERROR = "ERROR"
    NOT_APPLICABLE = "NOT_APPLICABLE"


Direction = Literal["long", "short", "neutral"]


class AgentReport(BaseModel):
    agent_id: str
    proposal_id: str
    proposal_version_hash: str
    symbol: str
    decision: Decision
    direction: Direction | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str] = Field(default_factory=list)
    data_sources: list[str] = Field(default_factory=list)
    data_freshness: dict[str, Any] = Field(default_factory=dict)
    risks: list[str] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    timestamp: datetime
    expires_at: datetime
    latency_ms: float | None = None

    @field_validator("evidence", "risks", "rejection_reasons", "data_sources")
    @classmethod
    def _cap(cls, v: list[str]) -> list[str]:
        return [str(x)[:500] for x in v[:40]]


@dataclass(frozen=True)
class ProposalView:
    """Immutable view of the exact proposal version every agent evaluates."""

    id: str
    version: int
    symbol: str
    asset_class: str
    strategy: str
    direction: str
    current_price: float
    entry_price: float
    stop_loss: float
    take_profit: float
    quantity: float
    notional: float
    account_equity: float
    max_risk: float
    est_fees: float
    est_slippage: float
    reward_risk: float
    data_mode: str
    snapshot_id: str | None
    created_at: datetime

    @property
    def version_hash(self) -> str:
        return compute_version_hash(self.symbol, self.direction, self.entry_price, self.stop_loss,
                                    self.take_profit, self.quantity, self.snapshot_id, self.strategy)


def compute_version_hash(symbol, direction, entry, stop, tp, qty, snapshot_id, strategy) -> str:
    payload = json.dumps([symbol, direction, round(entry, 10), round(stop, 10), round(tp, 10),
                          round(qty, 12), snapshot_id, strategy])
    return hashlib.sha256(payload.encode()).hexdigest()


@dataclass
class IntelSnapshot:
    news: list = field(default_factory=list)        # NewsItem rows (detached)
    posts: list = field(default_factory=list)       # XPost rows
    events: list = field(default_factory=list)      # EconomicEvent rows
    fear_greed: dict | None = None
    onchain: dict | None = None
    integrations: dict = field(default_factory=dict)  # name -> {"configured": bool, "healthy": bool, ...}
    token_unlocks: list = field(default_factory=list)
    macro: dict | None = None


@dataclass
class AnalysisContext:
    proposal: ProposalView
    market: MarketContext
    intel: IntelSnapshot
    portfolio: Any  # PortfolioState
    risk_config: Any  # RiskConfig
    strategy_status: dict
    settings: Any
    now: datetime
    llm: Any = None
    agent_params: dict = field(default_factory=dict)
    prior_reports: dict[str, AgentReport] = field(default_factory=dict)  # stage-2 agents only


class BaseAgent:
    agent_id: str = "00"
    name: str = "Base"
    specialization: str = ""
    stage: int = 1  # 1 = independent analysis, 2 = critical review (sees stage-1 reports)
    directional: Literal["required", "optional", "none"] = "none"
    voting: bool = True
    data_sources: list[str] = []
    integration: str | None = None  # integration that must be configured (for required_if_configured)
    default_params: dict = {}

    def params(self, ctx: AnalysisContext) -> dict:
        return {**self.default_params, **ctx.agent_params.get(self.agent_id, {})}

    async def analyze(self, ctx: AnalysisContext) -> dict:
        """Return dict(decision, direction, confidence, evidence, risks, rejection_reasons, freshness)."""
        raise NotImplementedError

    def _report(self, ctx: AnalysisContext, out: dict, latency_ms: float) -> AgentReport:
        ttl = ctx.settings.approval_ttl_seconds
        return AgentReport(
            agent_id=self.agent_id, proposal_id=ctx.proposal.id, proposal_version_hash=ctx.proposal.version_hash,
            symbol=ctx.proposal.symbol, decision=out["decision"], direction=out.get("direction"),
            confidence=float(max(0.0, min(1.0, out.get("confidence", 0.0)))),
            evidence=out.get("evidence", []), data_sources=out.get("sources") or self.data_sources,
            data_freshness=out.get("freshness", {}), risks=out.get("risks", []),
            rejection_reasons=out.get("rejection_reasons", []), timestamp=ctx.now,
            expires_at=ctx.now + timedelta(seconds=ttl), latency_ms=round(latency_ms, 1))

    async def run(self, ctx: AnalysisContext, timeout: float) -> AgentReport:
        t0 = time.perf_counter()
        try:
            out = await asyncio.wait_for(self.analyze(ctx), timeout=timeout)
            if out["decision"] == Decision.REJECT and not out.get("rejection_reasons"):
                out["rejection_reasons"] = ["rejected without stated reason"]
            return self._report(ctx, out, (time.perf_counter() - t0) * 1000)
        except TimeoutError:
            return self._report(ctx, {"decision": Decision.ERROR, "confidence": 0.0,
                                      "rejection_reasons": [f"agent timed out after {timeout}s"]},
                                (time.perf_counter() - t0) * 1000)
        except Exception as exc:  # noqa: BLE001 - any failure fails closed
            return self._report(ctx, {"decision": Decision.ERROR, "confidence": 0.0,
                                      "rejection_reasons": [f"agent error: {type(exc).__name__}: {str(exc)[:200]}"]},
                                (time.perf_counter() - t0) * 1000)


def approve(direction=None, confidence=0.7, evidence=None, risks=None, freshness=None, sources=None) -> dict:
    return {"decision": Decision.APPROVE, "direction": direction, "confidence": confidence,
            "evidence": evidence or [], "risks": risks or [], "freshness": freshness or {}, "sources": sources}


def reject(reasons, direction=None, confidence=0.7, evidence=None, risks=None, freshness=None, sources=None) -> dict:
    return {"decision": Decision.REJECT, "direction": direction, "confidence": confidence,
            "rejection_reasons": reasons, "evidence": evidence or [], "risks": risks or [],
            "freshness": freshness or {}, "sources": sources}


def abstain(reason, evidence=None, freshness=None, sources=None) -> dict:
    return {"decision": Decision.ABSTAIN, "confidence": 0.0, "rejection_reasons": [reason],
            "evidence": evidence or [], "freshness": freshness or {}, "sources": sources}


def utc_iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat() if dt else None
