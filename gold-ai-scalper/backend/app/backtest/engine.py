"""Event-driven backtester that runs the SAME analysis + signal engine as live.

Realism rules
-------------
* Analysis at time t only sees bars closed at t (no look-ahead).
* Spread: the bar's recorded spread when available, otherwise ``spread``.
  BUY fills at bid+spread(+slippage), exits at bid; SELL fills at bid(-slip),
  exits at ask. Commission is deducted per trade.
* Signal delivery latency: entries cannot fill in the bar the signal is
  delivered in when ``latency_seconds`` > 0.
* Same-bar ambiguity (tick data absent): if a bar touches both the stop and a
  target, the STOP is assumed first. In the activation bar no target can be
  hit (entry and target ordering inside the bar is unknown). With tick data
  for the window, ticks are replayed in order through the live lifecycle code.
* News: if point-in-time scheduled events are supplied they drive blackouts;
  otherwise the report states that no news filter was applied and the news
  score component is set to a neutral assumption (configurable).
"""
from __future__ import annotations

import logging
import secrets
import time as _time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

import numpy as np
import pandas as pd

from app.analysis.indicators import atr as atr_fn
from app.analysis.mtf import build_analysis
from app.core.timeutils import ensure_utc, iso
from app.core.trading_settings import TradingSettings
from app.data.resample import resample, tf_delta
from app.domain import ANALYSIS_TIMEFRAMES, DataClass, Direction, SignalStatus
from app.market_hours import GoldMarketHours, session_label
from app.news.events import blackout_status
from app.news.models import EconomicEvent
from app.signals.engine import EngineContext, SignalEngine
from app.signals.lifecycle import _close_all, _close_fraction, advance, outcome
from app.signals.risk import commission_per_oz
from app.signals.scoring import CrossView, NewsView
from app.backtest.metrics import compute_metrics, monte_carlo

log = logging.getLogger("gold.backtest")
WINDOW = {"M1": 300, "M3": 200, "M5": 300, "M15": 300, "M30": 250, "H1": 300, "H4": 200}


@dataclass
class BacktestConfig:
    start: datetime | None = None
    end: datetime | None = None
    initial_balance: float = 10000.0
    spread: float = 0.30  # used when bars carry no spread
    latency_seconds: float = 2.0
    eval_timeframe: str = "M5"
    news_mode: str = "neutral"  # neutral | unavailable
    news_neutral_fraction: float = 0.6
    cross_mode: str = "neutral"
    collect_candidates: bool = True
    candidate_min_score: float = 50.0
    label: str = ""

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["start"] = iso(self.start) if self.start else None
        d["end"] = iso(self.end) if self.end else None
        return d


@dataclass
class BacktestResult:
    id: str
    config: dict
    metrics: dict
    trades: list[dict]
    candidates: list[dict] = field(default_factory=list)
    monte_carlo: dict = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    elapsed_s: float = 0.0

    def to_dict(self, with_trades: bool = True) -> dict:
        d = {"id": self.id, "config": self.config, "metrics": self.metrics, "monte_carlo": self.monte_carlo,
             "assumptions": self.assumptions, "data": self.data, "elapsed_s": self.elapsed_s,
             "n_candidates": len(self.candidates)}
        if with_trades:
            d["trades"] = self.trades
        return d


class FramesIndex:
    """Precomputed closed-bar frames for fast point-in-time slicing."""

    def __init__(self, m1: pd.DataFrame, timeframes: list[str]):
        self.frames: dict[str, pd.DataFrame] = {}
        self.close_times: dict[str, np.ndarray] = {}
        for tf in timeframes:
            df = m1 if tf == "M1" else resample(m1, tf, "M1")
            if tf != "M1":
                # drop higher-TF bars built from incomplete source data at the end
                last_close = m1.index[-1] + tf_delta("M1")
                df = df[df.index + tf_delta(tf) <= last_close]
            self.frames[tf] = df
            self.close_times[tf] = (df.index + tf_delta(tf)).as_unit("ns").asi8  # pandas 3 may default to us

    def at(self, t: datetime) -> dict[str, pd.DataFrame]:
        ts = pd.Timestamp(ensure_utc(t)).value
        out = {}
        for tf, df in self.frames.items():
            pos = int(np.searchsorted(self.close_times[tf], ts, side="right"))
            out[tf] = df.iloc[max(0, pos - WINDOW.get(tf, 300)):pos]
        return out


