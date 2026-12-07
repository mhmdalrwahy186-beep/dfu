"""Strategy modules. Each is independent, configurable and testable.

All parameters have documented defaults and can be overridden from the
Settings page (``strategies.<name>.params``).
"""
from __future__ import annotations

import pandas as pd

from app.analysis import smc
from app.analysis.ict import ote_zone
from app.analysis.mtf import MarketAnalysis, combine_trend
from app.domain import Direction
from app.strategies.base import (Setup, clamp01, fresh_zones, in_discount, liquidity_targets, m1_confirmation,
                                 zone_overlap)

LIQ_KIND_WEIGHT = {"pdh": 1.0, "pdl": 1.0, "pwh": 1.0, "pwl": 1.0, "asian_high": 0.95, "asian_low": 0.95,
                   "london_high": 0.95, "london_low": 0.95, "new_york_high": 0.9, "new_york_low": 0.9,
                   "equal_highs": 0.9, "equal_lows": 0.9, "swing_external": 0.8, "swing": 0.6}
EVENT_WEIGHT = {"MSS": 1.0, "CHoCH": 0.75, "BOS": 0.6}


def _dir(d: str) -> Direction:
    return Direction.BUY if d == "bullish" else Direction.SELL


class LiquiditySweepReversal:
    """Liquidity sweep -> structure shift (CHoCH/MSS) -> entry at FVG/OB.

    params: sweep_window_bars (12), max_entry_distance_atr (1.5), max_zone_atr (1.5)
    """

    name = "liquidity_sweep_reversal"
    label = "Liquidity Sweep + CHoCH/MSS + FVG/OB"

    def evaluate(self, ma: MarketAnalysis, params: dict) -> list[Setup]:
        m5, m1 = ma.get("M5"), ma.get("M1")
        if m5 is None or m1 is None or ma.price is None:
            return []
        within = int(params.get("sweep_window_bars", 12))
        max_dist = float(params.get("max_entry_distance_atr", 1.5)) * m5.atr
        max_zone = float(params.get("max_zone_atr", 1.5)) * m5.atr
        n = len(m5.df)
        window_start = n - within
        levels: list[tuple[float, str, str]] = []
        for lv in m5.liquidity:
            # only levels whose swings were confirmed before the sweep window
            if lv.time is not None and m5.df.index.get_indexer([lv.time])[0] < window_start - 3:
                kind = "swing_external" if (lv.kind == "swing" and lv.scope == "external") else lv.kind
                levels.append((lv.price, lv.side, kind))
        lv_ict = ma.ict.get("levels") or {}
        for k in ("pdh", "pwh"):
            if k in lv_ict:
                levels.append((lv_ict[k], "buy_side", k))
        for k in ("pdl", "pwl"):
            if k in lv_ict:
                levels.append((lv_ict[k], "sell_side", k))
        ar = ma.ict.get("asian_range")
        if ar:
            levels += [(ar["high"], "buy_side", "asian_high"), (ar["low"], "sell_side", "asian_low")]
        for sess, r in (ma.ict.get("sessions") or {}).items():
            if r.get("complete"):
                levels += [(r["high"], "buy_side", f"{sess}_high"), (r["low"], "sell_side", f"{sess}_low")]
        sweeps = smc.detect_sweeps(m5.df, levels, m5.atr, within=within)
        setups: list[Setup] = []
        for sw in sorted(sweeps, key=lambda s: -s.idx)[:3]:
            direction = _dir(sw.direction)
            dname = sw.direction
            events = [e for e in m5.state.events + m1.state.events if e.time >= sw.time and e.direction == dname]
            if not events:
                continue
            ev = max(events, key=lambda e: EVENT_WEIGHT.get(e.kind, 0.5))
            zones = fresh_zones(m5.fvgs + m1.fvgs, dname, sw.time) or fresh_zones(m5.order_blocks + m1.order_blocks, dname,
                                                                                    sw.time - pd.Timedelta(minutes=30))
            if not zones:
                continue
            zone = min(zones, key=lambda z: abs(z.mid - ma.price))
            if zone.top - zone.bottom > max_zone:
                continue
            if direction is Direction.BUY and (ma.price - zone.top > max_dist or ma.price < sw.extreme):
                continue
            if direction is Direction.SELL and (zone.bottom - ma.price > max_dist or ma.price > sw.extreme):
                continue
            overlap_ob = any(zone_overlap((zone.bottom, zone.top), (ob.bottom, ob.top))
                             for ob in fresh_zones(m5.order_blocks, dname))
            zone_score = 0.55 + (0.2 if overlap_ob else 0) + 0.25 * in_discount(ma, zone.mid, direction)
            m15 = ma.get("M15")
            m15_align = 1.0 if m15 and combine_trend(m15.trend, m15.ema_trend) == dname else 0.6
            structure = clamp01(EVENT_WEIGHT.get(ev.kind, 0.5) * (0.7 + 0.3 * m15_align))
            liq = LIQ_KIND_WEIGHT.get(sw.kind, 0.6)
            s = Setup(
                strategy=self.name, direction=direction, entry_low=zone.bottom, entry_high=zone.top,
                invalidation=sw.extreme, structure_score=structure, liquidity_score=liq, zone_score=clamp01(zone_score),
                setup_time=sw.time,
                reasons=[f"{sw.kind.replace('_', ' ')} liquidity swept at {sw.level:.2f}",
                         f"{ev.kind} {dname} on {'M1' if ev in m1.state.events else 'M5'} at {ev.level:.2f}"
                         + (" with displacement" if ev.displacement else ""),
                         f"entry at {zone.kind.upper()} {zone.timeframe} {zone.bottom:.2f}-{zone.top:.2f}"
                         + (" overlapping order block" if overlap_ob else "")],
                invalidation_conditions=[f"price trades beyond the sweep extreme {sw.extreme:.2f}",
                                         f"a closed M5 candle beyond the {zone.kind.upper()} zone before entry"],
                tags=["liquidity_sweep", ev.kind.lower(), zone.kind],
                meta={"sweep_level": sw.level, "sweep_kind": sw.kind, "event": ev.kind},
            )
            s.targets = liquidity_targets(ma, direction, ma.price)
            s.confirmed = m1_confirmation(ma, direction, (zone.bottom, zone.top), since=sw.time)
            setups.append(s)
        return setups[:1]


