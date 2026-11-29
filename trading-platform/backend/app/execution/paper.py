"""Paper-trading broker: realistic simulation with virtual funds only.

Simulates market/limit orders, order-book walking (partial fills), fees, spread,
slippage, execution latency, minimum order sizes and insufficient-funds rejection.
Virtual balances live in a paper TradingAccount and never touch real funds.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.market.types import OrderBook, SymbolRules
from app.risk import floor_step


@dataclass
class Fill:
    quantity: float
    price: float
    fee: float
    slippage: float  # absolute price difference vs mid


@dataclass
class FillResult:
    status: str  # filled | partially_filled | rejected
    fills: list[Fill]
    reject_reason: str | None = None

    @property
    def filled_qty(self) -> float:
        return sum(f.quantity for f in self.fills)

    @property
    def avg_price(self) -> float | None:
        q = self.filled_qty
        return sum(f.quantity * f.price for f in self.fills) / q if q else None

    @property
    def fees(self) -> float:
        return sum(f.fee for f in self.fills)


class PaperBroker:
    def __init__(self, taker_fee_pct: float = 0.1, maker_fee_pct: float = 0.1, latency_bps: float = 1.0,
                 max_slippage_pct: float = 0.5):
        self.taker = taker_fee_pct / 100
        self.maker = maker_fee_pct / 100
        self.latency_bps = latency_bps  # adverse drift during simulated execution latency
        self.max_slippage = max_slippage_pct / 100

    def market_order(self, side: str, qty: float, book: OrderBook | None, rules: SymbolRules | None,
                     available_cash: float, reduce_only: bool = False) -> FillResult:
        if book is None or book.mid is None:
            return FillResult("rejected", [], "no order book - cannot simulate a fill")
        if rules:
            qty = floor_step(qty, rules.step_size)
            if qty < rules.min_qty:
                return FillResult("rejected", [], f"quantity below minimum {rules.min_qty}")
            if not reduce_only and qty * book.mid < rules.min_notional:
                return FillResult("rejected", [], f"notional below minimum {rules.min_notional}")
        levels = book.asks if side == "buy" else book.bids
        mid = book.mid
        limit = mid * (1 + self.max_slippage) if side == "buy" else mid * (1 - self.max_slippage)
        drift = 1 + self.latency_bps / 10000 if side == "buy" else 1 - self.latency_bps / 10000
        remaining, fills = qty, []
        for price, size in levels:
            px = price * drift
            if (side == "buy" and px > limit) or (side == "sell" and px < limit):
                break
            take = min(remaining, size)
            if take <= 0:
                break
            fills.append(Fill(take, px, take * px * self.taker, abs(px - mid)))
            remaining -= take
            if remaining <= 1e-12:
                break
        if not fills:
            return FillResult("rejected", [], "no liquidity within slippage limit")
        cost = sum(f.quantity * f.price + f.fee for f in fills)
        if side == "buy" and not reduce_only and cost > available_cash + 1e-9:
            return FillResult("rejected", [], f"insufficient funds: need {cost:.4f}, available {available_cash:.4f}")
        status = "filled" if remaining <= 1e-12 else "partially_filled"
        return FillResult(status, fills)

    def stop_fill(self, side: str, qty: float, stop_price: float, book: OrderBook | None, last: float) -> FillResult:
        """Stop-market exit. In a gap, fills at the (worse) market, not at the stop price."""
        if book is not None and book.mid:
            res = self.market_order(side, qty, book, None, float("inf"), reduce_only=True)
            if res.fills:
                return res
        px = min(stop_price, last) if side == "sell" else max(stop_price, last)
        px *= (1 - self.latency_bps / 10000) if side == "sell" else (1 + self.latency_bps / 10000)
        return FillResult("filled", [Fill(qty, px, qty * px * self.taker, abs(px - stop_price))])

    def limit_fill(self, qty: float, limit_price: float) -> FillResult:
        return FillResult("filled", [Fill(qty, limit_price, qty * limit_price * self.maker, 0.0)])
