"""Portfolio Management Engine: accounts, equity, P&L, reconciliation."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import EquitySnapshot, Order, Position, TradingAccount
from app.risk import PortfolioState


def get_paper_account(s: Session, starting_balance: float) -> TradingAccount:
    acct = s.scalar(select(TradingAccount).where(TradingAccount.mode == "paper", TradingAccount.is_active.is_(True)))
    if not acct:
        today = datetime.now(UTC).date().isoformat()
        acct = TradingAccount(name="Paper Account", mode="paper", starting_balance=starting_balance,
                              cash_balance=starting_balance, equity_peak=starting_balance,
                              day_start_equity=starting_balance, day_start_date=today)
        s.add(acct)
        s.flush()
    return acct


def open_positions(s: Session, account_id: str) -> list[Position]:
    return list(s.scalars(select(Position).where(Position.account_id == account_id, Position.status == "open")))


def mark_price(pos: Position, prices: dict[str, float]) -> float:
    return prices.get(pos.symbol) or pos.last_price or pos.entry_price


def equity(acct: TradingAccount, positions: list[Position], prices: dict[str, float]) -> float:
    eq = acct.cash_balance
    for p in positions:
        px = mark_price(p, prices)
        eq += p.quantity * px if p.side == "long" else -p.quantity * px
    return eq


def roll_day(acct: TradingAccount, eq: float, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    today = now.date().isoformat()
    if acct.day_start_date != today:
        acct.day_start_date = today
        acct.day_start_equity = eq
    if eq > acct.equity_peak:
        acct.equity_peak = eq


def pending_entry_symbols(s: Session, account_id: str) -> list[str]:
    return list(s.scalars(select(Order.symbol).where(Order.account_id == account_id, Order.purpose == "entry",
                                                      Order.status.in_(["new", "partially_filled"]))))


def portfolio_state(s: Session, acct: TradingAccount, prices: dict[str, float],
                    correlations: dict[str, float] | None = None) -> PortfolioState:
    pos = open_positions(s, acct.id)
    eq = equity(acct, pos, prices)
    roll_day(acct, eq)
    return PortfolioState(
        equity=eq, cash=acct.cash_balance, equity_peak=acct.equity_peak, day_start_equity=acct.day_start_equity,
        open_positions=[{"symbol": p.symbol, "side": p.side, "notional": p.quantity * mark_price(p, prices),
                         "risk": p.quantity * abs(p.entry_price - p.stop_loss)} for p in pos],
        correlations=correlations or {}, pending_symbols=pending_entry_symbols(s, acct.id))


def summary(s: Session, acct: TradingAccount, prices: dict[str, float]) -> dict:
    pos = open_positions(s, acct.id)
    eq = equity(acct, pos, prices)
    now = datetime.now(UTC)

    def pnl_since(dt):
        realized = s.scalar(select(func.coalesce(func.sum(Position.realized_pnl), 0.0)).where(
            Position.account_id == acct.id, Position.status == "closed", Position.closed_at >= dt)) or 0.0
        return realized

    unrealized = sum((mark_price(p, prices) - p.entry_price) * p.quantity * (1 if p.side == "long" else -1) for p in pos)
    closed_count = s.scalar(select(func.count()).select_from(Position).where(
        Position.account_id == acct.id, Position.status == "closed")) or 0
    snaps = list(s.scalars(select(EquitySnapshot.equity).where(EquitySnapshot.account_id == acct.id)
                           .order_by(EquitySnapshot.created_at)))
    peak, mdd = acct.starting_balance, 0.0
    for e in [*snaps, eq]:
        peak = max(peak, e)
        mdd = max(mdd, (1 - e / peak) * 100 if peak else 0)
    exposure = sum(p.quantity * mark_price(p, prices) for p in pos)
    return {
        "account_id": acct.id, "mode": acct.mode, "currency": acct.base_currency,
        "starting_balance": acct.starting_balance, "cash_balance": round(acct.cash_balance, 8),
        "available_balance": round(acct.cash_balance, 8), "equity": round(eq, 8),
        "unrealized_pnl": round(unrealized, 8),
        "daily_pnl": round(eq - acct.day_start_equity, 8),
        "daily_pnl_pct": round((eq / acct.day_start_equity - 1) * 100, 4) if acct.day_start_equity else 0,
        "weekly_realized_pnl": round(pnl_since(now - timedelta(days=7)), 8),
        "monthly_realized_pnl": round(pnl_since(now - timedelta(days=30)), 8),
        "total_return_pct": round((eq / acct.starting_balance - 1) * 100, 4),
        "open_positions": len(pos), "closed_positions": closed_count,
        "max_drawdown_pct": round(mdd, 4), "current_drawdown_pct": round((1 - eq / acct.equity_peak) * 100, 4) if acct.equity_peak else 0,
        "exposure": round(exposure, 8), "exposure_pct": round(exposure / eq * 100, 3) if eq else 0,
        "is_simulated_funds": acct.mode == "paper",
    }


def reconcile(s: Session, acct: TradingAccount) -> dict:
    """Verify the cash ledger: start + realized P&L - open cost basis == cash."""
    realized = s.scalar(select(func.coalesce(func.sum(Position.realized_pnl), 0.0)).where(
        Position.account_id == acct.id, Position.status == "closed",
        Position.opened_at >= (acct.reset_at or datetime(1970, 1, 1, tzinfo=UTC)))) or 0.0
    basis = 0.0
    for p in open_positions(s, acct.id):
        entry_fees = p.fees
        basis += (p.quantity * p.entry_price + entry_fees) if p.side == "long" else -(p.quantity * p.entry_price - entry_fees)
    expected = acct.starting_balance + realized - basis
    diff = acct.cash_balance - expected
    return {"ok": abs(diff) < max(0.01, acct.starting_balance * 1e-6), "expected_cash": expected,
            "actual_cash": acct.cash_balance, "difference": diff}