class TrendPullbackOTE:
    """HTF trend + M5 pullback into OTE (61.8-78.6%) with FVG/OB confluence.

    params: ote_low (0.618), ote_high (0.786), min_leg_atr (2.0)
    """

    name = "trend_pullback_ote"
    label = "Trend Pullback (OTE + FVG/OB)"

    def evaluate(self, ma: MarketAnalysis, params: dict) -> list[Setup]:
        m5 = ma.get("M5")
        if m5 is None or ma.price is None or ma.bias not in ("bullish", "bearish"):
            return []
        dname = ma.bias
        direction = _dir(dname)
        m15 = ma.get("M15")
        if m15 is not None and combine_trend(m15.trend, m15.ema_trend) not in (dname, "neutral"):
            return []
        bos = [e for e in m5.state.events if e.direction == dname][-1:] if m5.state.events else []
        if not bos:
            return []
        ev = bos[0]
        n = len(m5.df)
        if ev.idx < n - 48:  # impulse older than 4h on M5 is stale
            return []
        df = m5.df
        origin_idx = ev.swing_idx
        lo_i = max(0, origin_idx - 30)
        if direction is Direction.BUY:
            leg_start_idx = lo_i + int(df["low"].iloc[lo_i:ev.idx + 1].to_numpy().argmin())
            leg_start = float(df["low"].iloc[leg_start_idx])
            leg_end = float(df["high"].iloc[leg_start_idx:].max())
        else:
            leg_start_idx = lo_i + int(df["high"].iloc[lo_i:ev.idx + 1].to_numpy().argmax())
            leg_start = float(df["high"].iloc[leg_start_idx])
            leg_end = float(df["low"].iloc[leg_start_idx:].min())
        if abs(leg_end - leg_start) < float(params.get("min_leg_atr", 2.0)) * m5.atr:
            return []
        ote = ote_zone(leg_start, leg_end, float(params.get("ote_low", 0.618)), float(params.get("ote_high", 0.786)))
        p = ma.price
        # pullback must be in progress: price between leg end and leg start, not beyond the origin
        if direction is Direction.BUY and not (leg_start < p < leg_end):
            return []
        if direction is Direction.SELL and not (leg_end < p < leg_start):
            return []
        conf_zones = fresh_zones(m5.fvgs + m5.order_blocks, dname, df.index[leg_start_idx])
        entry = None
        overlap_kind = None
        for z in conf_zones:
            ov = zone_overlap(ote, (z.bottom, z.top))
            if ov:
                entry, overlap_kind = ov, z.kind
                break
        if entry is None:
            return []
        if entry[1] - entry[0] < 0.1 * m5.atr:  # degenerate overlap -> use the OTE band core
            mid = (entry[0] + entry[1]) / 2
            entry = (mid - 0.1 * m5.atr, mid + 0.1 * m5.atr)
        internal_sweep = any(
            lv.swept and lv.scope == "internal" and lv.side == ("sell_side" if direction is Direction.BUY else "buy_side")
            for lv in m5.liquidity if lv.time is not None and lv.time >= df.index[leg_start_idx])
        m15_align = 1.0 if m15 and combine_trend(m15.trend, m15.ema_trend) == dname else 0.7
        s = Setup(
            strategy=self.name, direction=direction, entry_low=entry[0], entry_high=entry[1],
            invalidation=leg_start, structure_score=clamp01(EVENT_WEIGHT.get(ev.kind, 0.6) * 0.4 + 0.6 * m15_align),
            liquidity_score=0.6 + (0.3 if internal_sweep else 0.0),
            zone_score=clamp01(0.6 + 0.2 + 0.2 * in_discount(ma, (entry[0] + entry[1]) / 2, direction)),
            setup_time=ev.time,
            reasons=[f"HTF bias {dname} (H4/H1)", f"M5 {ev.kind} {dname} impulse {leg_start:.2f}->{leg_end:.2f}",
                     f"OTE {ote[0]:.2f}-{ote[1]:.2f} overlaps {overlap_kind.upper()}"]
                    + (["internal liquidity taken during pullback"] if internal_sweep else []),
            invalidation_conditions=[f"price beyond impulse origin {leg_start:.2f}",
                                     "HTF bias flips (H1 structure break against the trade)"],
            tags=["ote", "trend", overlap_kind],
            meta={"leg_start": leg_start, "leg_end": leg_end, "ote": list(ote)},
        )
        s.targets = [leg_end] + [t for t in liquidity_targets(ma, direction, p) if t != round(leg_end, 2)]
        s.confirmed = m1_confirmation(ma, direction, entry)
        return [s]