def _regime(ma) -> str:
    m15 = ma.get("M15")
    if m15 is None:
        return "unknown"
    adx = m15.last("adx") or 0
    trend = "trending" if adx >= 25 else "ranging"
    m5 = ma.get("M5")
    vol = "normal"
    if m5 is not None and len(m5.ind) > 100:
        atr_now = m5.atr
        med = float(m5.ind["atr"].iloc[-100:].median())
        vol = "high_vol" if atr_now > 1.5 * med else "low_vol" if atr_now < 0.7 * med else "normal_vol"
    return f"{trend}/{vol}"


def simulate_bar(sig: dict, bar: pd.Series, bar_time: datetime, spread: float, ts: TradingSettings,
                 allow_entry: bool, hours: GoldMarketHours) -> list[str]:
    """Pessimistic OHLC simulation of one M1 bar for one signal. Returns events."""
    rs = ts.risk
    events: list[str] = []
    st = SignalStatus(sig["status"])
    if st.is_terminal:
        return events
    buy = sig["direction"] == "BUY"
    lo, hi = sig["entry_zone"]
    sl = sig["stop_loss"]
    slip = rs.slippage_points
    o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
    bar_end = bar_time + timedelta(minutes=1)
    closing = (hours.next_close(bar_time) - bar_end) <= timedelta(minutes=5)

    if st is SignalStatus.READY:
        if bar_time >= datetime.fromisoformat(sig["expires_at"]):
            _close_all(sig, c, bar_time, "entry not reached in time", SignalStatus.EXPIRED, ts.risk)
            return ["expired"]
        if not allow_entry:
            return events
        if buy:
            if l > hi:
                return events
            # stop below the zone: any bar reaching it passed through the zone first
            fill = min(o, hi) + spread + slip
        else:
            if h < lo:
                return events
            fill = max(o, lo) - slip
        sig["fill_price"] = round(fill, 3)
        sig["activated_at"] = iso(bar_time)
        sig["status"] = SignalStatus.ACTIVE.value
        events.append("activated")
        stop_hit = (l <= sl) if buy else (h + spread >= sl)
        if stop_hit:
            px = (min(o, sl) - slip) if buy else (max(o + spread, sl) + slip)
            _close_all(sig, px, bar_end, "stop loss", SignalStatus.STOP_LOSS, rs)
            events.append("stop_loss")
        return events  # no targets in the activation bar (ordering unknown)

    # active / partially closed
    stop_hit = (l <= sl) if buy else (h + spread >= sl)
    if stop_hit:  # pessimistic: stop before any target within the same bar
        px = (min(o, sl) - slip) if buy else (max(o + spread, sl) + slip)
        _close_all(sig, px, bar_end, "stop loss", SignalStatus.STOP_LOSS, rs)
        return ["stop_loss"]
    fr = rs.tp_close_fractions
    for k, key, status in ((1, "tp1", SignalStatus.TP1), (2, "tp2", SignalStatus.TP2), (3, "tp3", SignalStatus.TP3)):
        if sig.get("tp_hits", 0) >= k:
            continue
        tp = sig[key]
        if (buy and h >= tp) or (not buy and l + spread <= tp):
            sig["tp_hits"] = k
            if k < 3:
                _close_fraction(sig, fr[k - 1], tp, rs)
                sig["status"] = status.value
                events.append(key)
            else:
                _close_all(sig, tp, bar_end, "tp3", SignalStatus.TP3, rs)
                events.append("tp3")
                return events
        else:
            break
    exit_px = c if buy else c + spread
    if closing:
        _close_all(sig, exit_px, bar_end, "market_close", SignalStatus.EXPIRED, rs)
        events.append("market_close")
    elif bar_end >= datetime.fromisoformat(sig["max_close_at"]):
        _close_all(sig, exit_px, bar_end, "time_exit", SignalStatus.EXPIRED, rs)
        events.append("time_exit")
    return events


