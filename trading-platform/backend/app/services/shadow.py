"""Shadow Trading (Agent 19): hypothetical simulation of REJECTED opportunities.

* Completely separate ledger (shadow_trades table) — never mixed with paper/live results.
* At decision time only the proposal is recorded. Outcomes are resolved LATER using
  candles whose open time is strictly after the decision time, so no future
  information is ever used to make or alter a decision.
* Realistic costs: fees, half-spread and slippage on both legs.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import session_scope
from app.models import AgentDecision, ShadowTrade, TradeProposal

FEE, SLIP = 0.001, 0.0005
SKIP_REASONS = ("critical market data", "data mode UNAVAILABLE")


def record_rejection(proposal: TradeProposal, rejecting: list[str], reasons: list[str], horizon_hours: int = 72) -> bool:
    if any(any(k in r for k in SKIP_REASONS) for r in reasons) or proposal.quantity <= 0:
        return False
    with session_scope() as s:
        if s.scalar(select(ShadowTrade.id).where(ShadowTrade.proposal_id == proposal.id)):
            return False
        s.add(ShadowTrade(proposal_id=proposal.id, symbol=proposal.symbol, direction=proposal.direction,
                          strategy=proposal.strategy, entry_price=proposal.entry_price, stop_loss=proposal.stop_loss,
                          take_profit=proposal.take_profit, quantity=proposal.quantity, decision_time=proposal.created_at,
                          expires_at=proposal.created_at + timedelta(hours=horizon_hours),
                          rejection_reasons=reasons[:20], rejecting_agents=rejecting, data_mode=proposal.data_mode))
    return True


def record_signal(proposal: TradeProposal, horizon_hours: int = 72) -> ShadowTrade | None:
    """Signals-only mode: track an approved signal's hypothetical outcome (it is not executed by VX)."""
    with session_scope() as s:
        if s.scalar(select(ShadowTrade.id).where(ShadowTrade.proposal_id == proposal.id)):
            return None
        row = ShadowTrade(proposal_id=proposal.id, kind="signal", symbol=proposal.symbol, direction=proposal.direction,
                          strategy=proposal.strategy, entry_price=proposal.entry_price, stop_loss=proposal.stop_loss,
                          take_profit=proposal.take_profit, quantity=proposal.quantity,
                          decision_time=datetime.now(UTC), expires_at=datetime.now(UTC) + timedelta(hours=horizon_hours),
                          rejection_reasons=["signals-only mode: sent as a notification, not executed by VX"],
                          rejecting_agents=[], data_mode=proposal.data_mode)
        s.add(row)
        s.flush()
        return row


def open_signal_symbols() -> list[str]:
    with session_scope() as s:
        return list(s.scalars(select(ShadowTrade.symbol).where(ShadowTrade.kind == "signal", ShadowTrade.status == "open")))


def r_multiple(t) -> float | None:
    if t.exit_price is None or t.entry_price == t.stop_loss:
        return None
    d = 1 if t.direction == "long" else -1
    return round(d * (t.exit_price - t.entry_price) / abs(t.entry_price - t.stop_loss), 2)


def simulate_outcome(trade: ShadowTrade, candles, now: datetime) -> dict | None:
    """Walk candles opened strictly after the decision time."""
    d = 1 if trade.direction == "long" else -1
    entry = trade.entry_price * (1 + d * SLIP)
    for c in candles:
        if c.open_time <= trade.decision_time:
            continue
        if not c.closed:
            break
        hit_stop = c.low <= trade.stop_loss if d > 0 else c.high >= trade.stop_loss
        hit_tp = c.high >= trade.take_profit if d > 0 else c.low <= trade.take_profit
        if hit_stop:  # conservative: stop first if both
            px = (min(c.open, trade.stop_loss) if d > 0 else max(c.open, trade.stop_loss)) * (1 - d * SLIP)
            return _result(trade, entry, px, c.open_time, "loss")
        if hit_tp:
            return _result(trade, entry, trade.take_profit, c.open_time, "win")
    expiry = trade.expires_at if trade.expires_at.tzinfo else trade.expires_at.replace(tzinfo=UTC)
    if now >= expiry:
        last = [c for c in candles if c.closed and c.open_time > trade.decision_time]
        if last:
            px = last[-1].close * (1 - d * SLIP)
            return _result(trade, entry, px, last[-1].open_time, "expired")
    return None


