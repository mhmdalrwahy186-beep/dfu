"""MT5 execution through the bridge (Agent 18 for the MT5 venue).

Safety rules, enforced here AND again inside the bridge:
* Orders are only queued for a DEMO account (MT5 trade_mode 0). Real/contest accounts are refused.
* Every order carries stop-loss and take-profit, so protection lives at the broker even if
  the platform or the bridge goes offline.
* Re-validation right before queuing: kill switch, approval expiry, version hash, bridge online,
  AutoTrading enabled, fresh quote, price drift, broker stop distance, lot limits.
* Idempotent: one client order id per proposal version; the bridge checks the order comment
  before sending, and positions it opened but never reported are adopted, not duplicated.
"""
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import indicators as ind
from app.agents.base import compute_version_hash
from app.db import session_scope
from app.models import BridgeCommand, ExecutedTrade, Order, Position, TradeProposal, TradingAccount
from app.mt5.store import BridgeStore
from app.risk import PortfolioState
from app.services import state
from app.services.events import bus

DEAL_ENTRY_OUT = (1, 3)
DEAL_REASONS = {4: "stop_loss", 5: "take_profit", 6: "stop_out"}


def _decimals(step: float) -> int:
    return max(0, -int(math.floor(math.log10(step)))) if 0 < step < 1 else 0


def lots_for(quantity_units: float, info: dict) -> float:
    cs = float(info.get("trade_contract_size", 1))
    step = float(info.get("volume_step", 0.01))
    lots = math.floor(quantity_units / cs / step + 1e-9) * step
    return round(lots, _decimals(step))


