"""Execution routing: venue and mode.

Venues
* internal_paper : internal paper broker (virtual funds)
* mt5            : MetaTrader 5 DEMO account via the Windows bridge
* signals        : signals only - every unanimous TRADE is sent as a notification (Telegram/in-app)
                   and tracked hypothetically; VX executes nothing.
Modes (internal_paper / mt5 only)
* auto   : a unanimous TRADE is executed immediately (after re-validation).
* manual : a unanimous TRADE becomes a pending signal; the user presses Execute or Dismiss
           before the approval expires. Execution still re-validates everything.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select

from app import indicators as ind
from app.db import session_scope
from app.execution.portfolio import get_paper_account, open_positions, portfolio_state
from app.models import Position, TradeProposal
from app.risk import PortfolioState
from app.services import shadow, state
from app.services.events import bus

VENUES = ("internal_paper", "mt5", "signals")
MODES = ("auto", "manual")
DEFAULT = {"venue": "internal_paper", "mode": "auto"}


def execution_settings() -> dict:
    return {**DEFAULT, **state.get_state("execution", {})}


def set_execution_settings(venue: str, mode: str, settings, user_id: str | None) -> dict:
    if venue not in VENUES or mode not in MODES:
        raise ValueError("invalid venue or mode")
    if venue == "mt5" and settings.market_data_provider != "mt5":
        raise ValueError("MT5 execution requires MARKET_DATA_PROVIDER=mt5 so analysis uses the same broker prices")
    if venue == "signals":
        mode = "manual"  # signals are never executed by the platform; auto/manual does not apply
    new = {"venue": venue, "mode": mode}
    old = execution_settings()
    state.set_state("execution", new)
    state.audit("execution.settings", user_id, details={"old": old, "new": new})
    bus.publish("execution.settings", new)
    return new


class ExecutionRouter:
    def __init__(self, rt):
        self.rt = rt

    @property
    def venue(self) -> str:
        return execution_settings()["venue"]

    @property
    def mode(self) -> str:
        return execution_settings()["mode"]

    def open_positions(self, s) -> list[Position]:
        if self.venue == "signals":
            return []
        if self.venue == "mt5":
            return self.rt.mt5.open_positions(s)
        acct = get_paper_account(s, self.rt.settings.paper_starting_balance)
        return open_positions(s, acct.id)

    def portfolio_state(self, s, prices: dict, correlations: dict | None = None) -> PortfolioState:
        if self.venue == "signals":
            # Size signals for the connected MT5 account when available, otherwise the paper account.
            # A symbol with a still-open signal counts as pending, so the same pair is not signalled twice.
            base = (self.rt.mt5.portfolio(s, correlations) if self.rt.mt5_store.account
                    else portfolio_state(s, get_paper_account(s, self.rt.settings.paper_starting_balance), prices, correlations))
            from app.services import signal_assist

            bal = signal_assist.prefs()["balance"]
            if bal:  # owner-set sizing balance (/balance) - their real broker balance
                base.equity = base.cash = base.equity_peak = base.day_start_equity = bal
            base.open_positions = []
            base.pending_symbols = sorted(set(base.pending_symbols) | set(shadow.open_signal_symbols()))
            return base
        if self.venue == "mt5":
            return self.rt.mt5.portfolio(s, correlations)
        acct = get_paper_account(s, self.rt.settings.paper_starting_balance)
        return portfolio_state(s, acct, prices, correlations)

    # ------------------------------------------------------------------ decisions
    async def on_approved(self, proposal_id: str, symbol: str) -> dict:
        if self.venue == "signals":
            return await self._send_signal(proposal_id, symbol)
        if self.mode == "manual":
            with session_scope() as s:
                p = s.get(TradeProposal, proposal_id)
                p.status = "awaiting_manual"
                exp = p.expires_at if p.expires_at.tzinfo else p.expires_at.replace(tzinfo=UTC)
                info = {"proposal_id": p.id, "symbol": p.symbol, "direction": p.direction, "entry": p.entry_price,
                        "stop_loss": p.stop_loss, "take_profit": p.take_profit, "quantity": p.quantity,
                        "expires_at": exp.isoformat(), "venue": self.venue}
            bus.publish("signal.pending", info)
            tg_text, tg_markup = self.rt.telegram.signal_message(info)
            await self.rt.notifier.notify(
                "opportunity", f"Signal awaiting your confirmation: {symbol} {info['direction'].upper()}",
                f"Entry {info['entry']:.5g}, SL {info['stop_loss']:.5g}, TP {info['take_profit']:.5g}. "
                f"Open the Signals page to Execute or Dismiss before {info['expires_at']} (UTC).",
                telegram_text=tg_text, telegram_markup=tg_markup)
            return {"executed": False, "awaiting_manual": True, **info}
        return await self.execute(proposal_id, symbol)

    async def _send_signal(self, proposal_id: str, symbol: str) -> dict:
        with session_scope() as s:
            p = s.get(TradeProposal, proposal_id)
            p.status = "signaled"
            info = {"proposal_id": p.id, "symbol": p.symbol, "direction": p.direction, "entry": p.entry_price,
                    "stop_loss": p.stop_loss, "take_profit": p.take_profit, "quantity": p.quantity,
                    "reward_risk": p.reward_risk, "max_risk": p.max_risk, "strategy": p.strategy,
                    "venue": "signals", "lots_from_mt5": bool(self.rt.mt5_store.symbols.get(p.symbol)),
                    "account_equity": p.account_equity, "regime": (p.context_summary or {}).get("regime"),
                    "approvals": len(p.required_agents or [])}
            shadow.record_signal(p)
        bus.publish("signal.sent", info)
        tg_text, _ = self.rt.telegram.signal_message(info, buttons=False)
        photo = None
        try:
            import asyncio

            from app.services import signal_assist

            candles = await self.rt.market.get_candles(symbol, "1h", 120)
            side = "BUY" if info["direction"] == "long" else "SELL"
            photo = await asyncio.to_thread(signal_assist.render_chart, candles, info,
                                            f"{signal_assist.broker_symbol(symbol)}  {side}  (1h)")
        except Exception:  # noqa: BLE001 - the chart is a bonus; the signal is sent regardless
            photo = None
        await self.rt.notifier.notify(
            "opportunity", f"Signal: {symbol} {'BUY' if info['direction'] == 'long' else 'SELL'}",
            f"Entry {info['entry']:.5g}, SL {info['stop_loss']:.5g}, TP {info['take_profit']:.5g}, "
            f"R:R {info['reward_risk']:.2f}. Signals-only mode: place the trade yourself if you choose to.",
            telegram_text=tg_text, telegram_photo=photo)
        return {"executed": False, "signaled": True, **info}

    async def confirm(self, proposal_id: str, user_id: str) -> dict:
        with session_scope() as s:
            p = s.get(TradeProposal, proposal_id)
            if p is None or p.status != "awaiting_manual":
                raise ValueError("signal is not awaiting confirmation")
            p.status = "approved"
            symbol = p.symbol
        state.audit("signal.execute", user_id, proposal_id)
        res = await self.execute(proposal_id, symbol)
        bus.publish("signal.resolved", {"proposal_id": proposal_id, "action": "execute", "result": res})
        return res

    async def dismiss(self, proposal_id: str, user_id: str) -> dict:
        with session_scope() as s:
            p = s.get(TradeProposal, proposal_id)
            if p is None or p.status != "awaiting_manual":
                raise ValueError("signal is not awaiting confirmation")
            p.status = "dismissed"
            shadow.record_rejection(p, ["human"], ["dismissed by user"])
        state.audit("signal.dismiss", user_id, proposal_id)
        bus.publish("signal.resolved", {"proposal_id": proposal_id, "action": "dismiss"})
        return {"dismissed": True}

    def expire_manual(self) -> int:
        now, n = datetime.now(UTC), 0
        with session_scope() as s:
            for p in s.scalars(select(TradeProposal).where(TradeProposal.status == "awaiting_manual")):
                exp = p.expires_at if p.expires_at.tzinfo else p.expires_at.replace(tzinfo=UTC)
                if exp <= now:
                    p.status = "expired"
                    shadow.record_rejection(p, ["human_timeout"], ["signal expired without confirmation"])
                    n += 1
        if n:
            bus.publish("signal.resolved", {"action": "expired", "count": n})
        return n

    # ------------------------------------------------------------------ execution
    async def execute(self, proposal_id: str, symbol: str) -> dict:
        if self.venue == "mt5":
            return await self.rt.mt5.queue_open(proposal_id)
        return await self._execute_paper(proposal_id, symbol)

    async def _execute_paper(self, proposal_id: str, symbol: str) -> dict:
        """Re-fetch fresh data (bypassing caches) and hand off to the internal paper execution engine."""
        try:
            prov = self.rt.market.provider
            book, ticker, rules = await asyncio.gather(prov.get_order_book(symbol, 100), prov.get_ticker(symbol),
                                                       prov.get_symbol_rules(symbol))
            candles = await prov.get_candles(symbol, "1h", 100)
            a = ind.arrays(candles)
            atr = float(ind.atr(a["high"], a["low"], a["close"])[-1])
            price = book.best_ask if book.best_ask else ticker.last
        except Exception as exc:  # noqa: BLE001
            with session_scope() as s:
                s.get(TradeProposal, proposal_id).status = "blocked"
            return {"executed": False, "reasons": [f"fresh market data unavailable at execution: {exc}"]}
        return await self.rt.execution.execute(proposal_id, book, rules, price, atr)