class BreakoutRetest:
    """M15 range/level breakout with displacement, retested on M5.

    params: retest_tol_atr (0.25), max_bars_since_break (16)
    """

    name = "breakout_retest"
    label = "Breakout & Retest"

    def evaluate(self, ma: MarketAnalysis, params: dict) -> list[Setup]:
        m15, m5 = ma.get("M15"), ma.get("M5")
        if m15 is None or m5 is None or ma.price is None:
            return []
        tol = float(params.get("retest_tol_atr", 0.25)) * m15.atr
        recent = [e for e in m15.state.events if e.idx >= len(m15.df) - int(params.get("max_bars_since_break", 16))
                  and e.displacement]
        if not recent:
            return []
        ev = recent[-1]
        dname = ev.direction
        direction = _dir(dname)
        level = ev.level
        after = m5.df[m5.df.index > ev.time]
        if after.empty:
            return []
        p = ma.price
        if direction is Direction.BUY:
            retested = bool((after["low"] <= level + tol).any()) and bool((after["close"] > level).all())
            if not retested or p < level - tol:
                return []
            zone = (level - 0.15 * m15.atr, level + tol)
            invalid = min(float(after["low"].min()), level - 0.5 * m15.atr)
        else:
            retested = bool((after["high"] >= level - tol).any()) and bool((after["close"] < level).all())
            if not retested or p > level + tol:
                return []
            zone = (level - tol, level + 0.15 * m15.atr)
            invalid = max(float(after["high"].max()), level + 0.5 * m15.atr)
        touches = max([lvl["touches"] for lvl in m15.sr if abs(lvl["price"] - level) <= tol] or [1])
        s = Setup(
            strategy=self.name, direction=direction, entry_low=zone[0], entry_high=zone[1], invalidation=invalid,
            structure_score=clamp01(0.6 + 0.4 * (1.0 if ma.bias == dname else 0.3)),
            liquidity_score=clamp01(0.45 + 0.15 * min(touches, 3)),
            zone_score=clamp01(0.55 + 0.25 * in_discount(ma, (zone[0] + zone[1]) / 2, direction) + 0.1),
            setup_time=ev.time,
            reasons=[f"M15 {ev.kind} {dname} with displacement through {level:.2f}",
                     f"level retested on M5 and held ({touches} prior touches)"],
            invalidation_conditions=[f"M5 close back through {level:.2f}", f"price beyond {invalid:.2f}"],
            tags=["breakout", "retest"], meta={"level": level},
        )
        s.targets = liquidity_targets(ma, direction, p)
        s.confirmed = m1_confirmation(ma, direction, zone)
        return [s]


