"""Performance metrics computed from closed trades (after transaction costs)."""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd

from app.core.timeutils import parse_iso


def _streaks(results: list[float]) -> tuple[int, int]:
    best_w = best_l = cur_w = cur_l = 0
    for r in results:
        if r > 0:
            cur_w, cur_l = cur_w + 1, 0
        elif r < 0:
            cur_l, cur_w = cur_l + 1, 0
        else:
            cur_w = cur_l = 0
        best_w, best_l = max(best_w, cur_w), max(best_l, cur_l)
    return best_w, best_l


def equity_curve(trades: list[dict], initial_balance: float, risk_pct: float) -> pd.DataFrame:
    bal = initial_balance
    rows = []
    for t in sorted(trades, key=lambda x: x["closed_at"]):
        pnl = t["realized_r"] * bal * risk_pct / 100.0
        bal += pnl
        rows.append({"time": t["closed_at"], "pnl": pnl, "balance": bal, "r": t["realized_r"]})
    return pd.DataFrame(rows)


def compute_metrics(trades: list[dict], initial_balance: float = 10000.0, risk_pct: float = 0.5,
                    not_triggered: int = 0) -> dict:
    filled = [t for t in trades if t.get("fill_price") is not None and t.get("closed_at")]
    n = len(filled)
    base = {"trades": n, "not_triggered": not_triggered, "initial_balance": initial_balance, "risk_per_trade_pct": risk_pct}
    if n == 0:
        return base | {"note": "no filled trades"}
    r = np.array([t["realized_r"] for t in sorted(filled, key=lambda x: x["closed_at"])])
    eq = equity_curve(filled, initial_balance, risk_pct)
    wins, losses = r[r > 0.05], r[r < -0.05]
    gross_win, gross_loss = wins.sum(), -losses.sum()
    peak = eq["balance"].cummax()
    dd = (eq["balance"] - peak) / peak
    # daily returns for Sharpe/Sortino
    eq["day"] = pd.to_datetime(eq["time"], utc=True).dt.date
    daily_pnl = eq.groupby("day")["pnl"].sum()
    daily_ret = daily_pnl / initial_balance
    sharpe = sortino = None
    if len(daily_ret) >= 5 and daily_ret.std(ddof=1) > 0:
        sharpe = float(daily_ret.mean() / daily_ret.std(ddof=1) * np.sqrt(252))
        downside = daily_ret[daily_ret < 0]
        if len(downside) >= 2 and downside.std(ddof=1) > 0:
            sortino = float(daily_ret.mean() / downside.std(ddof=1) * np.sqrt(252))
    durations = []
    for t in filled:
        a, c = parse_iso(t.get("activated_at")), parse_iso(t.get("closed_at"))
        if a and c:
            durations.append((c - a).total_seconds() / 60)
    cw, cl = _streaks(list(r))
    cost_r = np.array([t.get("cost_r", 0.0) for t in filled])
    out = base | {
        "wins": int(len(wins)), "losses": int(len(losses)), "breakeven": int(n - len(wins) - len(losses)),
        "win_rate": round(float(len(wins) / n), 4),
        "profit_factor": round(float(gross_win / gross_loss), 3) if gross_loss > 0 else None,
        "net_profit": round(float(eq["balance"].iloc[-1] - initial_balance), 2),
        "net_return_pct": round(float(100 * (eq["balance"].iloc[-1] / initial_balance - 1)), 3),
        "total_r": round(float(r.sum()), 3),
        "expectancy_r": round(float(r.mean()), 4),
        "expectancy_currency": round(float(eq["pnl"].mean()), 2),
        "max_drawdown_pct": round(float(-dd.min() * 100), 3),
        "max_drawdown_abs": round(float(-(eq["balance"] - peak).min()), 2),
        "sharpe": None if sharpe is None else round(sharpe, 3),
        "sortino": None if sortino is None else round(sortino, 3),
        "avg_win_r": round(float(wins.mean()), 3) if len(wins) else None,
        "avg_loss_r": round(float(losses.mean()), 3) if len(losses) else None,
        "max_consecutive_wins": cw, "max_consecutive_losses": cl,
        "avg_duration_min": round(float(np.mean(durations)), 1) if durations else None,
        "avg_cost_r": round(float(cost_r.mean()), 4),
        "total_r_before_costs": round(float(r.sum() + cost_r.sum()), 3),
        "equity_curve": [{"time": row.time, "balance": round(row.balance, 2)} for row in eq.itertuples()],
    }
    for key in ("session", "strategy", "direction", "regime"):
        out[f"by_{key}"] = breakdown(filled, key)
    return out


def breakdown(trades: list[dict], key: str) -> list[dict]:
    groups: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        groups[str(t.get(key) or "unknown")].append(t["realized_r"])
    out = []
    for k, rs in groups.items():
        a = np.array(rs)
        gl = -a[a < -0.05].sum()
        out.append({key: k, "trades": len(a), "win_rate": round(float((a > 0.05).mean()), 3),
                    "expectancy_r": round(float(a.mean()), 3), "total_r": round(float(a.sum()), 3),
                    "profit_factor": round(float(a[a > 0.05].sum() / gl), 3) if gl > 0 else None})
    return sorted(out, key=lambda x: -x["trades"])


def monte_carlo(r_values: list[float], n_paths: int = 1000, risk_pct: float = 0.5, ruin_dd_pct: float = 30.0,
                seed: int = 42) -> dict:
    """Bootstrap the trade sequence (with replacement) to estimate the spread
    of outcomes and drawdowns. Assumes trades are independent — a
    simplification, stated in the report."""
    if len(r_values) < 10:
        return {"note": "need at least 10 trades"}
    rng = np.random.default_rng(seed)
    r = np.array(r_values)
    finals, dds = [], []
    for _ in range(n_paths):
        sample = rng.choice(r, size=len(r), replace=True)
        eq = np.cumprod(1 + sample * risk_pct / 100.0)
        peak = np.maximum.accumulate(eq)
        finals.append((eq[-1] - 1) * 100)
        dds.append(((peak - eq) / peak).max() * 100)
    finals, dds = np.array(finals), np.array(dds)
    return {"paths": n_paths, "trades_per_path": len(r),
            "return_pct": {p: round(float(np.percentile(finals, p)), 3) for p in (5, 25, 50, 75, 95)},
            "max_drawdown_pct": {p: round(float(np.percentile(dds, p)), 3) for p in (5, 50, 95)},
            "prob_loss": round(float((finals < 0).mean()), 4),
            "prob_drawdown_over": {"threshold_pct": ruin_dd_pct, "probability": round(float((dds > ruin_dd_pct).mean()), 4)}}