class Backtester:
    def __init__(self, settings: TradingSettings, hours: GoldMarketHours | None = None,
                 engine: SignalEngine | None = None):
        self.ts = settings
        self.hours = hours or GoldMarketHours()
        self.engine = engine or SignalEngine()

    def run(self, m1: pd.DataFrame, cfg: BacktestConfig, events: list[EconomicEvent] | None = None,
            ticks: pd.DataFrame | None = None, progress: Callable[[float], None] | None = None,
            data_label: str = "") -> BacktestResult:
        t0 = _time.monotonic()
        ts = self.ts
        rs = ts.risk
        if cfg.start:
            m1 = m1[m1.index >= pd.Timestamp(ensure_utc(cfg.start)) - pd.Timedelta(days=12)]
        if cfg.end:
            m1 = m1[m1.index < pd.Timestamp(ensure_utc(cfg.end))]
        if len(m1) < 3000:
            raise ValueError("need at least ~3000 M1 bars (about 2 trading days) plus warm-up history")
        fi = FramesIndex(m1, ANALYSIS_TIMEFRAMES)
        eval_df = fi.frames[cfg.eval_timeframe]
        eval_times = eval_df.index + tf_delta(cfg.eval_timeframe)
        start = pd.Timestamp(ensure_utc(cfg.start)) if cfg.start else m1.index[0] + pd.Timedelta(days=10)
        eval_times = eval_times[eval_times >= start]
        assumptions = [
            "Analysis uses closed bars only; same code path as live signal engine.",
            "Same-bar stop/target ambiguity resolved pessimistically (stop first)" + (
                "; tick data replayed where available." if ticks is not None and not ticks.empty else "; no tick data."),
            f"Spread: bar spread when recorded, else {cfg.spread:.2f}. Slippage {rs.slippage_points} per side. "
            f"Commission {rs.commission_per_lot_round_turn} per lot round turn ({rs.contract_size} oz/lot).",
            f"Signal delivery latency {cfg.latency_seconds:.0f}s (no fills in the delivery bar).",
        ]
        if events:
            assumptions.append(f"News blackout from {len(events)} point-in-time scheduled events.")
        else:
            assumptions.append("No point-in-time news data: news blackout NOT applied; news score component "
                               f"{'assumed neutral' if cfg.news_mode == 'neutral' else 'treated as unavailable'}.")
        assumptions.append(f"Cross-market component {'assumed neutral' if cfg.cross_mode == 'neutral' else 'unavailable'}.")

        news_view = (lambda d: NewsView(cfg.news_neutral_fraction, "low", "backtest: neutral news assumption", True)) \
            if cfg.news_mode == "neutral" else (lambda d: NewsView(0.0, "unknown", "backtest: no news data", False))
        cross_view = (lambda d: CrossView(0.5, "backtest: neutral cross-market assumption", True)) \
            if cfg.cross_mode == "neutral" else (lambda d: CrossView(0.0, "backtest: no data", False))

        m1_idx = m1.index
        m1_close_ns = (m1_idx + tf_delta("M1")).as_unit("ns").asi8
        has_spread = "spread" in m1 and m1["spread"].notna().any()
        open_sigs: list[dict] = []
        closed: list[dict] = []
        recent: list[dict] = []
        candidates: dict[str, dict] = {}
        cand_open: list[dict] = []
        day_key, day_count, day_risk = None, 0, 0.0
        loss_streak, last_loss = 0, None
        last_bar_pos = int(np.searchsorted(m1_close_ns, eval_times[0].value, side="right")) if len(eval_times) else 0
        total = len(eval_times)

        def spread_at(pos: int) -> float:
            if has_spread:
                v = m1["spread"].iloc[pos]
                if not pd.isna(v) and v > 0:
                    return float(v)
            return cfg.spread

        for n_eval, t in enumerate(eval_times):
            t_dt = t.to_pydatetime()
            pos = int(np.searchsorted(m1_close_ns, t.value, side="right"))
            # 1) advance open signals/candidates through the M1 bars since the last evaluation
            for p in range(last_bar_pos, pos):
                bar = m1.iloc[p]
                bt = m1_idx[p].to_pydatetime()
                sp = spread_at(p)
                for group in (open_sigs, cand_open):
                    for s in group:
                        allow = bt >= datetime.fromisoformat(s["created_at"]) + timedelta(
                            minutes=1 if cfg.latency_seconds > 0 else 0)
                        if ticks is not None and not ticks.empty:
                            win = ticks[(ticks.index >= m1_idx[p]) & (ticks.index < m1_idx[p] + pd.Timedelta(minutes=1))]
                            if len(win) and allow:
                                for tt, row in win.iterrows():
                                    advance(s, float(row["bid"]), float(row["ask"]), tt.to_pydatetime(), rs)
                                continue
                        simulate_bar(s, bar, bt, sp, ts, allow, self.hours)
                for s in [x for x in open_sigs if SignalStatus(x["status"]).is_terminal]:
                    open_sigs.remove(s)
                    closed.append(s)
                    if outcome(s) == "loss":
                        loss_streak += 1
                        last_loss = datetime.fromisoformat(s["closed_at"])
                    elif outcome(s) in ("win", "breakeven"):
                        loss_streak = 0
                for s in [x for x in cand_open if SignalStatus(x["status"]).is_terminal]:
                    cand_open.remove(s)
            last_bar_pos = pos
            if pos < 2:
                continue
            # 2) evaluate the engine at t
            if not self.hours.is_open(t_dt):
                continue
            frames = fi.at(t_dt)
            bid = float(m1["close"].iloc[pos - 1])
            sp = spread_at(pos - 1)
            try:
                ma = build_analysis(frames, t_dt, price=bid)
            except Exception as e:  # pragma: no cover - defensive
                log.debug("analysis failed at %s: %s", t, e)
                continue
            dk = t_dt.date()
            if dk != day_key:
                day_key, day_count, day_risk = dk, 0, 0.0
            blackout = (False, "")
            if events:
                a, reason, _ = blackout_status(events, t_dt, ts.news, atr_fn(frames["M1"], 14))
                blackout = (a, reason)
            ctx = EngineContext(
                now=t_dt, bid=bid, ask=bid + sp, data_class=DataClass.HISTORICAL, data_ok=True, data_reasons=[],
                hours=self.hours, news_for=news_view, cross_for=cross_view, blackout=blackout, calendar_ok=True,
                signals_today=day_count, risk_used_pct_today=day_risk, consecutive_losses=loss_streak,
                last_loss_at=last_loss, open_signals=len(open_sigs), recent_signals=recent[-20:], origin="backtest",
                provider=data_label, account_balance=cfg.initial_balance)
            res = self.engine.evaluate(ma, ctx, ts)
            regime = _regime(ma)
            if cfg.collect_candidates:
                for c in res.candidates:
                    if c.score is None or c.rejected or c.score.total < cfg.candidate_min_score:
                        continue
                    key = c.setup.key
                    if key in candidates:
                        continue
                    sig = self.engine.build_signal(c, c.score.total, ma, ctx, ts)
                    sig["regime"] = regime
                    sig["cost_r"] = round((sp + 2 * rs.slippage_points + commission_per_oz(rs)) / sig["risk_points"], 4)
                    sig["gates_passed"] = all(g.passed for g in res.gates)
                    candidates[key] = sig
                    cand_open.append(sig)
            if res.signal is not None:
                s = res.signal
                s["regime"] = regime
                s["cost_r"] = round((sp + 2 * rs.slippage_points + commission_per_oz(rs)) / s["risk_points"], 4)
                open_sigs.append(s)
                recent.append(s)
                day_count += 1
                day_risk += rs.risk_per_trade_pct
            if progress and n_eval % 50 == 0:
                progress(n_eval / max(1, total))

        # close anything still open at the end of data at the last close
        last_t = m1_idx[-1].to_pydatetime() + timedelta(minutes=1)
        last_px = float(m1["close"].iloc[-1])
        for s in open_sigs:
            if s.get("fill_price") is not None:
                _close_all(s, last_px, last_t, "end_of_data", SignalStatus.EXPIRED, rs)
            else:
                _close_all(s, last_px, last_t, "end_of_data", SignalStatus.EXPIRED, rs)
            closed.append(s)
        for s in cand_open:
            _close_all(s, last_px, last_t, "end_of_data", SignalStatus.EXPIRED, rs)

        filled = [s for s in closed if s.get("fill_price") is not None]
        not_trig = len(closed) - len(filled)
        metrics = compute_metrics(filled, cfg.initial_balance, rs.risk_per_trade_pct, not_trig)
        mc = monte_carlo([s["realized_r"] for s in filled], risk_pct=rs.risk_per_trade_pct)
        rid = f"BT-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        data_info = {"label": data_label, "bars_m1": len(m1), "first_bar": iso(m1_idx[0].to_pydatetime()),
                     "last_bar": iso(m1_idx[-1].to_pydatetime()), "evaluations": total}
        if progress:
            progress(1.0)
        return BacktestResult(rid, cfg.to_dict(), metrics, closed, list(candidates.values()), mc, assumptions,
                              data_info, round(_time.monotonic() - t0, 2))


