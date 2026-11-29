"""Agents driven by deterministic market-data analysis: 01, 02, 09, 10, 14."""
from __future__ import annotations

import math

import numpy as np

from app import indicators as ind
from app import regime as rg
from app import strategies as st
from app.agents.base import AnalysisContext, BaseAgent, abstain, approve, reject
from app.risk import estimate_slippage_pct


def closed(candles):
    return [c for c in candles if c.closed] if candles else []


def freshness(ctx: AnalysisContext, tfs=("1h",)) -> dict:
    out = {"snapshot_age_s": round(ctx.market.age_seconds(ctx.now), 1), "data_mode": ctx.market.data_mode.value}
    for tf in tfs:
        q = ctx.market.quality.get(f"candles_{tf}", {})
        out[f"{tf}_stale"] = q.get("stale")
    return out


def opportunity_score(p: st.Precomputed, i: int, direction: int) -> float:
    """0-100 composite: trend alignment, momentum, volume, volatility sanity."""
    s = 0.0
    if direction * (p.ema20[i] - p.ema50[i]) > 0:
        s += 25
    if direction * (p.c[i] - p.ema200[i]) > 0:
        s += 15
    if direction * p.macd_hist[i] > 0:
        s += 15
    if not math.isnan(p.vol_ratio[i]):
        s += min(20, max(0, (p.vol_ratio[i] - 0.8) * 20))
    if not math.isnan(p.adx[i]):
        s += min(15, max(0, (p.adx[i] - 15)))
    r = p.rsi[i]
    if not math.isnan(r) and ((direction > 0 and 45 < r < 72) or (direction < 0 and 28 < r < 55)):
        s += 10
    return round(s, 1)


class MarketScannerAgent(BaseAgent):
    agent_id, name = "01", "Market Scanner"
    specialization = "Scans watchlist, ranks opportunities, generates candidate proposals"
    data_sources = ["exchange OHLCV", "24h ticker"]
    default_params = {"min_score": 55.0, "max_entry_drift_atr": 0.5, "min_quote_volume": 5_000_000}

    async def analyze(self, ctx):
        prm = self.params(ctx)
        cs = closed(ctx.market.candles.get("1h", []))
        if len(cs) < 210:
            return abstain("insufficient 1h history for scanning", freshness=freshness(ctx))
        p = st.precompute(cs)
        i = len(cs) - 1
        d = 1 if ctx.proposal.direction == "long" else -1
        score = opportunity_score(p, i, d)
        price = ctx.market.price or ctx.proposal.current_price
        drift = abs(price - ctx.proposal.entry_price) / p.atr[i]
        ev = [f"opportunity score {score} (min {prm['min_score']})", f"entry drift {drift:.2f} ATR",
              f"volume ratio {p.vol_ratio[i]:.2f}", f"24h change {ctx.market.ticker.change_pct_24h if ctx.market.ticker else 'n/a'}%"]
        reasons = []
        if score < prm["min_score"]:
            reasons.append(f"opportunity score {score} below {prm['min_score']}")
        if drift > prm["max_entry_drift_atr"]:
            reasons.append(f"price moved {drift:.2f} ATR from proposed entry (max {prm['max_entry_drift_atr']})")
        if ctx.market.ticker and ctx.market.ticker.quote_volume_24h is not None and ctx.market.ticker.quote_volume_24h < prm["min_quote_volume"]:
            reasons.append(f"24h quote volume {ctx.market.ticker.quote_volume_24h:,.0f} below filter")
        if reasons:
            return reject(reasons, confidence=0.75, evidence=ev, freshness=freshness(ctx))
        return approve(None, min(0.95, score / 100), ev, freshness=freshness(ctx))


