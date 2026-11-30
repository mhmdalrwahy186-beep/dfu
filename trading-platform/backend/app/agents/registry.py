"""Agent registry and voting-policy resolution."""
from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.guard_agents import CriticalReviewAgent, ManipulationDetectionAgent, RiskManagementAgent
from app.agents.intel_agents import (
    EconomicCalendarAgent,
    FactCheckAgent,
    FundamentalAgent,
    MarketImpactAgent,
    NewsIntelligenceAgent,
    OnChainAgent,
    SentimentAgent,
    XIntelligenceAgent,
)
from app.agents.market_agents import (
    MarketRegimeAgent,
    MarketScannerAgent,
    QuantStrategyAgent,
    TechnicalAnalysisAgent,
    VolumeLiquidityAgent,
)
from app.agents.ops_agents import ExecutionAgent, LearningAgent, MasterConsensusAgent, ShadowTradingAgent
from app.agents.smc_agent import SmartMoneyAgent

ALL_AGENTS: list[BaseAgent] = [
    MarketScannerAgent(), TechnicalAnalysisAgent(), FundamentalAgent(), XIntelligenceAgent(),
    NewsIntelligenceAgent(), FactCheckAgent(), SentimentAgent(), OnChainAgent(), VolumeLiquidityAgent(),
    MarketRegimeAgent(), EconomicCalendarAgent(), MarketImpactAgent(), ManipulationDetectionAgent(),
    QuantStrategyAgent(), RiskManagementAgent(), CriticalReviewAgent(), MasterConsensusAgent(),
    ExecutionAgent(), ShadowTradingAgent(), LearningAgent(), SmartMoneyAgent(),
]
AGENTS: dict[str, BaseAgent] = {a.agent_id: a for a in ALL_AGENTS}
VOTING_AGENTS = [a.agent_id for a in ALL_AGENTS if a.voting]
DIRECTIONAL_RULES = {a.agent_id: a.directional for a in ALL_AGENTS}

# Default voting policy per asset class.
#   required               -> must APPROVE
#   required_if_configured -> required whenever its integration is configured; if the operator
#                             has not configured it, it is recorded as NOT_APPLICABLE *before*
#                             analysis with the explicit reason (never silently)
#   not_applicable         -> predefined asset-class exclusion
DEFAULT_POLICIES: dict[str, dict[str, str]] = {
    "crypto": {
        "01": "required", "02": "required", "03": "required_if_configured", "04": "required_if_configured",
        "05": "required_if_configured", "06": "required", "07": "required", "08": "required_if_configured",
        "09": "required", "10": "required", "11": "required", "12": "required", "13": "required",
        "14": "required", "15": "required", "16": "required", "21": "required",
    },
    # Non-crypto: no on-chain data; sentiment is derived from news/X, so agent 07 follows the news integration.
    "forex": {
        "01": "required", "02": "required", "03": "required_if_configured", "04": "required_if_configured",
        "05": "required_if_configured", "06": "required", "07": "required_if_configured", "08": "not_applicable",
        "09": "required", "10": "required", "11": "required", "12": "required", "13": "required",
        "14": "required", "15": "required", "16": "required", "21": "required",
    },
}
DEFAULT_POLICIES["stocks"] = dict(DEFAULT_POLICIES["forex"])
DEFAULT_POLICIES["metals"] = dict(DEFAULT_POLICIES["forex"])
DEFAULT_POLICIES["commodities"] = dict(DEFAULT_POLICIES["forex"])
DEFAULT_POLICIES["indices"] = dict(DEFAULT_POLICIES["forex"])

NEVER_OPTIONAL = {"01", "02", "06", "09", "10", "13", "14", "15", "16"}


def validate_policy(rules: dict[str, str]) -> list[str]:
    problems = []
    for aid in VOTING_AGENTS:
        if aid not in rules:
            problems.append(f"agent {aid} missing from policy")
    for aid, rule in rules.items():
        if aid not in VOTING_AGENTS:
            problems.append(f"agent {aid} is not a voting agent")
        elif rule not in ("required", "required_if_configured", "not_applicable"):
            problems.append(f"invalid rule '{rule}' for agent {aid}")
        elif aid in NEVER_OPTIONAL and rule != "required":
            problems.append(f"agent {aid} ({AGENTS[aid].name}) must always be required")
    return problems


def resolve_required(rules: dict[str, str], integrations: dict[str, dict], disabled: set[str]) -> tuple[list[str], dict[str, str]]:
    """Determine the frozen required list BEFORE analysis begins.

    A disabled agent that the policy requires is NOT dropped: it stays required and will
    produce no approval, so the proposal cannot trade (never silently disable agents).
    """
    required, excluded = [], {}
    for aid in VOTING_AGENTS:
        rule = rules.get(aid, "required")
        agent = AGENTS[aid]
        if rule == "not_applicable":
            excluded[aid] = "not applicable for this asset class (predefined policy)"
        elif rule == "required_if_configured" and agent.integration and not integrations.get(agent.integration, {}).get("configured"):
            excluded[aid] = f"integration '{agent.integration}' not configured (policy: required_if_configured)"
        else:
            required.append(aid)
    return required, excluded