def walk_forward(bt: Backtester, m1: pd.DataFrame, base_cfg: BacktestConfig, folds: int = 4,
                 thresholds: tuple[float, ...] = (80, 85, 90), min_trades: int = 5) -> dict:
    """Anchored walk-forward on candidate outcomes.

    The backtest is run once (collecting every scored candidate with its
    independently simulated outcome). For each fold, the publishing threshold
    with the best in-sample expectancy (min ``min_trades``) is chosen and then
    evaluated on the following out-of-sample segment only.
    """
    res = bt.run(m1, BacktestConfig(**{**base_cfg.__dict__, "collect_candidates": True}))
    cands = sorted([c for c in res.candidates if c.get("fill_price") is not None], key=lambda c: c["created_at"])
    if len(cands) < folds * 4:
        return {"note": "not enough candidates for walk-forward", "candidates": len(cands), "backtest_id": res.id}
    times = [c["created_at"] for c in cands]
    edges = np.linspace(0, len(cands), folds + 2).astype(int)
    out = []
    for k in range(1, folds + 1):
        ins = cands[:edges[k]]
        oos = cands[edges[k]:edges[k + 1]]
        best, best_exp = None, -1e9
        for th in thresholds:
            sel = [c["realized_r"] for c in ins if c["score"] >= th]
            if len(sel) >= min_trades and np.mean(sel) > best_exp:
                best, best_exp = th, float(np.mean(sel))
        if best is None:
            out.append({"fold": k, "note": "no threshold with enough in-sample trades"})
            continue
        sel_oos = [c["realized_r"] for c in oos if c["score"] >= best]
        out.append({"fold": k, "in_sample_end": times[edges[k] - 1], "oos_start": times[edges[k]],
                    "oos_end": times[edges[k + 1] - 1], "chosen_threshold": best,
                    "in_sample_expectancy_r": round(best_exp, 4), "oos_trades": len(sel_oos),
                    "oos_expectancy_r": round(float(np.mean(sel_oos)), 4) if sel_oos else None,
                    "oos_win_rate": round(float(np.mean(np.array(sel_oos) > 0.05)), 3) if sel_oos else None})
    oos_all = [f["oos_expectancy_r"] for f in out if f.get("oos_expectancy_r") is not None]
    return {"backtest_id": res.id, "folds": out, "candidates": len(cands),
            "mean_oos_expectancy_r": round(float(np.mean(oos_all)), 4) if oos_all else None,
            "note": "Candidates are simulated independently of portfolio gates (daily limits, open-signal caps)."}