class TechnicalAnalysisAgent(BaseAgent):
    agent_id, name = "02", "Technical Analysis"
    specialization = "Multi-timeframe indicators, structure, patterns, divergences"
    directional = "required"
    data_sources = ["exchange OHLCV 15m/1h/4h/1d"]
    default_params = {"min_score": 0.35, "weights": {"15m": 0.15, "1h": 0.35, "4h": 0.3, "1d": 0.2},
                      "rsi_overbought": 78, "rsi_oversold": 22}

    @staticmethod
    def tf_score(iset: ind.IndicatorSet) -> tuple[float, list[str]]:
        notes, s = [], 0.0
        e = iset.ema
        if e[20] > e[50] > e[200]:
            s += 0.3
            notes.append("EMA20>50>200")
        elif e[20] < e[50] < e[200]:
            s -= 0.3
            notes.append("EMA20<50<200")
        s += 0.15 if iset.close > e[50] else -0.15
        s += 0.15 if iset.macd_hist > 0 else -0.15
        if iset.rsi > 55:
            s += 0.1
        elif iset.rsi < 45:
            s -= 0.1
        if iset.adx > 20:
            s += 0.1 if iset.plus_di > iset.minus_di else -0.1
        s += {"bullish_hh_hl": 0.15, "bearish_lh_ll": -0.15}.get(iset.structure, 0)
        s += 0.05 if iset.close > iset.vwap else -0.05
        notes.append(f"RSI {iset.rsi:.1f}, MACD hist {iset.macd_hist:.4g}, ADX {iset.adx:.1f}, {iset.structure}")
        return max(-1, min(1, s)), notes

    async def analyze(self, ctx):
        prm = self.params(ctx)
        total, wsum, ev = 0.0, 0.0, []
        primary = None
        for tf, w in prm["weights"].items():
            cs = closed(ctx.market.candles.get(tf, []))
            iset = ind.compute(cs) if len(cs) >= 210 else None
            if iset is None:
                ev.append(f"{tf}: insufficient data")
                continue
            sc, notes = self.tf_score(iset)
            total += sc * w
            wsum += w
            ev.append(f"{tf}: score {sc:+.2f} ({'; '.join(notes)})")
            if tf == "1h":
                primary = iset
        if wsum < 0.6 or primary is None:
            return abstain("insufficient multi-timeframe data", ev, freshness(ctx, ("15m", "1h", "4h", "1d")))
        score = total / wsum
        direction = "long" if score > 0.1 else "short" if score < -0.1 else "neutral"
        ev.append(f"weighted MTF score {score:+.3f}")
        ev.append(f"support {[round(x['price'], 6) for x in primary.support[:2]]}, resistance {[round(x['price'], 6) for x in primary.resistance[:2]]}")
        if primary.candles:
            ev.append(f"1h candles: {primary.candles}")
        if primary.patterns:
            ev.append(f"1h chart patterns: {primary.patterns}")
        reasons, risks = [], []
        want = ctx.proposal.direction
        if direction != want:
            reasons.append(f"technical direction {direction} does not support {want}")
        if abs(score) < prm["min_score"]:
            reasons.append(f"|score| {abs(score):.2f} below threshold {prm['min_score']}")
        if want == "long":
            if primary.rsi > prm["rsi_overbought"]:
                reasons.append(f"1h RSI {primary.rsi:.1f} overbought")
            if primary.divergence == "bearish":
                reasons.append("bearish RSI divergence on 1h")
            if {"bearish_engulfing", "evening_star", "shooting_star"} & set(primary.candles):
                risks.append(f"bearish candle pattern {primary.candles}")
            if primary.resistance and (primary.resistance[0]["price"] - ctx.proposal.entry_price) < 0.5 * primary.atr:
                risks.append("entry within 0.5 ATR of resistance")
        else:
            if primary.rsi < prm["rsi_oversold"]:
                reasons.append(f"1h RSI {primary.rsi:.1f} oversold")
            if primary.divergence == "bullish":
                reasons.append("bullish RSI divergence on 1h")
        conf = min(0.95, 0.5 + abs(score) / 2)
        if reasons:
            return reject(reasons, direction, conf, ev, risks, freshness(ctx, ("15m", "1h", "4h", "1d")))
        return approve(direction, conf, ev, risks, freshness(ctx, ("15m", "1h", "4h", "1d")))