def _result(trade, entry, exit_px, t, status):
    d = 1 if trade.direction == "long" else -1
    fees = trade.quantity * (entry + exit_px) * FEE
    pnl = d * trade.quantity * (exit_px - entry) - fees
    return {"status": status, "exit_price": exit_px, "exit_time": t, "pnl": pnl, "fees": fees}


async def resolve_open(market_service, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(UTC)
    with session_scope() as s:
        open_rows = list(s.scalars(select(ShadowTrade).where(ShadowTrade.status == "open")))
    resolved: list[dict] = []
    by_symbol = defaultdict(list)
    for t in open_rows:
        by_symbol[t.symbol].append(t)
    for sym, rows in by_symbol.items():
        try:
            candles = await market_service.provider.get_candles(sym, "5m", 1000)
        except Exception:  # noqa: BLE001 - try again next cycle; never fabricate
            continue
        for t in rows:
            if t.decision_time.tzinfo is None:
                t.decision_time = t.decision_time.replace(tzinfo=UTC)
            out = simulate_outcome(t, candles, now)
            if out:
                with session_scope() as s:
                    row = s.get(ShadowTrade, t.id)
                    row.status, row.exit_price, row.exit_time = out["status"], out["exit_price"], out["exit_time"]
                    row.hypothetical_pnl, row.hypothetical_fees = out["pnl"], out["fees"]
                    resolved.append({"id": row.id, "kind": row.kind, "symbol": row.symbol, "direction": row.direction,
                                     "status": row.status, "entry": row.entry_price, "exit": row.exit_price,
                                     "r": r_multiple(row), "pnl": row.hypothetical_pnl})
    return resolved


def agent_effectiveness() -> dict:
    """Per agent: when it rejected, did the hypothetical trade win (missed) or lose (avoided)?"""
    stats: dict[str, dict] = defaultdict(lambda: {"rejections_resolved": 0, "losses_avoided": 0, "wins_missed": 0,
                                                  "pnl_avoided": 0.0, "pnl_missed": 0.0})
    with session_scope() as s:
        for t in s.scalars(select(ShadowTrade).where(ShadowTrade.status != "open", ShadowTrade.kind == "rejected")):
            for aid in t.rejecting_agents or []:
                st = stats[aid]
                st["rejections_resolved"] += 1
                if (t.hypothetical_pnl or 0) <= 0:
                    st["losses_avoided"] += 1
                    st["pnl_avoided"] += -(t.hypothetical_pnl or 0)
                else:
                    st["wins_missed"] += 1
                    st["pnl_missed"] += t.hypothetical_pnl or 0
    for st in stats.values():
        n = st["rejections_resolved"]
        st["rejection_precision"] = round(st["losses_avoided"] / n, 4) if n else None
    return dict(stats)


def rejecting_agents_for(proposal_id: str) -> list[str]:
    with session_scope() as s:
        return [d.agent_id for d in s.scalars(select(AgentDecision).where(
            AgentDecision.proposal_id == proposal_id, AgentDecision.decision != "APPROVE"))]


def track_record(limit: int = 200) -> dict:
    """Outcomes of signals sent in signals-only mode (hypothetical: VX did not execute them)."""
    with session_scope() as s:
        rows = list(s.scalars(select(ShadowTrade).where(ShadowTrade.kind == "signal")
                              .order_by(ShadowTrade.decision_time.desc()).limit(limit)))
        items = [{"id": t.id, "proposal_id": t.proposal_id, "symbol": t.symbol, "direction": t.direction,
                  "strategy": t.strategy, "entry": t.entry_price, "stop_loss": t.stop_loss, "take_profit": t.take_profit,
                  "sent_at": t.decision_time.isoformat(), "status": t.status, "exit": t.exit_price,
                  "exit_time": t.exit_time.isoformat() if t.exit_time else None, "r": r_multiple(t), "data_mode": t.data_mode}
                 for t in rows]
    done = [i for i in items if i["status"] in ("win", "loss", "expired")]
    rs = [i["r"] for i in done if i["r"] is not None]
    wins = sum(1 for i in done if i["status"] == "win" or (i["status"] == "expired" and (i["r"] or 0) > 0))
    return {"label": "HYPOTHETICAL outcomes of notified signals (assumes entry at the signal price; your fills may differ)",
            "total": len(items), "open": len(items) - len(done), "resolved": len(done), "wins": wins,
            "losses": len(done) - wins, "hit_rate": round(wins / len(done) * 100, 1) if done else None,
            "total_r": round(sum(rs), 2) if rs else 0.0, "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
            "items": items}
