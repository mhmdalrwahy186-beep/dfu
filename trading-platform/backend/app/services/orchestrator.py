"""Multi-Agent Orchestration Engine.

Pipeline:  Market Scanner -> Independent Agent Analysis (parallel, same frozen snapshot,
no access to peers) -> Fact Verification / Risk Review (also independent) -> Critical
Review (stage 2, reads stage-1 reports) -> Deterministic Consensus -> Execution.

Cost control: cheap deterministic scanning runs first; the full voting pipeline is only
activated for a valid candidate. Required agents are never skipped to save cost.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy import select

from app import consensus as cons
from app import strategies as st
from app.agents.base import AgentReport, AnalysisContext, Decision, IntelSnapshot, ProposalView
from app.agents.market_agents import closed, opportunity_score
from app.agents.registry import AGENTS, DIRECTIONAL_RULES, VOTING_AGENTS, resolve_required
from app.db import session_scope
from app.execution.portfolio import get_paper_account, open_positions, portfolio_state
from app.market.types import DataMode, MarketContext
from app.models import (
    AgentActivity,
    AgentConfig,
    AgentDecision,
    ConsensusResult,
    EconomicEvent,
    MarketSnapshot,
    NewsItem,
    TradeProposal,
    TradingSignal,
    XPost,
)
from app.risk import estimate_slippage_pct, size_position
from app.services import learning, shadow, state
from app.services.events import bus

log = logging.getLogger(__name__)


@dataclass
class Candidate:
    symbol: str
    strategy: str
    direction: str
    score: float
    signal_time: datetime
    entry: float
    stop: float
    take_profit: float
    atr: float


def generate_candidates(ctx: MarketContext, allow_short: bool, strategy_status: dict) -> list[Candidate]:
    cs = closed(ctx.candles.get("1h", []))
    if len(cs) < 210 or ctx.price is None:
        return []
    pre = st.precompute(cs)
    i = len(cs) - 1
    out = []
    for key in st.SPECS:
        params = strategy_status.get(key, {}).get("params")
        sig = st.signals(key, pre, params, allow_short)
        if sig[i] == 0:
            continue
        d = int(sig[i])
        _, stop_ref, tp_ref = st.levels(key, pre, i, d, params)
        ref = pre.c[i]
        price = ctx.price
        if ctx.order_book and ctx.order_book.best_ask and ctx.order_book.best_bid:
            price = ctx.order_book.best_ask if d > 0 else ctx.order_book.best_bid
        out.append(Candidate(ctx.symbol, key, "long" if d > 0 else "short", opportunity_score(pre, i, d),
                             cs[i].open_time, price, price - (ref - stop_ref), price + (tp_ref - ref), float(pre.atr[i])))
    return sorted(out, key=lambda c: -c.score)


def _corr(a, b) -> float:
    n = min(len(a), len(b), 200)
    if n < 30:
        return 0.0
    ra = np.diff(np.log([c.close for c in a[-n:]]))
    rb = np.diff(np.log([c.close for c in b[-n:]]))
    return float(np.corrcoef(ra, rb)[0, 1])


class Orchestrator:
    def __init__(self, runtime):
        self.rt = runtime
        self._evaluated_keys: dict[tuple, datetime] = {}
        self._lock = asyncio.Lock()
        self.last_scan: dict = {}

    # ------------------------------------------------------------------ agent status
    def _status(self, aid: str, status: str, task: str = "", **extra):
        st_ = self.rt.agent_status.setdefault(aid, {})
        st_.update({"status": status, "task": task, "updated_at": datetime.now(UTC).isoformat(), **extra})
        bus.publish("agent.status", {"agent_id": aid, **st_})

    def agent_params(self) -> tuple[dict, set[str]]:
        params, disabled = {}, set()
        with session_scope() as s:
            for cfg in s.scalars(select(AgentConfig)):
                params[cfg.agent_id] = {**(cfg.params or {}), **({"llm_provider": cfg.llm_provider} if cfg.llm_provider else {})}
                if not cfg.enabled:
                    disabled.add(cfg.agent_id)
        return params, disabled

    # ------------------------------------------------------------------ intel
    def intel_snapshot(self) -> IntelSnapshot:
        now = datetime.now(UTC)
        with session_scope() as s:
            news = list(s.scalars(select(NewsItem).where(NewsItem.retrieved_at >= now - timedelta(hours=72))
                                  .order_by(NewsItem.retrieved_at.desc()).limit(1000)))
            posts = list(s.scalars(select(XPost).where(XPost.retrieved_at >= now - timedelta(hours=48))
                                   .order_by(XPost.retrieved_at.desc()).limit(2000)))
            events = list(s.scalars(select(EconomicEvent).where(
                EconomicEvent.scheduled_at >= now - timedelta(hours=2),
                EconomicEvent.scheduled_at <= now + timedelta(days=2))))
        for row in [*news, *posts]:
            for attr in ("published_at", "retrieved_at"):
                v = getattr(row, attr, None)
                if v is not None and v.tzinfo is None:
                    setattr(row, attr, v.replace(tzinfo=UTC))
        for e in events:
            if e.scheduled_at.tzinfo is None:
                e.scheduled_at = e.scheduled_at.replace(tzinfo=UTC)
        unlocks = []
        for u in state.get_state("token_unlocks", {"items": []}).get("items", []):
            try:
                unlocks.append({**u, "date": datetime.fromisoformat(u["date"]).astimezone(UTC)})
            except (KeyError, ValueError):
                continue
        return IntelSnapshot(news=news, posts=posts, events=events, fear_greed=self.rt.fear_greed.fresh_value(),
                             onchain=None, integrations=self.rt.integrations(), token_unlocks=unlocks,
                             macro=self.rt.macro.data)

    # ------------------------------------------------------------------ scanning
    async def scan_once(self, symbols: list[str] | None = None) -> dict:
        if state.kill_switch_active():
            self.last_scan = {"at": datetime.now(UTC).isoformat(), "skipped": "kill switch active"}
            return self.last_scan
        if not self.rt.market.provider.is_market_open():
            self.last_scan = {"at": datetime.now(UTC).isoformat(), "skipped": "market closed"}
            return self.last_scan
        async with self._lock:
            results = {}
            self._status("01", "analyzing", "scanning watchlist")
            strat_status = learning.strategy_status()
            cfg = state.risk_config()
            for sym in symbols or self.rt.settings.watchlist:
                try:
                    results[sym] = await self._scan_symbol(sym, strat_status, cfg.allow_short)
                except Exception as exc:
                    log.exception("scan failed for %s", sym)
                    results[sym] = {"error": f"{type(exc).__name__}: {exc}"}
            self._status("01", "waiting", "idle until next scan")
            self.last_scan = {"at": datetime.now(UTC).isoformat(), "results": results}
            bus.publish("scan.completed", self.last_scan)
            return self.last_scan

    async def _scan_symbol(self, sym: str, strat_status: dict, allow_short: bool) -> dict:
        ctx = await self.rt.market.build_context(sym)
        ok, problems = self.rt.market.critical_data_ok(ctx)
        snap_id = self._store_snapshot(ctx)
        ctx.snapshot_id = snap_id
        if not ok:
            return {"data_mode": ctx.data_mode.value, "blocked": problems}
        cands = generate_candidates(ctx, allow_short, strat_status)
        if not cands:
            return {"data_mode": ctx.data_mode.value, "candidates": 0}
        c = cands[0]
        with session_scope() as s:
            s.add(TradingSignal(symbol=sym, strategy=c.strategy, direction=c.direction, score=c.score, snapshot_id=snap_id,
                                details={"entry": c.entry, "stop": c.stop, "tp": c.take_profit, "signal_time": c.signal_time.isoformat()}))
        key = (sym, c.strategy, c.direction, c.signal_time)
        if key in self._evaluated_keys:
            return {"candidate": c.strategy, "skipped": "signal already evaluated (no re-asking agents)"}
        self._evaluated_keys[key] = datetime.now(UTC)
        prop = self.build_proposal(ctx, c)
        if isinstance(prop, list):
            return {"candidate": c.strategy, "pre_vote_risk_block": prop}
        result = await self.evaluate(prop, ctx)
        return {"candidate": c.strategy, "proposal_id": prop.id, "decision": result["final_decision"]}

    def _store_snapshot(self, ctx: MarketContext) -> str:
        with session_scope() as s:
            row = MarketSnapshot(symbol=ctx.symbol, timeframe="multi", data_mode=ctx.data_mode.value, price=ctx.price,
                                 bid=ctx.order_book.best_bid if ctx.order_book else None,
                                 ask=ctx.order_book.best_ask if ctx.order_book else None,
                                 captured_at=ctx.captured_at, quality=ctx.quality,
                                 summary={"errors": ctx.errors[:10], "funding_rate": ctx.funding_rate})
            s.add(row)
            s.flush()
            return row.id

    def build_proposal(self, ctx: MarketContext, c: Candidate) -> ProposalView | list[str]:
        cfg = state.risk_config()
        with session_scope() as s:
            acct = get_paper_account(s, self.rt.settings.paper_starting_balance)
            prices = {ctx.symbol: ctx.price}
            pf = portfolio_state(s, acct, prices)
        side = "buy" if c.direction == "long" else "sell"
        prelim = size_position(cfg, pf.equity, pf.cash, c.entry, c.stop, c.take_profit, c.direction, ctx.rules)
        slip = estimate_slippage_pct(ctx.order_book, side, prelim.quantity) if prelim.quantity > 0 else None
        sizing = size_position(cfg, pf.equity, pf.cash, c.entry, c.stop, c.take_profit, c.direction, ctx.rules, slip)
        if not sizing.ok:
            return sizing.reasons
        now = datetime.now(UTC)
        from app.models import new_id

        return ProposalView(id=new_id(), version=1, symbol=ctx.symbol, asset_class=ctx.asset_class, strategy=c.strategy,
                            direction=c.direction, current_price=ctx.price, entry_price=c.entry, stop_loss=c.stop,
                            take_profit=c.take_profit, quantity=sizing.quantity, notional=sizing.notional,
                            account_equity=pf.equity, max_risk=sizing.max_risk, est_fees=sizing.est_fees,
                            est_slippage=sizing.est_slippage, reward_risk=sizing.reward_risk,
                            data_mode=ctx.data_mode.value, snapshot_id=ctx.snapshot_id, created_at=now)

    # ------------------------------------------------------------------ evaluation
    async def evaluate(self, prop: ProposalView, mctx: MarketContext) -> dict:
        s_ = self.rt.settings
        now = datetime.now(UTC)
        integrations = self.rt.integrations()
        params, disabled = self.agent_params()
        policy = state.active_policy(prop.asset_class)
        required, excluded = resolve_required(policy, integrations, disabled)
        expires = now + timedelta(seconds=s_.approval_ttl_seconds)
        with session_scope() as s:
            s.add(TradeProposal(
                id=prop.id, version=prop.version, version_hash=prop.version_hash, symbol=prop.symbol,
                asset_class=prop.asset_class, market=self.rt.market.provider.name, strategy=prop.strategy,
                direction=prop.direction, current_price=prop.current_price, entry_price=prop.entry_price,
                stop_loss=prop.stop_loss, take_profit=prop.take_profit, quantity=prop.quantity, notional=prop.notional,
                account_equity=prop.account_equity, max_risk=prop.max_risk, est_fees=prop.est_fees,
                est_slippage=prop.est_slippage, reward_risk=prop.reward_risk, data_mode=prop.data_mode,
                snapshot_id=prop.snapshot_id, status="evaluating", required_agents=required, excluded_agents=excluded,
                expires_at=expires, created_at=prop.created_at))
        bus.publish("proposal.created", {"id": prop.id, "symbol": prop.symbol, "direction": prop.direction,
                                         "strategy": prop.strategy, "required": required, "excluded": excluded})
        with session_scope() as s:
            acct = get_paper_account(s, s_.paper_starting_balance)
            corr = {}
            for p in open_positions(s, acct.id):
                other = mctx.candles.get("1h") if p.symbol == prop.symbol else None
                if other is None:
                    try:
                        other = await self.rt.market.get_candles(p.symbol, "1h", 300)
                    except Exception:  # noqa: BLE001
                        other = []
                corr[p.symbol] = _corr(mctx.candles.get("1h", []), other)
            pf = portfolio_state(s, acct, {prop.symbol: prop.current_price}, corr)
        actx = AnalysisContext(proposal=prop, market=mctx, intel=self.intel_snapshot(), portfolio=pf,
                               risk_config=state.risk_config(), strategy_status=learning.strategy_status(),
                               settings=s_, now=now, llm=self.rt.llm, agent_params=params)
        reports: dict[str, AgentReport] = {}
        timeout = s_.agent_timeout_seconds
        for aid in excluded:
            self._status(aid, "not_applicable", f"excluded: {excluded[aid]}")
        stage1 = [a for a in required if AGENTS[a].stage == 1]
        stage2 = [a for a in required if AGENTS[a].stage == 2]

        async def run(aid: str, c: AnalysisContext) -> AgentReport:
            if aid in disabled:
                return AGENTS[aid]._report(c, {"decision": Decision.ABSTAIN, "confidence": 0.0,
                                               "rejection_reasons": ["agent disabled by operator but required by policy"]}, 0)
            self._status(aid, "analyzing", f"{prop.symbol} {prop.direction} ({prop.strategy})")
            to = (params.get(aid, {}) or {}).get("timeout_seconds") or timeout
            r = await AGENTS[aid].run(c, to)
            self._record(r)
            return r

        tasks = [asyncio.create_task(run(a, actx)) for a in stage1]
        for fut in asyncio.as_completed(tasks):
            r = await fut
            reports[r.agent_id] = r
        if stage2:
            ctx2 = AnalysisContext(**{**actx.__dict__, "prior_reports": dict(reports), "now": datetime.now(UTC)})
            for aid in stage2:
                r = await run(aid, ctx2)
                reports[r.agent_id] = r
        # Master consensus (agent 17): deterministic engine, no override power
        self._status("17", "analyzing", f"consensus for {prop.id[:8]}")
        risk_r = reports.get("15")
        critical_ok, data_problems = self.rt.market.critical_data_ok(mctx)
        eval_now = datetime.now(UTC)
        outcome = cons.evaluate(prop, required, reports, DIRECTIONAL_RULES,
                                risk_checks_passed=bool(risk_r and risk_r.decision == Decision.APPROVE),
                                critical_data_ok=critical_ok, now=eval_now, still_valid=eval_now < expires,
                                kill_switch_active=state.kill_switch_active())
        if data_problems:
            outcome.reasons += [f"data: {p}" for p in data_problems]
        report = self.decision_report(prop, mctx, reports, outcome, excluded, expires)
        with session_scope() as s:
            row = s.get(TradeProposal, prop.id)
            row.status = "approved" if outcome.trade else "rejected"
            row.risk_checks = {"risk_agent": risk_r.evidence if risk_r else [], "data_problems": data_problems}
            row.context_summary = {"regime": next((e for e in (reports["10"].evidence if "10" in reports else [])), None)}
            s.add(ConsensusResult(proposal_id=prop.id, proposal_version_hash=prop.version_hash,
                                  final_decision=outcome.final_decision, required_count=len(required),
                                  approved_count=len(outcome.approved), rejected_count=len(outcome.rejected),
                                  other_count=len(outcome.other), reasons=outcome.reasons, report=report))
        self._status("17", "approved" if outcome.trade else "rejected",
                     f"{prop.symbol}: {outcome.final_decision} ({len(outcome.approved)}/{len(required)})")
        bus.publish("consensus.result", {"proposal_id": prop.id, "symbol": prop.symbol, "decision": outcome.final_decision,
                                         "required": len(required), "approved": len(outcome.approved),
                                         "rejected": len(outcome.rejected), "other": outcome.other,
                                         "reasons": outcome.reasons[:10]})
        notifier = self.rt.notifier
        if outcome.trade:
            await notifier.notify("trade_approved", f"Unanimous approval: {prop.symbol} {prop.direction}",
                                  f"{len(required)}/{len(required)} agents approved. Strategy {prop.strategy}, "
                                  f"entry {prop.entry_price:.8g}, SL {prop.stop_loss:.8g}, TP {prop.take_profit:.8g}. "
                                  f"Data mode {prop.data_mode}.")
            self._status("18", "analyzing", f"executing {prop.symbol}")
            exec_res = await self._execute(prop.id, prop.symbol)
            self._status("18", "approved" if exec_res.get("executed") else "rejected",
                         "executed" if exec_res.get("executed") else f"refused: {exec_res.get('reasons')}")
            report["execution"] = exec_res
        else:
            rejecting = [a for a in required if a in outcome.rejected or a in outcome.other]
            with session_scope() as s:
                row = s.get(TradeProposal, prop.id)
                if shadow.record_rejection(row, rejecting, outcome.reasons):
                    self._status("19", "analyzing", f"tracking rejected {prop.symbol} hypothetically")
            await notifier.notify("trade_rejected", f"No trade: {prop.symbol} {prop.direction}",
                                  f"{len(outcome.approved)}/{len(required)} approvals. " + "; ".join(outcome.reasons[:3]))
        return {"proposal_id": prop.id, "final_decision": outcome.final_decision, "report": report}

    async def _execute(self, proposal_id: str, symbol: str) -> dict:
        """Re-fetch fresh data (bypassing caches) and hand off to the deterministic execution engine."""
        try:
            prov = self.rt.market.provider
            book, ticker, rules = await asyncio.gather(prov.get_order_book(symbol, 100), prov.get_ticker(symbol),
                                                       prov.get_symbol_rules(symbol))
            candles = await prov.get_candles(symbol, "1h", 100)
            from app import indicators as ind

            a = ind.arrays(candles)
            atr = float(ind.atr(a["high"], a["low"], a["close"])[-1])
            price = book.best_ask if book.best_ask else ticker.last
        except Exception as exc:  # noqa: BLE001
            with session_scope() as s:
                s.get(TradeProposal, proposal_id).status = "blocked"
            return {"executed": False, "reasons": [f"fresh market data unavailable at execution: {exc}"]}
        return await self.rt.execution.execute(proposal_id, book, rules, price, atr)

    def _record(self, r: AgentReport):
        with session_scope() as s:
            s.add(AgentDecision(proposal_id=r.proposal_id, proposal_version_hash=r.proposal_version_hash, agent_id=r.agent_id,
                                symbol=r.symbol, decision=r.decision.value, direction=r.direction, confidence=r.confidence,
                                evidence=r.evidence, data_sources=r.data_sources, data_freshness=r.data_freshness,
                                risks=r.risks, rejection_reasons=r.rejection_reasons, latency_ms=r.latency_ms,
                                decided_at=r.timestamp, expires_at=r.expires_at))
            s.add(AgentActivity(agent_id=r.agent_id, status=r.decision.value, task=f"{r.symbol} {r.proposal_id[:8]}",
                                latency_ms=r.latency_ms,
                                error="; ".join(r.rejection_reasons) if r.decision == Decision.ERROR else None))
        status = {"APPROVE": "approved", "REJECT": "rejected", "ERROR": "error", "ABSTAIN": "waiting",
                  "NOT_APPLICABLE": "not_applicable"}[r.decision.value]
        self._status(r.agent_id, status, f"{r.symbol} {r.decision.value}", last_decision=r.decision.value,
                     confidence=r.confidence, latency_ms=r.latency_ms,
                     last_error="; ".join(r.rejection_reasons)[:300] if r.decision == Decision.ERROR else None)
        bus.publish("agent.decision", r.model_dump(mode="json"))

    @staticmethod
    def decision_report(prop: ProposalView, mctx: MarketContext, reports: dict[str, AgentReport], outcome, excluded, expires) -> dict:
        return {
            "asset": prop.symbol, "market": f"{mctx.asset_class} spot", "direction": prop.direction,
            "strategy": prop.strategy, "current_price": prop.current_price, "entry_price": prop.entry_price,
            "stop_loss": prop.stop_loss, "take_profit": prop.take_profit, "position_size": prop.quantity,
            "notional": prop.notional, "account_equity": prop.account_equity, "max_estimated_risk": prop.max_risk,
            "estimated_fees": prop.est_fees, "estimated_slippage": prop.est_slippage,
            "reward_risk": round(prop.reward_risk, 4), "data_mode": prop.data_mode,
            "agent_decisions": {aid: {"name": AGENTS[aid].name, "decision": r.decision.value, "direction": r.direction,
                                      "confidence": r.confidence, "evidence": r.evidence[:8],
                                      "rejection_reasons": r.rejection_reasons[:8], "risks": r.risks[:5]}
                                for aid, r in sorted(reports.items())},
            "excluded_agents": excluded,
            "market_regime": reports["10"].evidence[0] if "10" in reports and reports["10"].evidence else None,
            "verified_news": [e for e in (reports["05"].evidence if "05" in reports else [])[1:6] if "[CONFIRMED]" in e],
            "consensus": {"final_decision": outcome.final_decision, "required": len(outcome.required),
                          "approved": len(outcome.approved), "rejected": len(outcome.rejected), "other": outcome.other,
                          "reasons": outcome.reasons},
            "proposal_expires_at": expires.isoformat(),
            "disclaimer": "Paper trading with virtual funds. No profit is guaranteed." if prop.data_mode != "SIMULATED"
            else "SIMULATED market data and virtual funds. Not real-market performance.",
        }


__all__ = ["Orchestrator", "generate_candidates", "Candidate", "VOTING_AGENTS", "DataMode", "AgentActivity"]