class VolumeLiquidityAgent(BaseAgent):
    agent_id, name = "09", "Volume & Liquidity"
    specialization = "Order book depth, spread, slippage, volume profile, execution cost"
    data_sources = ["order book depth", "24h volume", "OHLCV volume"]
    default_params = {"max_spread_pct": 0.1, "max_slippage_pct": 0.15, "min_depth_multiple": 10.0,
                      "min_quote_volume": 10_000_000, "max_cost_to_risk": 0.35}

    async def analyze(self, ctx):
        prm = self.params(ctx)
        book, p = ctx.market.order_book, ctx.proposal
        if book is None or book.mid is None:
            return abstain("order book unavailable", freshness=freshness(ctx))
        side = "buy" if p.direction == "long" else "sell"
        spread = book.spread_pct * 100
        slip = estimate_slippage_pct(book, side, p.quantity)
        levels = book.asks if side == "buy" else book.bids
        band = book.mid * 0.01
        depth_1pct = sum(px * q for px, q in levels if abs(px - book.mid) <= band)
        imbalance = (sum(q for _, q in book.bids[:20]) - sum(q for _, q in book.asks[:20])) / max(
            1e-12, sum(q for _, q in book.bids[:20]) + sum(q for _, q in book.asks[:20]))
        qv = ctx.market.ticker.quote_volume_24h if ctx.market.ticker else None
        depth = book.depth_available
        cost_ratio = (p.est_fees + p.est_slippage) / p.max_risk if p.max_risk else 1
        ev = [f"spread {spread:.4f}%", f"est. slippage {slip if slip is None else round(slip, 4)}%",
              (f"depth within 1% {depth_1pct:,.0f} quote ({depth_1pct / max(p.notional, 1e-9):.1f}x order)" if depth
               else "order-book depth not provided by broker: spread-based check only; slippage modeled as half-spread (min 0.02%)"),
              f"top-20 imbalance {imbalance:+.2f}" if depth else "imbalance: n/a (top of book only)",
              f"24h quote volume {qv:,.0f}" if qv is not None else "24h quote volume: not reported by venue",
              f"cost/risk {cost_ratio:.2f}"]
        reasons, risks = [], []
        if not depth:
            risks.append("no depth data: real slippage may exceed the modeled estimate in fast markets")
        if spread > prm["max_spread_pct"]:
            reasons.append(f"spread {spread:.4f}% > {prm['max_spread_pct']}%")
        if slip is None:
            reasons.append("insufficient visible depth for order size")
        elif slip > prm["max_slippage_pct"]:
            reasons.append(f"estimated slippage {slip:.4f}% > {prm['max_slippage_pct']}%")
        if depth and depth_1pct < prm["min_depth_multiple"] * p.notional:
            reasons.append(f"depth within 1% below {prm['min_depth_multiple']}x order notional")
        if qv is not None and qv < prm["min_quote_volume"]:
            reasons.append(f"24h quote volume {qv:,.0f} below {prm['min_quote_volume']:,}")
        if cost_ratio > prm["max_cost_to_risk"]:
            reasons.append(f"transaction costs are {cost_ratio:.0%} of risk (max {prm['max_cost_to_risk']:.0%})")
        fr = {"order_book_age_s": ctx.market.quality.get("order_book", {}).get("age_seconds"), **freshness(ctx)}
        if reasons:
            return reject(reasons, confidence=0.85, evidence=ev, risks=risks, freshness=fr)
        return approve(None, 0.85 if depth else 0.7, ev, risks, fr)


