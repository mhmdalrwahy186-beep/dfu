"""Operational (non-voting) agents 17-20. Their logic lives in services; these classes
describe them for the Agent Control Center and record their activity."""
from __future__ import annotations

from app.agents.base import BaseAgent


class MasterConsensusAgent(BaseAgent):
    agent_id, name = "17", "Master Consensus"
    specialization = "Collects reports and enforces deterministic unanimous consensus (no override power)"
    voting = False
    data_sources = ["agent reports", "risk checks"]


class ExecutionAgent(BaseAgent):
    agent_id, name = "18", "Trade Execution & Position Management"
    specialization = "Deterministic paper/live order handling, protective orders, reconciliation"
    voting = False
    data_sources = ["broker/paper engine"]


class ShadowTradingAgent(BaseAgent):
    agent_id, name = "19", "Shadow Trading"
    specialization = "Hypothetical simulation of rejected opportunities (separate ledger)"
    voting = False
    data_sources = ["post-decision OHLCV"]


class LearningAgent(BaseAgent):
    agent_id, name = "20", "Learning & Optimization"
    specialization = "Evidence-based recommendations; never auto-modifies production"
    voting = False
    data_sources = ["trade history", "shadow results", "agent decisions"]
