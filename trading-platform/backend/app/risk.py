"""Deterministic Risk Management Engine (absolute veto authority).

All calculations are plain arithmetic: no model, no LLM. Limits can be configured
only within hard-coded safe bounds. Leverage and borrowing are permanently disabled.
Stop-losses do not guarantee a maximum loss (gaps, illiquidity, execution failure).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from app.market.types import OrderBook, SymbolRules

SAFE_BOUNDS = {
    "risk_per_trade_pct": (0.05, 1.0),
    "max_daily_loss_pct": (0.5, 5.0),
    "max_drawdown_pct": (1.0, 15.0),
    "min_reward_risk": (1.5, 5.0),
    "max_positions": (1, 10),
    "max_portfolio_exposure_pct": (10.0, 100.0),
    "max_position_pct": (5.0, 50.0),
    "max_correlated_positions": (1, 5),
    "correlation_threshold": (0.5, 0.95),
    "taker_fee_pct": (0.0, 1.0),
    "max_spread_pct": (0.01, 1.0),
    "max_slippage_pct": (0.01, 1.0),
}


@dataclass
class RiskConfig:
    risk_per_trade_pct: float = 0.5
    max_daily_loss_pct: float = 2.0
    max_drawdown_pct: float = 5.0
    min_reward_risk: float = 2.0
    max_positions: int = 3
    max_portfolio_exposure_pct: float = 60.0
    max_position_pct: float = 30.0
    max_correlated_positions: int = 2
    correlation_threshold: float = 0.8
    taker_fee_pct: float = 0.1
    max_spread_pct: float = 0.1
    max_slippage_pct: float = 0.15
    allow_short: bool = False
    # Immutable safety settings
    leverage: int = field(default=1, init=False)
    auto_borrow: bool = field(default=False, init=False)

    @classmethod
    def from_dict(cls, d: dict | None) -> RiskConfig:
        d = d or {}
        cfg = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k not in ("leverage", "auto_borrow")})
        cfg.validate()
        return cfg

    def validate(self) -> None:
        for k, (lo, hi) in SAFE_BOUNDS.items():
            v = getattr(self, k)
            if not (lo <= v <= hi):
                raise ValueError(f"{k}={v} outside safe bounds [{lo}, {hi}]")
        if self.leverage != 1 or self.auto_borrow:
            raise ValueError("leverage and borrowing are permanently disabled")

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class PortfolioState:
    equity: float
    cash: float
    equity_peak: float
    day_start_equity: float
    open_positions: list[dict]  # {"symbol", "side", "notional", "risk"}
    correlations: dict[str, float] = field(default_factory=dict)  # open symbol -> corr with candidate
    pending_symbols: list[str] = field(default_factory=list)

    @property
    def daily_pnl_pct(self) -> float:
        return (self.equity / self.day_start_equity - 1) * 100 if self.day_start_equity else 0.0

    @property
    def drawdown_pct(self) -> float:
        return (1 - self.equity / self.equity_peak) * 100 if self.equity_peak else 0.0

    @property
    def exposure(self) -> float:
        return sum(p["notional"] for p in self.open_positions)


@dataclass
class SizingResult:
    ok: bool
    quantity: float
    notional: float
    max_risk: float
    est_fees: float
    est_slippage: float
    reward_risk: float
    reasons: list[str]


def floor_step(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return round(math.floor(qty / step + 1e-9) * step, decimals)


def estimate_slippage_pct(book: OrderBook | None, side: str, qty: float) -> float | None:
    """Walk the book to estimate average fill vs. mid for a market order of `qty`."""
    if book is None or not book.mid:
        return None
    if not book.depth_available:
        # Top-of-book only: model slippage as half the spread with a 0.02% floor (stated in agent evidence).
        return max((book.spread_pct or 0) * 100 / 2, 0.02)
    levels = book.asks if side == "buy" else book.bids
    remaining, cost = qty, 0.0
    for price, size in levels:
        take = min(remaining, size)
        cost += take * price
        remaining -= take
        if remaining <= 1e-12:
            break
    if remaining > 1e-12:
        return None  # not enough visible depth
    avg = cost / qty
    return abs(avg - book.mid) / book.mid * 100


def size_position(cfg: RiskConfig, equity: float, cash: float, entry: float, stop: float, take_profit: float,
                  direction: str, rules: SymbolRules | None, slippage_pct: float | None = None) -> SizingResult:
    reasons: list[str] = []
    sign = 1 if direction == "long" else -1
    if entry <= 0 or stop <= 0 or take_profit <= 0:
        return SizingResult(False, 0, 0, 0, 0, 0, 0, ["invalid prices"])
    if sign * (entry - stop) <= 0:
        reasons.append("stop-loss is on the wrong side of entry")
    if sign * (take_profit - entry) <= 0:
        reasons.append("take-profit is on the wrong side of entry")
    if reasons:
        return SizingResult(False, 0, 0, 0, 0, 0, 0, reasons)
    fee = cfg.taker_fee_pct / 100
    slip = (slippage_pct if slippage_pct is not None else cfg.max_slippage_pct) / 100
    # Worst-case per-unit loss: price distance + fees on both legs + slippage on both legs
    per_unit_risk = abs(entry - stop) + entry * fee + stop * fee + entry * slip + stop * slip
    per_unit_reward = abs(take_profit - entry) - (entry * fee + take_profit * fee + entry * slip)
    risk_budget = equity * cfg.risk_per_trade_pct / 100
    qty = risk_budget / per_unit_risk
    cap_notional = min(cash, equity * cfg.max_position_pct / 100)
    if qty * entry > cap_notional:
        qty = cap_notional / entry
    if rules:
        qty = floor_step(qty, rules.step_size)
        if qty < rules.min_qty or qty <= 0:
            reasons.append(f"minimum order size ({rules.min_qty}) exceeds what the risk limit allows")
        if qty * entry < rules.min_notional:
            min_qty_for_notional = rules.min_notional / entry
            implied_risk_pct = min_qty_for_notional * per_unit_risk / equity * 100
            reasons.append(f"minimum notional {rules.min_notional} would imply {implied_risk_pct:.2f}% risk "
                           f"(> {cfg.risk_per_trade_pct}% limit)")
    notional = qty * entry
    max_risk = qty * per_unit_risk
    est_fees = qty * (entry + stop) * fee
    est_slip = qty * (entry + stop) * slip
    rr = per_unit_reward / per_unit_risk if per_unit_risk > 0 else 0.0
    if rr < cfg.min_reward_risk:
        reasons.append(f"reward:risk after costs {rr:.2f} < minimum {cfg.min_reward_risk}")
    if max_risk > risk_budget * 1.0001:
        reasons.append("position risk exceeds per-trade risk budget")
    if notional > cash + 1e-9:
        reasons.append("insufficient available balance")
    return SizingResult(not reasons, qty, notional, max_risk, est_fees, est_slip, rr, reasons)


@dataclass
class RiskCheck:
    name: str
    passed: bool
    detail: str


def portfolio_checks(cfg: RiskConfig, state: PortfolioState, symbol: str, direction: str, notional: float,
                     spread_pct: float | None, slippage_pct: float | None) -> list[RiskCheck]:
    checks = [
        RiskCheck("direction_allowed", direction == "long" or cfg.allow_short,
                  "short selling disabled" if direction == "short" and not cfg.allow_short else "ok"),
        RiskCheck("daily_loss_limit", state.daily_pnl_pct > -cfg.max_daily_loss_pct,
                  f"daily P&L {state.daily_pnl_pct:.2f}% vs limit -{cfg.max_daily_loss_pct}%"),
        RiskCheck("max_drawdown", state.drawdown_pct < cfg.max_drawdown_pct,
                  f"drawdown {state.drawdown_pct:.2f}% vs limit {cfg.max_drawdown_pct}%"),
        RiskCheck("max_positions", len(state.open_positions) < cfg.max_positions,
                  f"{len(state.open_positions)} open vs max {cfg.max_positions}"),
        RiskCheck("portfolio_exposure", (state.exposure + notional) / state.equity * 100 <= cfg.max_portfolio_exposure_pct,
                  f"exposure after trade {(state.exposure + notional) / state.equity * 100:.1f}% vs max {cfg.max_portfolio_exposure_pct}%"),
        RiskCheck("no_duplicate_position", symbol not in {p["symbol"] for p in state.open_positions} and symbol not in state.pending_symbols,
                  "existing open position or pending order on symbol" if symbol in {p["symbol"] for p in state.open_positions} | set(state.pending_symbols) else "ok"),
    ]
    correlated = [s for s, c in state.correlations.items() if c >= cfg.correlation_threshold]
    checks.append(RiskCheck("correlation_risk", len(correlated) < cfg.max_correlated_positions,
                            f"{len(correlated)} open positions with correlation >= {cfg.correlation_threshold}: {correlated}"))
    if spread_pct is None:
        checks.append(RiskCheck("spread", False, "spread unknown (order book unavailable)"))
    else:
        checks.append(RiskCheck("spread", spread_pct <= cfg.max_spread_pct, f"spread {spread_pct:.4f}% vs max {cfg.max_spread_pct}%"))
    if slippage_pct is None:
        checks.append(RiskCheck("slippage", False, "insufficient visible depth to estimate slippage"))
    else:
        checks.append(RiskCheck("slippage", slippage_pct <= cfg.max_slippage_pct,
                                f"estimated slippage {slippage_pct:.4f}% vs max {cfg.max_slippage_pct}%"))
    checks.append(RiskCheck("leverage_disabled", cfg.leverage == 1 and not cfg.auto_borrow, "spot, 1x, no borrowing"))
    return checks