class MarketRegimeAgent(BaseAgent):
    agent_id, name = "10", "Market Regime"
    specialization = "Classifies trend/volatility regime and strategy compatibility"
    directional = "required"
    data_sources = ["exchange OHLCV 4h/1d"]

    async def analyze(self, ctx):
        res4 = rg.classify(closed(ctx.market.candles.get("4h", [])))
        res1d = rg.classify(closed(ctx.market.candles.get("1d", [])))
        if res4["regime"] == "undetermined":
            return abstain(f"regime undetermined: {res4.get('reason')}", freshness=freshness(ctx, ("4h", "1d")))
        regime = res4["regime"]
        ev = [f"4h regime {regime} ({res4})", f"1d regime {res1d['regime']}"]
        compat = st.COMPATIBLE_REGIMES.get(ctx.proposal.strategy, set())
        direction = res4["direction"]
        reasons = []
        if regime == "abnormal":
            reasons.append("abnormal market conditions (extreme volatility)")
        if regime not in compat:
            reasons.append(f"strategy {ctx.proposal.strategy} incompatible with {regime} regime")
        # trend strategies must align with regime direction; range strategies report neutral-compatible
        if ctx.proposal.strategy in ("trend_following", "momentum", "trend_pullback") and direction != ctx.proposal.direction:
            reasons.append(f"regime direction {direction} conflicts with {ctx.proposal.direction}")
        if res1d.get("direction") not in (None, "neutral", ctx.proposal.direction) and res1d["regime"].startswith("strong"):
            reasons.append(f"daily regime {res1d['regime']} opposes trade")
        vote_dir = ctx.proposal.direction if not reasons else direction
        if reasons:
            return reject(reasons, vote_dir, 0.75, ev, freshness=freshness(ctx, ("4h", "1d")))
        return approve(vote_dir, 0.75, ev, freshness=freshness(ctx, ("4h", "1d")))


def wilson_lower(p: float, n: int, z: float = 1.64) -> float:
    if n <= 0:
        return 0.0
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / denom)


class QuantStrategyAgent(BaseAgent):
    agent_id, name = "14", "Quantitative Strategy"
    specialization = "Validated quant models, probability calibration, expected value"
    directional = "required"
    data_sources = ["exchange OHLCV 1h", "strategy validation records"]
    default_params = {"min_trades": 30}

    async def analyze(self, ctx):
        prm = self.params(ctx)
        key = ctx.proposal.strategy
        val = ctx.strategy_status.get(key)
        if not val or val.get("status") != "validated":
            return reject([f"strategy '{key}' has not passed validation (status: {val.get('status') if val else 'none'})"],
                          confidence=0.95, evidence=["only validated strategies may trade"])
        vsrc = val.get("data_source")
        mode = ctx.market.data_mode.value
        if mode == "SIMULATED" and vsrc != "SIMULATED":
            return reject(["validation data source does not match simulated mode"], confidence=0.9)
        if mode != "SIMULATED" and vsrc == "SIMULATED":
            return reject(["strategy validated only on SIMULATED data; real-data validation required"], confidence=0.95)
        cs = closed(ctx.market.candles.get("1h", []))
        if len(cs) < 210:
            return abstain("insufficient history")
        p = st.precompute(cs)
        sig = st.signals(key, p, val.get("params"), allow_short=ctx.risk_config.allow_short)
        recent = sig[-3:]
        d = 1 if ctx.proposal.direction == "long" else -1
        m = val.get("metrics", {})
        n = int(m.get("trades", 0))
        win = float(m.get("win_rate", 0)) / 100
        avg_w, avg_l = float(m.get("avg_win_r", 0)), float(m.get("avg_loss_r", 1))
        p_lb = wilson_lower(win, n)
        ev_lb = p_lb * avg_w - (1 - p_lb) * avg_l
        breakeven = avg_l / (avg_w + avg_l) if (avg_w + avg_l) > 0 else 1
        ev = [f"signal last 3 bars {recent.tolist()}", f"validated on {vsrc}: {n} trades, win rate {win:.1%}",
              f"win-rate 95% lower bound {p_lb:.1%} vs breakeven {breakeven:.1%}",
              f"EV (lower bound) {ev_lb:+.3f} R per trade"]
        reasons = []
        if d not in recent:
            reasons.append("strategy signal not active for proposal direction")
        if n < prm["min_trades"]:
            reasons.append(f"validation sample {n} < {prm['min_trades']} trades")
        if ev_lb <= 0:
            reasons.append(f"lower-bound expected value {ev_lb:+.3f}R is not positive")
        if reasons:
            return reject(reasons, ctx.proposal.direction if d in recent else "neutral", 0.8, ev)
        return approve(ctx.proposal.direction, min(0.9, 0.5 + p_lb / 2), ev)


__all__ = ["MarketScannerAgent", "TechnicalAnalysisAgent", "VolumeLiquidityAgent", "MarketRegimeAgent",
           "QuantStrategyAgent", "opportunity_score", "closed", "wilson_lower", "np"]
