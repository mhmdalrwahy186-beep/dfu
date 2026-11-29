"""Backtesting & strategy validation engine.

Bias controls:
* Look-ahead: signals use causal indicators only; entries fill at the NEXT bar's open
  (plus configurable latency bars); exits are evaluated bar-by-bar after entry.
* Intrabar ambiguity: if stop and target are both touched in one bar, the stop is
  assumed first (conservative). Gaps through a stop fill at the (worse) open.
* Costs: taker fees on both legs, half-spread and slippage on every fill.
* Overfitting: walk-forward optimisation (anchored), out-of-sample hold-out,
  Monte Carlo resampling, and comparison with simple baselines.
* Survivorship bias: only symbols supplied are tested; delisted assets are not
  included automatically — reported as a limitation.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np

from app import indicators as ind
from app import regime as rg
from app import strategies as st
from app.agents.market_agents import TechnicalAnalysisAgent
from app.market.types import TF_SECONDS, Candle
from app.risk import RiskConfig, size_position

WARMUP = 210


@dataclass
class BacktestConfig:
    strategy: str
    timeframe: str = "1h"
    params: dict = field(default_factory=dict)
    starting_capital: float = 1000.0
    fee_pct: float = 0.1
    spread_pct: float = 0.02
    slippage_pct: float = 0.05
    latency_bars: int = 0
    max_hold_bars: int = 120
    risk: RiskConfig = field(default_factory=RiskConfig)
    agent_filters: bool = True
    min_notional: float = 5.0


def _filters_pass(candles: list[Candle], i: int, direction: int, strategy: str) -> tuple[bool, str]:
    window = candles[max(0, i - 299): i + 1]
    reg = rg.classify(window)
    if reg["regime"] in ("abnormal", "undetermined"):
        return False, f"regime {reg['regime']}"
    if reg["regime"] not in st.COMPATIBLE_REGIMES[strategy]:
        return False, f"regime {reg['regime']} incompatible"
    if strategy in ("trend_following", "momentum", "trend_pullback") and reg["direction"] != ("long" if direction > 0 else "short"):
        return False, "regime direction conflict"
    iset = ind.compute(window)
    if iset is None:
        return False, "no indicators"
    score, _ = TechnicalAnalysisAgent.tf_score(iset)
    if score * direction < 0.1:
        return False, f"technical score {score:+.2f}"
    c0, c1 = window[-2].close, window[-1].close
    vols = [c.volume for c in window[-25:-1]]
    if abs(c1 / c0 - 1) > 0.08 and window[-1].volume > 5 * (sum(vols) / len(vols)):
        return False, "pump pattern"
    return True, "ok"


def run_backtest(candles: list[Candle], cfg: BacktestConfig, start_index: int = WARMUP, end_index: int | None = None) -> dict:
    n = len(candles)
    end_index = min(end_index or n, n)
    if n < WARMUP + 20:
        raise ValueError(f"need at least {WARMUP + 20} candles, got {n}")
    pre = st.precompute(candles)
    sig = st.signals(cfg.strategy, pre, cfg.params, allow_short=cfg.risk.allow_short)
    fee, half_spread, slip = cfg.fee_pct / 100, cfg.spread_pct / 200, cfg.slippage_pct / 100
    risk_cfg = RiskConfig.from_dict({**cfg.risk.as_dict(), "taker_fee_pct": cfg.fee_pct,
                                     "max_slippage_pct": max(0.01, cfg.slippage_pct + cfg.spread_pct / 2)})
    cash = cfg.starting_capital
    equity_curve, trades, skipped = [], [], {"filters": 0, "risk": 0}
    pos = None
    i = max(start_index, WARMUP)
    while i < end_index:
        c = candles[i]
        if pos:
            d = pos["dir"]
            exit_px, reason = None, None
            if d > 0:
                if c.low <= pos["stop"]:
                    exit_px, reason = min(c.open, pos["stop"]), "stop_loss"
                elif c.high >= pos["tp"]:
                    exit_px, reason = max(c.open, pos["tp"]), "take_profit"
            else:
                if c.high >= pos["stop"]:
                    exit_px, reason = max(c.open, pos["stop"]), "stop_loss"
                elif c.low <= pos["tp"]:
                    exit_px, reason = min(c.open, pos["tp"]), "take_profit"
            if exit_px is None and i - pos["entry_i"] >= cfg.max_hold_bars:
                exit_px, reason = c.close, "time_exit"
            if exit_px is not None:
                fill = exit_px * (1 - d * (half_spread + (slip if reason != "take_profit" else 0)))
                exit_fee = pos["qty"] * fill * fee
                pnl = d * pos["qty"] * (fill - pos["entry"]) - pos["entry_fee"] - exit_fee
                cash += (pos["qty"] * fill - exit_fee) if d > 0 else -(pos["qty"] * fill + exit_fee)
                trades.append({"entry_time": candles[pos["entry_i"]].open_time.isoformat(), "exit_time": c.open_time.isoformat(),
                               "direction": "long" if d > 0 else "short", "entry": pos["entry"], "exit": fill,
                               "qty": pos["qty"], "pnl": pnl, "fees": pos["entry_fee"] + exit_fee,
                               "r_multiple": pnl / pos["risk"] if pos["risk"] else 0.0, "reason": reason,
                               "bars": i - pos["entry_i"]})
                pos = None
        mtm = cash + (pos["dir"] * pos["qty"] * c.close if pos else 0.0)
        equity_curve.append((c.open_time, mtm))
        # signal at bar i -> fill at bar i+1+latency open (no look-ahead)
        fill_i = i + 1 + cfg.latency_bars
        if pos is None and sig[i] != 0 and fill_i < end_index:
            d = int(sig[i])
            ok = True
            if cfg.agent_filters:
                ok, _ = _filters_pass(candles, i, d, cfg.strategy)
            if not ok:
                skipped["filters"] += 1
            else:
                _, stop_ref, tp_ref = st.levels(cfg.strategy, pre, i, d, cfg.params)
                ref = pre.c[i]
                entry = candles[fill_i].open * (1 + d * (half_spread + slip))
                stop = entry - (ref - stop_ref)
                tp = entry + (tp_ref - ref)
                sizing = size_position(risk_cfg, mtm, cash, entry, stop, tp, "long" if d > 0 else "short", None,
                                       cfg.slippage_pct + cfg.spread_pct / 2)
                if not sizing.ok or sizing.quantity * entry < cfg.min_notional:
                    skipped["risk"] += 1
                else:
                    qty = sizing.quantity
                    entry_fee = qty * entry * fee
                    cash += -(qty * entry + entry_fee) if d > 0 else (qty * entry - entry_fee)
                    pos = {"dir": d, "qty": qty, "entry": entry, "stop": stop, "tp": tp, "entry_i": fill_i,
                           "entry_fee": entry_fee, "risk": sizing.max_risk}
                    i = fill_i
                    continue
        i += 1
    if pos:  # close at last bar for reporting
        c = candles[end_index - 1]
        d = pos["dir"]
        fill = c.close * (1 - d * (half_spread + slip))
        exit_fee = pos["qty"] * fill * fee
        pnl = d * pos["qty"] * (fill - pos["entry"]) - pos["entry_fee"] - exit_fee
        cash += (pos["qty"] * fill - exit_fee) if d > 0 else -(pos["qty"] * fill + exit_fee)
        trades.append({"entry_time": candles[pos["entry_i"]].open_time.isoformat(), "exit_time": c.open_time.isoformat(),
                       "direction": "long" if d > 0 else "short", "entry": pos["entry"], "exit": fill, "qty": pos["qty"],
                       "pnl": pnl, "fees": pos["entry_fee"] + exit_fee, "r_multiple": pnl / pos["risk"] if pos["risk"] else 0,
                       "reason": "end_of_data", "bars": end_index - 1 - pos["entry_i"]})
        equity_curve.append((c.open_time, cash))
    metrics = compute_metrics(equity_curve, trades, cfg.starting_capital, cfg.timeframe)
    metrics["skipped_signals"] = skipped
    return {"metrics": metrics, "trades": trades,
            "equity_curve": [{"t": t.isoformat(), "equity": round(e, 6)} for t, e in equity_curve[:: max(1, len(equity_curve) // 1500)]],
            "drawdown_curve": _drawdown_curve(equity_curve)}


def _drawdown_curve(curve):
    out, peak = [], -math.inf
    step = max(1, len(curve) // 1500)
    for k, (t, e) in enumerate(curve):
        peak = max(peak, e)
        if k % step == 0:
            out.append({"t": t.isoformat(), "drawdown_pct": round((e / peak - 1) * 100, 4) if peak > 0 else 0})
    return out


def compute_metrics(curve, trades, start, timeframe) -> dict:
    eq = np.array([e for _, e in curve]) if curve else np.array([start])
    rets = np.diff(eq) / eq[:-1] if len(eq) > 1 else np.array([0.0])
    bars_per_year = 365 * 86400 / TF_SECONDS.get(timeframe, 3600)
    sd = rets.std()
    downside = rets[rets < 0]
    dsd = math.sqrt((downside ** 2).mean()) if len(downside) else 0.0
    peak = np.maximum.accumulate(eq)
    mdd = float(((peak - eq) / peak).max() * 100) if len(eq) else 0.0
    pnls = np.array([t["pnl"] for t in trades]) if trades else np.array([])
    wins, losses = pnls[pnls > 0], pnls[pnls <= 0]
    rs = np.array([t["r_multiple"] for t in trades]) if trades else np.array([])
    years = len(eq) / bars_per_year if bars_per_year else 0
    total = (eq[-1] / start - 1) * 100
    return {
        "total_return_pct": round(float(total), 4),
        "annualized_return_pct": round(float(((eq[-1] / start) ** (1 / years) - 1) * 100), 4) if years >= 0.25 and eq[-1] > 0 else None,
        "trades": len(trades), "win_rate": round(float(len(wins) / len(trades) * 100), 2) if trades else 0.0,
        "max_drawdown_pct": round(mdd, 4),
        # JSON cannot carry infinity: no losing trades -> profit_factor None + explicit flag
        "profit_factor": round(float(wins.sum() / -losses.sum()), 4) if len(losses) and losses.sum() < 0 else None,
        "profit_factor_infinite": bool(len(wins) and not (len(losses) and losses.sum() < 0)),
        "sharpe": round(float(rets.mean() / sd * math.sqrt(bars_per_year)), 4) if sd > 0 else 0.0,
        "sortino": round(float(rets.mean() / dsd * math.sqrt(bars_per_year)), 4) if dsd > 0 else 0.0,
        "avg_win": round(float(wins.mean()), 6) if len(wins) else 0.0,
        "avg_loss": round(float(losses.mean()), 6) if len(losses) else 0.0,
        "avg_win_r": round(float(rs[rs > 0].mean()), 4) if (rs > 0).any() else 0.0,
        "avg_loss_r": round(float(-rs[rs <= 0].mean()), 4) if (rs <= 0).any() else 1.0,
        "expectancy": round(float(pnls.mean()), 6) if trades else 0.0,
        "expectancy_r": round(float(rs.mean()), 4) if trades else 0.0,
        "transaction_costs": round(float(sum(t["fees"] for t in trades)), 6),
        "final_equity": round(float(eq[-1]), 6),
    }


def buy_and_hold(candles, start_index, capital, fee_pct) -> dict:
    c0, c1 = candles[start_index].open, candles[-1].close
    qty = capital / (c0 * (1 + fee_pct / 100))
    final = qty * c1 * (1 - fee_pct / 100)
    closes = np.array([c.close for c in candles[start_index:]])
    peak = np.maximum.accumulate(closes)
    return {"name": "buy_and_hold", "total_return_pct": round((final / capital - 1) * 100, 4),
            "max_drawdown_pct": round(float(((peak - closes) / peak).max() * 100), 4)}


def ema_cross_baseline(candles, cfg: BacktestConfig) -> dict:
    """Simplest baseline: EMA20/50 cross, same costs and risk sizing, no agent filters."""
    from app.strategies import SPECS

    base = BacktestConfig(**{**cfg.__dict__, "strategy": "trend_following", "agent_filters": False,
                             "params": {**SPECS["trend_following"].defaults, "adx_min": 0.0}})
    r = run_backtest(candles, base)
    return {"name": "ema_cross_unfiltered", **{k: r["metrics"][k] for k in ("total_return_pct", "max_drawdown_pct", "trades", "win_rate", "profit_factor")}}


def monte_carlo(trades: list[dict], risk_pct: float, runs: int = 1000, seed: int = 42) -> dict:
    if len(trades) < 5:
        return {"runs": 0, "note": "too few trades for Monte Carlo"}
    rng = np.random.default_rng(seed)
    r = np.array([t["r_multiple"] for t in trades])
    finals, dds = [], []
    for _ in range(runs):
        seq = rng.choice(r, size=len(r), replace=True)
        eq = np.cumprod(1 + seq * risk_pct / 100)
        finals.append((eq[-1] - 1) * 100)
        peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))
        dds.append(float(((peak - np.concatenate([[1.0], eq])) / peak).max() * 100))
    q = lambda a, p: round(float(np.percentile(a, p)), 3)  # noqa: E731
    return {"runs": runs, "return_pct_p5": q(finals, 5), "return_pct_p50": q(finals, 50), "return_pct_p95": q(finals, 95),
            "max_dd_pct_p50": q(dds, 50), "max_dd_pct_p95": q(dds, 95),
            "prob_loss": round(float((np.array(finals) < 0).mean()), 4)}


def _score(m: dict) -> float:
    if m["trades"] < 5:
        return -1e9
    pf = 3.0 if m.get("profit_factor_infinite") else (m["profit_factor"] or 0.0)
    return m["expectancy_r"] * math.sqrt(m["trades"]) + 0.1 * pf


def walk_forward(candles, cfg: BacktestConfig, folds: int = 4) -> dict:
    n = len(candles)
    seg = (n - WARMUP) // (folds + 1)
    if seg < 100:
        return {"folds": 0, "note": "insufficient data for walk-forward"}
    grid = st.SPECS[cfg.strategy].grid
    combos = [dict(zip(grid, vals, strict=True)) for vals in itertools.product(*grid.values())] or [{}]
    oos_trades, fold_rows = [], []
    for f in range(1, folds + 1):
        train_end = WARMUP + seg * f
        test_end = min(n, train_end + seg)
        best, best_score = combos[0], -1e18
        for prm in combos:
            m = run_backtest(candles, BacktestConfig(**{**cfg.__dict__, "params": {**cfg.params, **prm}}),
                             WARMUP, train_end)["metrics"]
            sc = _score(m)
            if sc > best_score:
                best, best_score = prm, sc
        res = run_backtest(candles, BacktestConfig(**{**cfg.__dict__, "params": {**cfg.params, **best}}), train_end, test_end)
        oos_trades += res["trades"]
        fold_rows.append({"fold": f, "train_end": candles[train_end - 1].open_time.isoformat(),
                          "test_end": candles[test_end - 1].open_time.isoformat(), "params": best,
                          "oos_trades": res["metrics"]["trades"], "oos_return_pct": res["metrics"]["total_return_pct"],
                          "oos_expectancy_r": res["metrics"]["expectancy_r"]})
    rs = [t["r_multiple"] for t in oos_trades]
    return {"folds": folds, "rows": fold_rows, "oos_trades": len(oos_trades),
            "oos_expectancy_r": round(float(np.mean(rs)), 4) if rs else 0.0,
            "oos_win_rate": round(float(np.mean([r > 0 for r in rs]) * 100), 2) if rs else 0.0}


VALIDATION_CRITERIA = {"min_trades": 30, "min_profit_factor": 1.2, "min_oos_profit_factor": 1.1,
                       "max_drawdown_pct": 20.0, "min_wf_expectancy_r": 0.0}


def full_report(candles: list[Candle], cfg: BacktestConfig, data_source: str) -> dict:
    main = run_backtest(candles, cfg)
    split = WARMUP + int((len(candles) - WARMUP) * 0.7)
    ins = run_backtest(candles, cfg, WARMUP, split)["metrics"]
    oos = run_backtest(candles, cfg, split)["metrics"]
    wf = walk_forward(candles, cfg)
    mc = monte_carlo(main["trades"], cfg.risk.risk_per_trade_pct)
    baselines = [buy_and_hold(candles, WARMUP, cfg.starting_capital, cfg.fee_pct), ema_cross_baseline(candles, cfg)]
    if cfg.agent_filters:
        unf = run_backtest(candles, BacktestConfig(**{**cfg.__dict__, "agent_filters": False}))["metrics"]
        baselines.append({"name": f"{cfg.strategy}_without_agent_filters",
                          **{k: unf[k] for k in ("total_return_pct", "max_drawdown_pct", "trades", "win_rate", "profit_factor")}})
    # sensitivity: +/-50% costs
    sens = {}
    for label, mult in (("costs_x0.5", 0.5), ("costs_x1.5", 1.5), ("costs_x2", 2.0)):
        m = run_backtest(candles, BacktestConfig(**{**cfg.__dict__, "fee_pct": cfg.fee_pct * mult,
                                                    "slippage_pct": cfg.slippage_pct * mult}))["metrics"]
        sens[label] = {"total_return_pct": m["total_return_pct"], "expectancy_r": m["expectancy_r"]}
    c = VALIDATION_CRITERIA
    pf = lambda m: float("inf") if m.get("profit_factor_infinite") else (m["profit_factor"] or 0)  # noqa: E731
    checks = {
        "in_sample_trades": main["metrics"]["trades"] >= c["min_trades"],
        "profit_factor": pf(main["metrics"]) >= c["min_profit_factor"],
        "out_of_sample_profit_factor": pf(oos) >= c["min_oos_profit_factor"] and oos["expectancy_r"] > 0,
        "walk_forward_expectancy": wf.get("oos_expectancy_r", -1) > c["min_wf_expectancy_r"] and wf.get("oos_trades", 0) >= 10,
        "max_drawdown": main["metrics"]["max_drawdown_pct"] <= c["max_drawdown_pct"],
        "survives_higher_costs": sens["costs_x1.5"]["expectancy_r"] > 0,
    }
    limitations = [
        "News, X/Twitter and on-chain agents are not simulated: point-in-time historical data is not available in this build.",
        "Order book depth is not available historically; liquidity is approximated by fixed spread/slippage assumptions.",
        "Only the supplied symbols are tested; delisted assets are not included (possible survivorship bias).",
        "Intrabar order of high/low is unknown; stops are assumed to trigger before targets within the same bar.",
        "Past performance does not guarantee future results.",
    ]
    if data_source == "SIMULATED":
        limitations.insert(0, "DATA IS SIMULATED (synthetic). Results say nothing about real-market performance.")
    return {**main, "in_sample": ins, "out_of_sample": oos, "walk_forward": wf, "monte_carlo": mc,
            "baselines": baselines, "sensitivity": sens,
            "validation": {"criteria": c, "checks": checks, "passed": all(checks.values()), "data_source": data_source},
            "limitations": limitations}
