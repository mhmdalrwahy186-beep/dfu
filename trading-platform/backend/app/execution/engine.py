"""Trade Execution & Position Management (Agent 18) — deterministic code only.

* An LLM never submits orders. Only proposals with a TRADE consensus reach this code,
  and it re-validates everything immediately before execution.
* Idempotent client order IDs prevent duplicate orders.
* Live trading is disabled by default and additionally requires a recorded
  authorization plus an enabled live broker adapter (none is enabled in this build).
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.base import compute_version_hash
from app.db import session_scope
from app.execution.paper import FillResult, PaperBroker
from app.execution.portfolio import equity, get_paper_account, open_positions, reconcile, roll_day
from app.market.types import OrderBook, SymbolRules
from app.models import EquitySnapshot, ExecutedTrade, Order, Position, TradeProposal
from app.services import state
from app.services.events import bus

log = logging.getLogger(__name__)


class ExecutionRefused(RuntimeError):
    pass


class ExecutionEngine:
    def __init__(self, settings, notifier=None, broker: PaperBroker | None = None):
        self.settings = settings
        self.notifier = notifier
        self.broker = broker or PaperBroker(taker_fee_pct=state.risk_config().taker_fee_pct)

    # ------------------------------------------------------------------ pre-trade gate
    def preflight(self, proposal: TradeProposal, current_price: float | None, atr: float | None,
                  now: datetime | None = None) -> list[str]:
        now = now or datetime.now(UTC)
        problems = []
        if state.kill_switch_active():
            problems.append("kill switch active")
        if self.settings.trading_mode != "paper":
            auth = state.live_authorization()
            if not (self.settings.live_trading_enabled and auth.get("authorized")):
                problems.append("live trading not authorized")
            problems.append("no live broker adapter is enabled in this build")
        if proposal.status != "approved":
            problems.append(f"proposal status is {proposal.status}, not approved")
        if proposal.expires_at.replace(tzinfo=proposal.expires_at.tzinfo or UTC) <= now:
            problems.append("proposal expired")
        expected = compute_version_hash(proposal.symbol, proposal.direction, proposal.entry_price, proposal.stop_loss,
                                        proposal.take_profit, proposal.quantity, proposal.snapshot_id, proposal.strategy)
        if expected != proposal.version_hash:
            problems.append("proposal was modified after approval")
        if current_price is None:
            problems.append("no current price at execution time")
        elif atr:
            drift = abs(current_price - proposal.entry_price)
            if drift > 0.25 * atr or drift / proposal.entry_price > 0.004:
                problems.append(f"material price change since approval ({drift / proposal.entry_price:.3%}); re-evaluation required")
            if proposal.direction == "long" and current_price <= proposal.stop_loss:
                problems.append("price already at/below stop-loss")
        return problems

    # ------------------------------------------------------------------ entry
    async def execute(self, proposal_id: str, book: OrderBook | None, rules: SymbolRules | None,
                      current_price: float | None, atr: float | None) -> dict:
        with session_scope() as s:
            prop = s.get(TradeProposal, proposal_id)
            if prop is None:
                raise ExecutionRefused("unknown proposal")
            problems = self.preflight(prop, current_price, atr)
            if problems:
                prop.status = "superseded" if any("material" in p for p in problems) else "blocked"
                prop.risk_checks = {**(prop.risk_checks or {}), "execution_preflight": problems}
                bus.publish("execution.refused", {"proposal_id": proposal_id, "reasons": problems})
                return {"executed": False, "reasons": problems}
            acct = get_paper_account(s, self.settings.paper_starting_balance)
            side = "buy" if prop.direction == "long" else "sell"
            coid = f"{prop.id}:{prop.version_hash[:12]}:entry"
            if s.scalar(select(Order.id).where(Order.client_order_id == coid)):
                return {"executed": False, "reasons": ["duplicate order prevented (idempotency key exists)"]}
            order = Order(account_id=acct.id, proposal_id=prop.id, client_order_id=coid, symbol=prop.symbol, side=side,
                          order_type="market", purpose="entry", quantity=prop.quantity, status="new", mode="paper")
            s.add(order)
            try:
                s.flush()
            except IntegrityError:
                s.rollback()
                return {"executed": False, "reasons": ["duplicate order prevented (unique constraint)"]}
            res = self.broker.market_order(side, prop.quantity, book, rules, acct.cash_balance)
            self._apply_fill(s, order, res)
            if res.status == "rejected":
                prop.status = "blocked"
                s.flush()
                bus.publish("order", {"id": order.id, "status": "rejected", "reason": res.reject_reason})
                return {"executed": False, "reasons": [f"order rejected: {res.reject_reason}"]}
            qty, avg, fees = res.filled_qty, res.avg_price, res.fees
            if side == "buy":
                acct.cash_balance -= qty * avg + fees
            else:
                acct.cash_balance += qty * avg - fees
            pos = Position(account_id=acct.id, proposal_id=prop.id, symbol=prop.symbol, side=prop.direction,
                           strategy=prop.strategy, quantity=qty, entry_price=avg, stop_loss=prop.stop_loss,
                           take_profit=prop.take_profit, fees=fees, data_mode=prop.data_mode, mode="paper",
                           last_price=avg, entry_reason=f"Unanimous consensus on proposal {prop.id} v{prop.version} ({prop.strategy})")
            s.add(pos)
            s.flush()
            order.position_id = pos.id
            exit_side = "sell" if side == "buy" else "buy"
            for purpose, kind, px in (("stop_loss", "stop", prop.stop_loss), ("take_profit", "limit", prop.take_profit)):
                s.add(Order(account_id=acct.id, proposal_id=prop.id, position_id=pos.id,
                            client_order_id=f"{prop.id}:{prop.version_hash[:12]}:{purpose}", symbol=prop.symbol,
                            side=exit_side, order_type=kind, purpose=purpose, quantity=qty,
                            stop_price=px if kind == "stop" else None, limit_price=px if kind == "limit" else None,
                            status="new", mode="paper"))
            prop.status = "executed"
            result = {"executed": True, "position_id": pos.id, "filled_qty": qty, "avg_price": avg, "fees": fees,
                      "partial": res.status == "partially_filled", "data_mode": prop.data_mode}
        bus.publish("position.opened", result)
        if self.notifier:
            await self.notifier.notify("position_opened", f"Paper position opened: {prop.symbol} {prop.direction}",
                                       f"Qty {qty:.8g} @ {avg:.8g}, SL {prop.stop_loss:.8g}, TP {prop.take_profit:.8g}. "
                                       f"Data: {prop.data_mode}. Simulated funds — not real earnings.")
        return result

    @staticmethod
    def _apply_fill(s: Session, order: Order, res: FillResult) -> None:
        if res.status == "rejected":
            order.status, order.reject_reason = "rejected", res.reject_reason
            return
        order.filled_qty, order.avg_fill_price, order.fees = res.filled_qty, res.avg_price, res.fees
        # IOC semantics: unfilled remainder of a partially filled market order is cancelled
        order.status = "filled" if res.status == "filled" else "partially_filled"
        for f in res.fills:
            s.add(ExecutedTrade(order_id=order.id, account_id=order.account_id, symbol=order.symbol, side=order.side,
                                quantity=f.quantity, price=f.price, fee=f.fee, slippage=f.slippage, mode=order.mode))

    # ------------------------------------------------------------------ position management
    async def manage(self, prices: dict[str, dict], books: dict[str, OrderBook] | None = None) -> list[dict]:
        """Check stop-loss / take-profit for every open paper position. prices: symbol -> {bid, ask, last}."""
        events = []
        books = books or {}
        with session_scope() as s:
            acct = get_paper_account(s, self.settings.paper_starting_balance)
            for pos in open_positions(s, acct.id):
                q = prices.get(pos.symbol)
                if not q:
                    continue
                last = q["last"]
                pos.last_price = last
                long = pos.side == "long"
                exit_px_ref = q.get("bid") or last if long else q.get("ask") or last
                hit = None
                if (long and exit_px_ref <= pos.stop_loss) or (not long and exit_px_ref >= pos.stop_loss):
                    hit = "stop_loss"
                elif (long and exit_px_ref >= pos.take_profit) or (not long and exit_px_ref <= pos.take_profit):
                    hit = "take_profit"
                if hit:
                    events.append(self._close(s, acct, pos, hit, last, books.get(pos.symbol)))
            eq = equity(acct, open_positions(s, acct.id), {k: v["last"] for k, v in prices.items()})
            roll_day(acct, eq)
        for e in events:
            bus.publish("position.closed", e)
            if self.notifier:
                cat = "stop_loss" if e["reason"] == "stop_loss" else "take_profit"
                await self.notifier.notify(cat, f"Paper {e['reason'].replace('_', ' ')}: {e['symbol']}",
                                           f"Exit {e['exit_price']:.8g}, P&L {e['pnl']:+.4f} (simulated).")
        return events

    def _close(self, s: Session, acct, pos: Position, reason: str, last: float, book: OrderBook | None) -> dict:
        side = "sell" if pos.side == "long" else "buy"
        if reason == "take_profit":
            res = self.broker.limit_fill(pos.quantity, pos.take_profit)
        elif reason == "stop_loss":
            res = self.broker.stop_fill(side, pos.quantity, pos.stop_loss, book, last)
        else:
            res = self.broker.market_order(side, pos.quantity, book, None, float("inf"), reduce_only=True)
            if not res.fills:
                res = self.broker.stop_fill(side, pos.quantity, last, None, last)
        order = s.scalar(select(Order).where(Order.position_id == pos.id, Order.purpose == reason, Order.status == "new"))
        if order is None:
            order = Order(account_id=acct.id, proposal_id=pos.proposal_id, position_id=pos.id,
                          client_order_id=f"{pos.id}:{reason}:{int(datetime.now(UTC).timestamp())}", symbol=pos.symbol,
                          side=side, order_type="market", purpose="exit", quantity=pos.quantity, status="new", mode="paper")
            s.add(order)
            s.flush()
        self._apply_fill(s, order, res)
        for sib in s.scalars(select(Order).where(Order.position_id == pos.id, Order.status == "new", Order.id != order.id)):
            sib.status = "cancelled"
        qty, px, fee = res.filled_qty, res.avg_price, res.fees
        if pos.side == "long":
            acct.cash_balance += qty * px - fee
            pnl = qty * (px - pos.entry_price) - pos.fees - fee
        else:
            acct.cash_balance -= qty * px + fee
            pnl = qty * (pos.entry_price - px) - pos.fees - fee
        pos.status, pos.closed_at, pos.exit_price = "closed", datetime.now(UTC), px
        pos.realized_pnl, pos.fees, pos.exit_reason = pnl, pos.fees + fee, reason
        return {"position_id": pos.id, "symbol": pos.symbol, "reason": reason, "exit_price": px, "pnl": pnl}

    async def close_position(self, position_id: str, price: float, book: OrderBook | None, reason: str = "manual") -> dict:
        with session_scope() as s:
            acct = get_paper_account(s, self.settings.paper_starting_balance)
            pos = s.get(Position, position_id)
            if not pos or pos.status != "open":
                raise ExecutionRefused("position not open")
            evt = self._close(s, acct, pos, reason, price, book)
        bus.publish("position.closed", evt)
        return evt

    def cancel_pending_entries(self) -> int:
        with session_scope() as s:
            rows = list(s.scalars(select(Order).where(Order.purpose == "entry", Order.status.in_(["new", "partially_filled"]),
                                                      Order.filled_qty == 0)))
            for o in rows:
                o.status = "cancelled"
            return len(rows)

    def snapshot_equity(self, prices: dict[str, float]) -> dict:
        with session_scope() as s:
            acct = get_paper_account(s, self.settings.paper_starting_balance)
            pos = open_positions(s, acct.id)
            eq = equity(acct, pos, prices)
            s.add(EquitySnapshot(account_id=acct.id, equity=eq, cash=acct.cash_balance,
                                 exposure=sum(p.quantity * prices.get(p.symbol, p.entry_price) for p in pos)))
            return {"equity": eq, "reconciliation": reconcile(s, acct)}

    def reset_paper_account(self, starting_balance: float) -> dict:
        with session_scope() as s:
            acct = get_paper_account(s, self.settings.paper_starting_balance)
            for o in s.scalars(select(Order).where(Order.account_id == acct.id, Order.status == "new")):
                o.status = "cancelled"
            for p in open_positions(s, acct.id):
                p.status, p.exit_reason, p.closed_at = "closed", "account reset (no fill simulated)", datetime.now(UTC)
                p.realized_pnl = 0.0
            acct.is_active = False
            new = get_paper_account(s, starting_balance)
            return {"account_id": new.id, "starting_balance": starting_balance}