class MT5Executor:
    def __init__(self, settings, store: BridgeStore, notifier=None):
        self.settings = settings
        self.store = store
        self.notifier = notifier

    # ------------------------------------------------------------------ account
    def account_row(self, s) -> TradingAccount:
        acct = s.scalar(select(TradingAccount).where(TradingAccount.mode == "mt5_demo", TradingAccount.is_active.is_(True)))
        info = self.store.account or {}
        eq = float(info.get("equity") or 0)
        if not acct:
            bal = float(info.get("balance") or 0)
            acct = TradingAccount(name=f"MT5 {info.get('server', '')}".strip(), mode="mt5_demo",
                                  base_currency=info.get("currency", "USD"), starting_balance=bal, cash_balance=bal,
                                  equity_peak=eq or bal, day_start_equity=eq or bal,
                                  day_start_date=datetime.now(UTC).date().isoformat())
            s.add(acct)
            s.flush()
        if info:
            acct.cash_balance = float(info.get("balance") or acct.cash_balance)
            today = datetime.now(UTC).date().isoformat()
            if acct.day_start_date != today:
                acct.day_start_date, acct.day_start_equity = today, eq
            if eq > acct.equity_peak:
                acct.equity_peak = eq
        return acct

    def open_positions(self, s) -> list[Position]:
        return list(s.scalars(select(Position).where(Position.mode == "mt5_demo", Position.status == "open")))

    def portfolio(self, s, correlations: dict | None = None) -> PortfolioState:
        info = self.store.account
        if not info:
            return PortfolioState(0.0, 0.0, 1.0, 1.0, [], correlations or {})
        acct = self.account_row(s)
        eq = float(info.get("equity") or 0)
        pos = self.open_positions(s)
        pending = list(s.scalars(select(BridgeCommand.payload).where(BridgeCommand.kind == "open",
                                                                      BridgeCommand.status.in_(["pending", "sent"]))))
        # No leverage: total notional is capped by equity (cash = equity for CFD accounts).
        return PortfolioState(
            equity=eq, cash=eq, equity_peak=acct.equity_peak, day_start_equity=acct.day_start_equity,
            open_positions=[{"symbol": p.symbol, "side": p.side, "notional": p.quantity * (p.last_price or p.entry_price),
                             "risk": p.quantity * abs(p.entry_price - p.stop_loss)} for p in pos],
            correlations=correlations or {}, pending_symbols=[c.get("symbol") for c in pending])

    # ------------------------------------------------------------------ preflight
    def _atr(self, symbol: str) -> float | None:
        cs = [c for c in self.store.candles.get((symbol, "1h"), []) if c.closed]
        if len(cs) < 20:
            return None
        a = ind.arrays(cs)
        return float(ind.atr(a["high"], a["low"], a["close"])[-1])

    def preflight(self, prop: TradeProposal, now: datetime | None = None) -> tuple[list[str], dict]:
        now = now or datetime.now(UTC)
        p: list[str] = []
        if state.kill_switch_active():
            p.append("kill switch active")
        if prop.status != "approved":
            p.append(f"proposal status is {prop.status}, not approved")
        exp = prop.expires_at if prop.expires_at.tzinfo else prop.expires_at.replace(tzinfo=UTC)
        if exp <= now:
            p.append("approval expired")
        if compute_version_hash(prop.symbol, prop.direction, prop.entry_price, prop.stop_loss, prop.take_profit,
                                prop.quantity, prop.snapshot_id, prop.strategy) != prop.version_hash:
            p.append("proposal was modified after approval")
        if not self.store.online():
            return [*p, "MT5 bridge offline"], {}
        mode = self.store.account_mode()
        if mode != "DEMO":
            p.append(f"MT5 account mode is {mode}: only DEMO accounts are allowed (live trading is disabled)")
        if not (self.store.terminal or {}).get("trade_allowed"):
            p.append("AutoTrading (Algo Trading) is disabled in the MT5 terminal")
        info = self.store.symbols.get(prop.symbol)
        if not info:
            return [*p, f"{prop.symbol} is not streamed by the bridge"], {}
        acct_ccy = (self.store.account or {}).get("currency")
        if info.get("currency_profit") != acct_ccy:
            p.append(f"profit currency {info.get('currency_profit')} differs from account currency {acct_ccy} "
                     "(currency conversion is not supported; use an account in the profit currency)")
        age = self.store.tick_age(prop.symbol, now)
        if age is None or age > 60:
            p.append("MT5 quote is stale (market closed or no ticks)")
        tick = self.store.ticks.get(prop.symbol, {})
        long = prop.direction == "long"
        price = float(tick.get("ask" if long else "bid") or 0)
        if price <= 0:
            return [*p, "no executable MT5 price"], {}
        atr = self._atr(prop.symbol)
        drift = abs(price - prop.entry_price)
        if (atr and drift > 0.25 * atr) or drift / prop.entry_price > 0.004:
            p.append(f"material price change since approval ({drift / prop.entry_price:.3%}); re-evaluation required")
        if (long and price <= prop.stop_loss) or (not long and price >= prop.stop_loss):
            p.append("price already beyond stop-loss")
        min_dist = float(info.get("trade_stops_level", 0)) * float(info.get("point", 0))
        if min_dist and (abs(price - prop.stop_loss) < min_dist or abs(prop.take_profit - price) < min_dist):
            p.append(f"stop-loss/take-profit closer than broker minimum distance ({min_dist})")
        lots = lots_for(prop.quantity, info)
        if lots < float(info.get("volume_min", 0.01)):
            p.append(f"risk-limited size {lots} lots is below broker minimum {info.get('volume_min')} lots "
                     "(account too small for the 0.5% risk rule on this symbol)")
        if lots > float(info.get("volume_max", 1e9)):
            p.append(f"size {lots} lots exceeds broker maximum {info.get('volume_max')}")
        return p, {"lots": lots, "price": price, "digits": int(info.get("digits", 2)), "info": info}

    # ------------------------------------------------------------------ open
    async def queue_open(self, proposal_id: str) -> dict:
        with session_scope() as s:
            prop = s.get(TradeProposal, proposal_id)
            if prop is None:
                return {"executed": False, "reasons": ["unknown proposal"]}
            problems, calc = self.preflight(prop)
            if problems:
                prop.status = "superseded" if any("material" in x for x in problems) else "blocked"
                prop.risk_checks = {**(prop.risk_checks or {}), "execution_preflight": problems}
                bus.publish("execution.refused", {"proposal_id": proposal_id, "venue": "mt5", "reasons": problems})
                return {"executed": False, "venue": "mt5", "reasons": problems}
            coid = f"{prop.id}:{prop.version_hash[:12]}:entry"
            if s.scalar(select(Order.id).where(Order.client_order_id == coid)):
                return {"executed": False, "venue": "mt5", "reasons": ["duplicate order prevented (idempotency key exists)"]}
            acct = self.account_row(s)
            info, d = calc["info"], calc["digits"]
            side = "buy" if prop.direction == "long" else "sell"
            units = calc["lots"] * float(info.get("trade_contract_size", 1))
            order = Order(account_id=acct.id, proposal_id=prop.id, client_order_id=coid, symbol=prop.symbol, side=side,
                          order_type="market", purpose="entry", quantity=units, stop_price=prop.stop_loss,
                          status="queued", mode="mt5_demo")
            s.add(order)
            s.flush()
            cmd = BridgeCommand(kind="open", proposal_id=prop.id, order_id=order.id, expires_at=datetime.now(UTC) + timedelta(seconds=60),
                                payload={"symbol": prop.symbol, "broker_symbol": info.get("broker_symbol", prop.symbol), "side": side,
                                         "volume": calc["lots"], "sl": round(prop.stop_loss, d), "tp": round(prop.take_profit, d),
                                         "reference_price": calc["price"], "max_price_drift_pct": 0.4, "deviation_points": 20,
                                         "magic": self.settings.mt5_magic, "comment": f"aegis:{prop.id[:12]}",
                                         "client_order_id": coid, "require_demo": True})
            s.add(cmd)
            prop.status = "executing"
            s.flush()
            out = {"executed": False, "queued": True, "venue": "mt5", "command_id": cmd.id, "lots": calc["lots"],
                   "symbol": prop.symbol, "side": side}
        bus.publish("order", {**out, "status": "queued"})
        return out

    # ------------------------------------------------------------------ bridge results
    def _open_position(self, s, prop: TradeProposal, order: Order | None, result: dict) -> Position:
        info = self.store.symbols.get(prop.symbol, {})
        cs = float(info.get("trade_contract_size", 1))
        qty = float(result.get("volume", 0)) * cs
        price = float(result.get("price") or prop.entry_price)
        fee = abs(float(result.get("commission") or 0))
        acct = self.account_row(s)
        pos = Position(account_id=acct.id, proposal_id=prop.id, symbol=prop.symbol, side=prop.direction, strategy=prop.strategy,
                       quantity=qty, entry_price=price, stop_loss=prop.stop_loss, take_profit=prop.take_profit, fees=fee,
                       data_mode="LIVE", mode="mt5_demo", broker_ref=str(result.get("position_ticket")), last_price=price,
                       entry_reason=f"Unanimous consensus on proposal {prop.id} v{prop.version} ({prop.strategy}) - MT5 demo")
        s.add(pos)
        s.flush()
        if order:
            order.status, order.filled_qty, order.avg_fill_price, order.fees = "filled", qty, price, fee
            order.broker_order_id, order.position_id = str(result.get("order_ticket") or ""), pos.id
            s.add(ExecutedTrade(order_id=order.id, account_id=order.account_id, symbol=order.symbol, side=order.side,
                                quantity=qty, price=price, fee=fee, slippage=abs(price - float(result.get("reference_price") or price)),
                                mode="mt5_demo"))
        prop.status = "executed"
        return pos

    async def handle_result(self, command_id: str, result: dict) -> dict:
        with session_scope() as s:
            cmd = s.get(BridgeCommand, command_id)
            if cmd is None:
                return {"ok": False, "error": "unknown command"}
            if cmd.status in ("done", "failed", "cancelled", "expired"):
                return {"ok": True, "status": cmd.status, "note": "already processed"}
            ok = bool(result.get("ok"))
            cmd.result, cmd.status, cmd.completed_at = result, "done" if ok else "failed", datetime.now(UTC)
            evt: dict = {"command_id": cmd.id, "kind": cmd.kind, "ok": ok}
            if cmd.kind == "open":
                prop = s.get(TradeProposal, cmd.proposal_id)
                order = s.get(Order, cmd.order_id) if cmd.order_id else None
                if ok and prop:
                    pos = self._open_position(s, prop, order, {**result, "reference_price": cmd.payload.get("reference_price")})
                    evt.update(position_id=pos.id, symbol=pos.symbol, side=pos.side, price=pos.entry_price, lots=result.get("volume"))
                else:
                    if order:
                        order.status, order.reject_reason = "rejected", f"{result.get('retcode')}: {result.get('message')}"[:500]
                    if prop:
                        prop.status = "blocked"
                    evt.update(reason=f"{result.get('retcode')}: {result.get('message')}")
        bus.publish("position.opened" if ok and cmd.kind == "open" else "order", evt)
        if self.notifier and cmd.kind == "open":
            if ok:
                await self.notifier.notify("position_opened", f"MT5 demo position opened: {evt.get('symbol')} {evt.get('side')}",
                                           f"{evt.get('lots')} lots @ {evt.get('price')} with SL/TP at the broker. Demo funds.")
            else:
                await self.notifier.notify("agent_failure", "MT5 order rejected", str(evt.get("reason")), "warning")
        return {"ok": True, **evt}

    # ------------------------------------------------------------------ reconciliation
    def reconcile(self) -> tuple[list[dict], list[dict]]:
        """Sync internal MT5 positions with the bridge. Returns (closed_events, unexpected_positions)."""
        if not self.store.online():
            return [], []
        magic = self.settings.mt5_magic
        live = {str(p["ticket"]): p for p in self.store.positions if int(p.get("magic", 0)) == magic}
        closed, unexpected = [], []
        with session_scope() as s:
            for pos in self.open_positions(s):
                bp = live.get(pos.broker_ref or "")
                if bp:
                    pos.last_price = float(bp.get("price_current") or pos.last_price or pos.entry_price)
                    continue
                deals = [d for d in self.store.deals if str(d.get("position_id")) == pos.broker_ref]
                outs = [d for d in deals if int(d.get("entry", 0)) in DEAL_ENTRY_OUT]
                if not outs:
                    continue  # wait for deal history; never guess an exit
                last = max(outs, key=lambda d: d.get("time", 0))
                pnl = sum(float(d.get("profit", 0)) + float(d.get("commission", 0)) + float(d.get("swap", 0)) + float(d.get("fee", 0))
                          for d in deals)
                fees = sum(abs(float(d.get("commission", 0))) + abs(float(d.get("fee", 0))) for d in deals)
                pos.status, pos.exit_price, pos.realized_pnl, pos.fees = "closed", float(last["price"]), pnl, fees
                pos.closed_at = datetime.fromtimestamp(int(last.get("time", 0)), UTC)
                pos.exit_reason = DEAL_REASONS.get(int(last.get("reason", -1)), "closed_at_broker")
                for o in s.scalars(select(Order).where(Order.position_id == pos.id, Order.status == "new")):
                    o.status = "cancelled"
                closed.append({"position_id": pos.id, "symbol": pos.symbol, "reason": pos.exit_reason,
                               "exit_price": pos.exit_price, "pnl": pnl})
            known = set(s.scalars(select(Position.broker_ref).where(Position.mode == "mt5_demo")))
            for ticket, bp in live.items():
                if ticket in known:
                    continue
                comment = str(bp.get("comment", ""))
                prop = None
                if comment.startswith("aegis:"):
                    prop = s.scalar(select(TradeProposal).where(TradeProposal.id.startswith(comment[6:]),
                                                                TradeProposal.status == "executing"))
                if prop:  # opened by us but the result never arrived: adopt instead of duplicating
                    order = s.scalar(select(Order).where(Order.proposal_id == prop.id, Order.purpose == "entry"))
                    self._open_position(s, prop, order, {"volume": bp.get("volume"), "price": bp.get("price_open"),
                                                         "position_ticket": ticket})
                    for c in s.scalars(select(BridgeCommand).where(BridgeCommand.proposal_id == prop.id,
                                                                    BridgeCommand.status.in_(["pending", "sent"]))):
                        c.status, c.completed_at = "done", datetime.now(UTC)
                else:
                    unexpected.append({"ticket": ticket, "symbol": bp.get("symbol"), "volume": bp.get("volume")})
        return closed, unexpected

    def expire_commands(self) -> int:
        now = datetime.now(UTC)
        n = 0
        with session_scope() as s:
            for c in s.scalars(select(BridgeCommand).where(BridgeCommand.status == "pending")):
                exp = c.expires_at if c.expires_at.tzinfo else c.expires_at.replace(tzinfo=UTC)
                if exp > now:
                    continue
                c.status, c.completed_at = "expired", now
                if c.order_id and (o := s.get(Order, c.order_id)):
                    o.status = "expired"
                if c.proposal_id and (p := s.get(TradeProposal, c.proposal_id)) and p.status == "executing":
                    p.status = "blocked"
                n += 1
        return n

    def cancel_pending(self) -> int:
        n = 0
        with session_scope() as s:
            for c in s.scalars(select(BridgeCommand).where(BridgeCommand.status == "pending", BridgeCommand.kind == "open")):
                c.status, c.completed_at = "cancelled", datetime.now(UTC)
                if c.order_id and (o := s.get(Order, c.order_id)):
                    o.status = "cancelled"
                if c.proposal_id and (p := s.get(TradeProposal, c.proposal_id)):
                    p.status = "blocked"
                n += 1
        return n

    def queue_close_all(self, reason: str = "emergency_close") -> int:
        n = 0
        with session_scope() as s:
            for pos in self.open_positions(s):
                info = self.store.symbols.get(pos.symbol, {})
                s.add(BridgeCommand(kind="close", position_id=pos.id, expires_at=datetime.now(UTC) + timedelta(minutes=5),
                                    payload={"ticket": int(pos.broker_ref), "symbol": pos.symbol,
                                             "broker_symbol": info.get("broker_symbol", pos.symbol),
                                             "side": "sell" if pos.side == "long" else "buy",
                                             "volume": lots_for(pos.quantity, info) if info else None,
                                             "magic": self.settings.mt5_magic, "deviation_points": 50, "reason": reason}))
                n += 1
        return n

    def summary(self) -> dict:
        info = self.store.account or {}
        with session_scope() as s:
            acct = self.account_row(s) if info else None
            pos = self.open_positions(s)
            closed = list(s.scalars(select(Position).where(Position.mode == "mt5_demo", Position.status == "closed")))
            eq = float(info.get("equity") or 0)
            now = datetime.now(UTC)

            def since(days):
                return sum(p.realized_pnl or 0 for p in closed if p.closed_at and
                           (p.closed_at if p.closed_at.tzinfo else p.closed_at.replace(tzinfo=UTC)) >= now - timedelta(days=days))

            exposure = sum(p.quantity * (p.last_price or p.entry_price) for p in pos)
            return {
                "account_id": acct.id if acct else None, "mode": "mt5_demo", "currency": info.get("currency", "USD"),
                "starting_balance": acct.starting_balance if acct else None, "cash_balance": info.get("balance"),
                "available_balance": info.get("margin_free"), "equity": eq,
                "unrealized_pnl": sum(float(p.get("profit", 0)) for p in self.store.positions
                                      if int(p.get("magic", 0)) == self.settings.mt5_magic),
                "daily_pnl": eq - acct.day_start_equity if acct else None,
                "daily_pnl_pct": round((eq / acct.day_start_equity - 1) * 100, 4) if acct and acct.day_start_equity else 0,
                "weekly_realized_pnl": round(since(7), 6), "monthly_realized_pnl": round(since(30), 6),
                "total_return_pct": round((eq / acct.starting_balance - 1) * 100, 4) if acct and acct.starting_balance else 0,
                "open_positions": len(pos), "closed_positions": len(closed),
                "max_drawdown_pct": round((1 - eq / acct.equity_peak) * 100, 4) if acct and acct.equity_peak else 0,
                "current_drawdown_pct": round((1 - eq / acct.equity_peak) * 100, 4) if acct and acct.equity_peak else 0,
                "exposure": exposure, "exposure_pct": round(exposure / eq * 100, 3) if eq else 0,
                "is_simulated_funds": True, "funds_label": "MT5 DEMO account funds (not real money)",
                "bridge_online": self.store.online(), "account_mode": self.store.account_mode(),
            }
