"""Signal lifecycle tracking driven by real bid/ask prices.

READY --(bid enters zone)--> ACTIVE --TP1--> TP1 --TP2--> TP2 --TP3--> TP3 (closed)
READY --(expiry)--> EXPIRED ; READY --(price beyond stop before entry)--> INVALIDATED
ACTIVE/TP1/TP2 --(stop)--> STOP_LOSS (closed; partial profits kept in realized_r)
any open --(admin/kill switch)--> CANCELLED ; active past max duration / market
close --> EXPIRED with close_reason time_exit / market_close (closed at market).

Accounting is in R multiples of the initial risk, net of costs. The stop is
never moved further away. Break-even after TP1 is only *suggested*.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.timeutils import ensure_utc, iso, parse_iso
from app.core.trading_settings import RiskSettings
from app.domain import SignalStatus
from app.signals.risk import commission_per_oz


@dataclass
class Update:
    signal_id: str
    status: str
    price: float | None
    note: str
    event: str  # activated / tp1 / tp2 / tp3 / stop_loss / expired / invalidated / cancelled / approaching / time_exit / market_close


def _r(signal: dict, exit_price: float) -> float:
    fill = signal["fill_price"]
    risk = signal["risk_points"]
    sgn = 1 if signal["direction"] == "BUY" else -1
    return sgn * (exit_price - fill) / risk


def _close_fraction(signal: dict, frac: float, exit_price: float, rs: RiskSettings) -> None:
    comm_r = commission_per_oz(rs) / signal["risk_points"]
    signal["realized_r"] = round(signal.get("realized_r", 0.0) + frac * (_r(signal, exit_price) - comm_r), 4)
    signal["remaining_weight"] = round(signal.get("remaining_weight", 1.0) - frac, 6)


def _close_all(signal: dict, exit_price: float, now: datetime, reason: str, status: SignalStatus, rs: RiskSettings) -> None:
    rem = signal.get("remaining_weight", 1.0)
    if rem > 1e-9 and signal.get("fill_price") is not None:
        _close_fraction(signal, rem, exit_price, rs)
    signal["status"] = status.value
    signal["closed_at"] = iso(now)
    signal["close_reason"] = reason
    signal["exit_price"] = exit_price


def advance(signal: dict, bid: float, ask: float, now: datetime, rs: RiskSettings, market_closing_soon: bool = False,
            approach_distance: float | None = None) -> list[Update]:
    """Advance one signal with a fresh quote. Mutates ``signal``; returns updates."""
    now = ensure_utc(now)
    status = SignalStatus(signal["status"])
    sid = signal["id"]
    out: list[Update] = []
    if status.is_terminal or status in (SignalStatus.WATCHING, SignalStatus.WAITING_CONFIRMATION):
        return out
    buy = signal["direction"] == "BUY"
    lo, hi = signal["entry_zone"]
    sl = signal["stop_loss"]
    slip = rs.slippage_points

    if status is SignalStatus.READY:
        if (buy and bid <= sl) or (not buy and ask >= sl):
            _close_all(signal, bid if buy else ask, now, "invalidated before entry", SignalStatus.INVALIDATED, rs)
            out.append(Update(sid, signal["status"], bid, "Price reached the stop level before entry", "invalidated"))
            return out
        if now >= parse_iso(signal["expires_at"]):
            _close_all(signal, bid, now, "entry not reached in time", SignalStatus.EXPIRED, rs)
            out.append(Update(sid, signal["status"], bid, "Entry not reached before expiry", "expired"))
            return out
        if market_closing_soon:
            _close_all(signal, bid, now, "market closing before entry", SignalStatus.CANCELLED, rs)
            out.append(Update(sid, signal["status"], bid, "Cancelled: market closing", "cancelled"))
            return out
        entered = bid <= hi if buy else bid >= lo
        if entered:
            fill = (ask + slip) if buy else (bid - slip)
            signal["fill_price"] = round(fill, 3)
            signal["activated_at"] = iso(now)
            signal["status"] = SignalStatus.ACTIVE.value
            out.append(Update(sid, signal["status"], fill, f"Entry filled at {fill:.2f}", "activated"))
            return out  # exits are evaluated from the next quote
        if approach_distance is not None and not signal.get("approach_notified"):
            dist = (bid - hi) if buy else (lo - bid)
            if 0 < dist <= approach_distance:
                signal["approach_notified"] = True
                out.append(Update(sid, signal["status"], bid, f"Price {dist:.2f} from entry zone", "approaching"))
        return out

    # ACTIVE / TP1 / TP2
    exit_px = bid if buy else ask
    stop_hit = (bid <= sl) if buy else (ask >= sl)
    if stop_hit:
        px = (sl - slip) if buy else (sl + slip)
        _close_all(signal, px, now, "stop loss", SignalStatus.STOP_LOSS, rs)
        out.append(Update(sid, signal["status"], px, f"Stop loss reached ({signal['realized_r']:+.2f}R)", "stop_loss"))
        return out
    fr = rs.tp_close_fractions
    for k, key, st in ((1, "tp1", SignalStatus.TP1), (2, "tp2", SignalStatus.TP2), (3, "tp3", SignalStatus.TP3)):
        if signal.get("tp_hits", 0) >= k:
            continue
        tp = signal[key]
        if (buy and bid >= tp) or (not buy and ask <= tp):
            signal["tp_hits"] = k
            if k < 3:
                _close_fraction(signal, fr[k - 1], tp, rs)
                signal["status"] = st.value
                note = f"TP{k} reached"
                if k == 1:
                    note += " — consider moving stop to break-even (suggestion only)"
                    signal["break_even_suggested"] = True
                out.append(Update(sid, signal["status"], tp, note, key))
            else:
                _close_all(signal, tp, now, "tp3", SignalStatus.TP3, rs)
                out.append(Update(sid, signal["status"], tp, f"TP3 reached ({signal['realized_r']:+.2f}R)", "tp3"))
                return out
        else:
            break
    if market_closing_soon:
        _close_all(signal, exit_px, now, "market_close", SignalStatus.EXPIRED, rs)
        out.append(Update(sid, signal["status"], exit_px, "Closed at market before market close", "market_close"))
        return out
    if now >= parse_iso(signal["max_close_at"]):
        _close_all(signal, exit_px, now, "time_exit", SignalStatus.EXPIRED, rs)
        out.append(Update(sid, signal["status"], exit_px, "Maximum trade duration reached — closed at market", "time_exit"))
    return out


def cancel(signal: dict, price: float | None, now: datetime, reason: str, rs: RiskSettings) -> Update | None:
    status = SignalStatus(signal["status"])
    if status.is_terminal:
        return None
    if signal.get("fill_price") is not None and price is not None:
        _close_all(signal, price, now, reason, SignalStatus.CANCELLED, rs)
    else:
        signal["status"] = SignalStatus.CANCELLED.value
        signal["closed_at"] = iso(now)
        signal["close_reason"] = reason
    return Update(signal["id"], signal["status"], price, f"Cancelled: {reason}", "cancelled")


def outcome(signal: dict) -> str:
    """win / loss / breakeven / not_triggered / open."""
    st = SignalStatus(signal["status"])
    if not st.is_terminal:
        return "open"
    if signal.get("fill_price") is None:
        return "not_triggered"
    r = signal.get("realized_r", 0.0)
    if r > 0.05:
        return "win"
    if r < -0.05:
        return "loss"
    return "breakeven"
