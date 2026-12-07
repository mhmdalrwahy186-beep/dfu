"""Risk management: stops, targets, costs, position sizing.

Price convention: signal levels are quoted on the BID chart (as MT5 charts
are). A BUY fills at ASK (+ slippage) once BID trades into the entry zone and
exits at BID; a SELL fills at BID (- slippage) and exits at ASK. Every R:R
figure shown to users is *net of estimated costs* (spread, slippage both ways,
commission converted to price per ounce).

Stops are placed beyond the structural invalidation level plus a buffer, and
at least ``atr_sl_multiplier`` x ATR(M5) away. If that distance exceeds
``max_sl_points`` the setup is REJECTED — the stop is never widened to make a
trade fit, and an active signal's stop is never moved further away.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from app.core.trading_settings import RiskSettings
from app.domain import Direction
from app.strategies.base import Setup


@dataclass
class TradePlan:
    direction: Direction
    entry: float  # conservative first-fill level on the bid chart
    entry_low: float
    entry_high: float
    stop_loss: float
    tp1: float
    tp2: float
    tp3: float
    risk_points: float
    cost_points: float
    rr: tuple[float, float, float]  # gross
    rr_net: tuple[float, float, float]
    spread: float
    slippage: float
    commission_per_oz: float
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["direction"] = self.direction.value
        return d


def commission_per_oz(rs: RiskSettings) -> float:
    return rs.commission_per_lot_round_turn / rs.contract_size


def build_plan(setup: Setup, spread: float, atr_m5: float, rs: RiskSettings) -> tuple[TradePlan | None, str | None]:
    d = setup.direction
    entry = setup.entry_high if d is Direction.BUY else setup.entry_low
    buffer = rs.sl_buffer_atr * atr_m5
    if d is Direction.BUY:
        structural = setup.invalidation - buffer
        atr_stop = entry - rs.atr_sl_multiplier * atr_m5
        sl = min(structural, atr_stop)
        if sl >= setup.entry_low:
            return None, "invalidation inside entry zone"
    else:
        structural = setup.invalidation + buffer + spread  # SELL stops trigger on ASK
        atr_stop = entry + rs.atr_sl_multiplier * atr_m5
        sl = max(structural, atr_stop)
        if sl <= setup.entry_high:
            return None, "invalidation inside entry zone"
    risk = abs(entry - sl)
    notes = []
    if risk > rs.max_sl_points:
        return None, f"required stop {risk:.2f} exceeds max {rs.max_sl_points:.2f} (not widened)"
    if risk < rs.min_sl_points:
        sl = entry - rs.min_sl_points if d is Direction.BUY else entry + rs.min_sl_points
        risk = rs.min_sl_points
        notes.append(f"stop set to minimum distance {rs.min_sl_points:.2f} to sit outside spread noise")
    sgn = d.sign
    r1, r2, r3 = rs.tp_r_multiples
    tps = [entry + sgn * r * risk for r in (r1, r2, r3)]
    # Snap TP3 to external liquidity when it lies between TP2 and 4R (target resting orders).
    for t in setup.targets:
        dist_r = sgn * (t - entry) / risk
        if r2 < dist_r <= 4.0:
            tps[2] = t - sgn * 0.05 * atr_m5  # just in front of the liquidity
            notes.append(f"TP3 aligned with liquidity at {t:.2f}")
            break
    comm = commission_per_oz(rs)
    cost = spread + 2 * rs.slippage_points + comm
    gross = tuple(round(sgn * (tp - entry) / risk, 2) for tp in tps)
    net = tuple(round((sgn * (tp - entry) - cost) / (risk + cost), 2) for tp in tps)
    plan = TradePlan(d, round(entry, 2), round(setup.entry_low, 2), round(setup.entry_high, 2), round(sl, 2),
                     round(tps[0], 2), round(tps[1], 2), round(tps[2], 2), round(risk, 2), round(cost, 3),
                     gross, net, round(spread, 3), rs.slippage_points, round(comm, 4), notes)  # type: ignore[arg-type]
    if net[1] < rs.min_rr_tp2:
        return None, f"net R:R to TP2 {net[1]:.2f} below minimum {rs.min_rr_tp2:.2f}"
    if gross[0] < rs.min_rr_tp1:
        return None, f"R:R to TP1 {gross[0]:.2f} below minimum {rs.min_rr_tp1:.2f}"
    return plan, None


def position_size(balance: float, risk_pct: float, entry: float, stop: float, rs: RiskSettings,
                  spread: float = 0.0, min_lot: float = 0.01, lot_step: float = 0.01, max_lot: float = 100.0) -> dict:
    """Lots so that a stop-out (incl. spread, slippage, commission) loses <= risk_pct of balance."""
    risk_amount = balance * risk_pct / 100.0
    per_oz_loss = abs(entry - stop) + spread + 2 * rs.slippage_points + commission_per_oz(rs)
    if per_oz_loss <= 0:
        return {"lots": 0.0, "risk_amount": risk_amount, "error": "invalid stop distance"}
    raw = risk_amount / (per_oz_loss * rs.contract_size)
    lots = max(0.0, (raw // lot_step) * lot_step)
    lots = min(lots, max_lot)
    warning = None
    if lots < min_lot:
        warning = f"account too small: minimum lot {min_lot} would risk more than {risk_pct}%"
        lots = 0.0
    actual = lots * per_oz_loss * rs.contract_size
    return {"lots": round(lots, 2), "risk_amount": round(risk_amount, 2), "actual_risk": round(actual, 2),
            "actual_risk_pct": round(100 * actual / balance, 3) if balance else None,
            "per_oz_loss": round(per_oz_loss, 3), "contract_size": rs.contract_size, "warning": warning}