class MeanReversion:
    """Range regime fade: M15 ADX low, M5 Bollinger band re-entry with RSI extreme.

    Disabled by default; scalping against momentum is high risk.
    params: max_adx (18), rsi_low (30), rsi_high (70)
    """

    name = "mean_reversion"
    label = "Mean Reversion (Range)"

    def evaluate(self, ma: MarketAnalysis, params: dict) -> list[Setup]:
        m15, m5 = ma.get("M15"), ma.get("M5")
        if m15 is None or m5 is None or ma.price is None or len(m5.df) < 3:
            return []
        adx_v = m15.last("adx")
        if adx_v is None or adx_v > float(params.get("max_adx", 18)) or not m15.range.get("in_range"):
            return []
        prev_close, close = float(m5.df["close"].iloc[-2]), float(m5.df["close"].iloc[-1])
        lower_prev, upper_prev = m5.prev("bb_lower"), m5.prev("bb_upper")
        lower, upper, mid = m5.last("bb_lower"), m5.last("bb_upper"), m5.last("bb_mid")
        r_prev = m5.prev("rsi")
        if None in (lower_prev, upper_prev, lower, upper, mid, r_prev):
            return []
        a = m5.atr
        if prev_close < lower_prev and close > lower and r_prev < float(params.get("rsi_low", 30)):
            direction, ext = Direction.BUY, float(m5.df["low"].iloc[-2:].min())
            zone = (close - 0.25 * a, close)
        elif prev_close > upper_prev and close < upper and r_prev > float(params.get("rsi_high", 70)):
            direction, ext = Direction.SELL, float(m5.df["high"].iloc[-2:].max())
            zone = (close, close + 0.25 * a)
        else:
            return []
        s = Setup(
            strategy=self.name, direction=direction, entry_low=zone[0], entry_high=zone[1], invalidation=ext,
            structure_score=0.45, liquidity_score=0.5, zone_score=0.6, setup_time=m5.df.index[-1],
            reasons=[f"M15 range regime (ADX {adx_v:.1f})", "M5 close back inside Bollinger band after RSI extreme"],
            invalidation_conditions=[f"price beyond {ext:.2f}", "M15 range breaks with displacement"],
            tags=["mean_reversion"], targets=[mid],
        )
        s.confirmed = True  # the re-entry close itself is the confirmation
        return [s]


STRATEGIES = {s.name: s for s in (LiquiditySweepReversal(), TrendPullbackOTE(), BreakoutRetest(), MeanReversion())}
