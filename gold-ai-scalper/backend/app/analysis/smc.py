"""Smart Money Concepts with explicit, configurable definitions.

* **FVG** (3-candle imbalance at bar i): bullish if ``low[i] > high[i-2]``
  (zone = [high[i-2], low[i]]); bearish if ``high[i] < low[i-2]`` (zone =
  [high[i], low[i-2]]). Ignored when smaller than ``fvg_min_atr`` x ATR.
  *Mitigated* once price trades into the zone; *filled* once a close goes
  through the far edge. A filled FVG becomes an **inverse FVG** with the
  opposite direction.
* **Order block**: the last opposite-colour candle before a displacement leg
  that broke structure (bullish OB = last bearish candle before a bullish
  BOS/CHoCH/MSS). Zone = that candle's [low, high]. Mitigated when revisited.
* **Breaker block**: an order block that is invalidated (close beyond it) after
  its leg swept liquidity (took a prior swing) — it flips direction.
* **Mitigation block**: an invalidated order block whose leg did *not* sweep
  liquidity — it also flips, but is weaker.
* **Equal highs/lows**: >= 2 confirmed swings within ``eq_tol_atr`` x ATR.
* **Buy-side liquidity (BSL)**: resting above swing highs / EQH; **sell-side
  (SSL)** below swing lows / EQL. *External* = dealing range extremes;
  *internal* = swings inside the range.
* **Liquidity sweep**: a bar trades beyond a liquidity level by >= ``sweep_min``
  but *closes back* inside it.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.analysis.structure import StructureState, Swing
from app.domain import Zone


@dataclass
class SMCParams:
    fvg_min_atr: float = 0.15
    eq_tol_atr: float = 0.12
    sweep_min_atr: float = 0.05
    ob_lookback: int = 12  # bars searched before the breaking leg for the OB candle
    max_zones: int = 12


def find_fvgs(df: pd.DataFrame, atr: pd.Series, tf: str, p: SMCParams = SMCParams()) -> list[Zone]:
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    a = atr.to_numpy()
    zones: list[Zone] = []
    n = len(df)
    for i in range(2, n):
        if np.isnan(a[i]):
            continue
        if l[i] > h[i - 2] and (l[i] - h[i - 2]) >= p.fvg_min_atr * a[i]:
            zones.append(Zone("fvg", "bullish", float(l[i]), float(h[i - 2]), df.index[i], tf, meta={"idx": i}))
        elif h[i] < l[i - 2] and (l[i - 2] - h[i]) >= p.fvg_min_atr * a[i]:
            zones.append(Zone("fvg", "bearish", float(l[i - 2]), float(h[i]), df.index[i], tf, meta={"idx": i}))
    out: list[Zone] = []
    for z in zones:
        i0 = z.meta["idx"]
        after_l, after_h, after_c = l[i0 + 1:], h[i0 + 1:], c[i0 + 1:]
        if z.direction == "bullish":
            z.mitigated = bool((after_l <= z.top).any())
            filled = bool((after_c < z.bottom).any())
        else:
            z.mitigated = bool((after_h >= z.bottom).any())
            filled = bool((after_c > z.top).any())
        if filled:
            # inverse FVG: the gap failed; it now acts in the opposite direction
            fill_rel = int(np.argmax(after_c < z.bottom)) if z.direction == "bullish" else int(np.argmax(after_c > z.top))
            fill_idx = i0 + 1 + fill_rel
            inv = Zone("ifvg", "bearish" if z.direction == "bullish" else "bullish", z.top, z.bottom,
                       df.index[fill_idx], tf, meta={"idx": fill_idx, "origin": z.time.isoformat()})
            post_h, post_l = h[fill_idx + 1:], l[fill_idx + 1:]
            inv.mitigated = bool((post_h >= inv.bottom).any()) if inv.direction == "bearish" else bool((post_l <= inv.top).any())
            out.append(inv)
        else:
            out.append(z)
    return out[-p.max_zones * 2:]


def find_order_blocks(df: pd.DataFrame, state: StructureState, tf: str, p: SMCParams = SMCParams()) -> list[Zone]:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    zones: list[Zone] = []
    swings_by_idx = {s.idx: s for s in state.swings}
    for ev in state.events:
        start = ev.swing_idx  # the leg that broke structure starts around the opposite swing before the break
        lo_bound = max(0, start - p.ob_lookback)
        cand = None
        if ev.direction == "bullish":
            # last bearish candle before the up-leg's low point
            leg_low_idx = lo_bound + int(np.argmin(l[lo_bound:ev.idx + 1]))
            for j in range(leg_low_idx, lo_bound - 1, -1):
                if c[j] < o[j]:
                    cand = j
                    break
        else:
            leg_high_idx = lo_bound + int(np.argmax(h[lo_bound:ev.idx + 1]))
            for j in range(leg_high_idx, lo_bound - 1, -1):
                if c[j] > o[j]:
                    cand = j
                    break
        if cand is None:
            continue
        swept = _leg_swept_liquidity(state.swings, cand, ev, l, h)
        z = Zone("order_block", ev.direction, float(h[cand]), float(l[cand]), df.index[cand], tf,
                 meta={"idx": cand, "event": ev.kind, "event_idx": ev.idx, "displacement": ev.displacement,
                       "swept_liquidity": swept})
        _classify_ob_lifecycle(z, ev.idx, o, h, l, c, df.index)
        zones.append(z)
    # de-duplicate by candle
    seen, uniq = set(), []
    for z in zones:
        key = (z.meta["idx"], z.kind, z.direction)
        if key not in seen:
            seen.add(key)
            uniq.append(z)
    return uniq[-p.max_zones:]


def _leg_swept_liquidity(swings: list[Swing], cand: int, ev, l, h) -> bool:
    """Did the leg's origin take out an earlier swing (a liquidity grab)?"""
    prior = [s for s in swings if s.confirmed_idx < cand]
    if ev.direction == "bullish":
        lows = [s.price for s in prior if s.kind == "low"]
        return bool(lows) and float(np.min(l[cand:ev.idx + 1])) < lows[-1]
    highs = [s.price for s in prior if s.kind == "high"]
    return bool(highs) and float(np.max(h[cand:ev.idx + 1])) > highs[-1]


def _classify_ob_lifecycle(z: Zone, from_idx: int, o, h, l, c, index) -> None:
    after = slice(from_idx + 1, len(c))
    if z.direction == "bullish":
        z.mitigated = bool((l[after] <= z.top).any())
        broken = c[after] < z.bottom
    else:
        z.mitigated = bool((h[after] >= z.bottom).any())
        broken = c[after] > z.top
    if broken.any():
        k = from_idx + 1 + int(np.argmax(broken))
        z.kind = "breaker" if z.meta.get("swept_liquidity") else "mitigation"
        z.direction = "bearish" if z.direction == "bullish" else "bullish"
        z.meta["flipped_at"] = index[k].isoformat()
        post = slice(k + 1, len(c))
        z.mitigated = bool((h[post] >= z.bottom).any()) if z.direction == "bearish" else bool((l[post] <= z.top).any())


@dataclass
class LiquidityLevel:
    price: float
    side: str  # buy_side (above highs) / sell_side (below lows)
    kind: str  # swing / equal_highs / equal_lows / pdh / pdl / pwh / pwl / asian_high / asian_low / session_high...
    scope: str  # internal / external
    time: pd.Timestamp | None = None
    swept: bool = False
    touches: int = 1

    def to_dict(self) -> dict:
        return {"price": self.price, "side": self.side, "kind": self.kind, "scope": self.scope,
                "time": self.time.isoformat() if self.time is not None else None, "swept": self.swept,
                "touches": self.touches}


def liquidity_levels(df: pd.DataFrame, state: StructureState, atr_value: float, rng: tuple[float, float] | None,
                     p: SMCParams = SMCParams(), lookback: int = 150) -> list[LiquidityLevel]:
    n = len(df)
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    tol = p.eq_tol_atr * atr_value
    highs = [s for s in state.swings if s.kind == "high" and s.idx >= n - lookback]
    lows = [s for s in state.swings if s.kind == "low" and s.idx >= n - lookback]
    levels: list[LiquidityLevel] = []

    def scope_of(price: float) -> str:
        if rng and (abs(price - rng[0]) <= tol or abs(price - rng[1]) <= tol):
            return "external"
        return "internal"

    for group, side, eq_kind in ((highs, "buy_side", "equal_highs"), (lows, "sell_side", "equal_lows")):
        used = set()
        for i, s in enumerate(group):
            if i in used:
                continue
            cluster = [s] + [t for j, t in enumerate(group) if j > i and abs(t.price - s.price) <= tol]
            for j, t in enumerate(group):
                if j > i and abs(t.price - s.price) <= tol:
                    used.add(j)
            price = max(t.price for t in cluster) if side == "buy_side" else min(t.price for t in cluster)
            last_idx = max(t.idx for t in cluster)
            after = slice(max(t.confirmed_idx for t in cluster) + 1, n)
            swept = bool((h[after] > price).any()) if side == "buy_side" else bool((l[after] < price).any())
            levels.append(LiquidityLevel(price, side, eq_kind if len(cluster) > 1 else "swing", scope_of(price),
                                         df.index[last_idx], swept, len(cluster)))
    return levels


@dataclass
class Sweep:
    idx: int
    time: pd.Timestamp
    direction: str  # bullish sweep = took SSL and closed back above (reversal up)
    level: float
    kind: str
    extreme: float  # wick extreme beyond level


def detect_sweeps(df: pd.DataFrame, levels: list[tuple[float, str, str]], atr_value: float, within: int = 12,
                  p: SMCParams = SMCParams()) -> list[Sweep]:
    """Sweeps in the last ``within`` bars of ``levels`` = [(price, side, kind)].

    A level only counts if it existed before the sweep bar (callers pass levels
    derived from data strictly before the window or from prior sessions)."""
    n = len(df)
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    out: list[Sweep] = []
    min_pen = p.sweep_min_atr * atr_value
    for i in range(max(1, n - within), n):
        for price, side, kind in levels:
            if side == "sell_side" and l[i] < price - min_pen and c[i] > price:
                # level must not have been traded through in the bars before i within the window
                if (l[max(0, i - within):i] < price).any():
                    continue
                out.append(Sweep(i, df.index[i], "bullish", price, kind, float(l[i])))
            elif side == "buy_side" and h[i] > price + min_pen and c[i] < price:
                if (h[max(0, i - within):i] > price).any():
                    continue
                out.append(Sweep(i, df.index[i], "bearish", price, kind, float(h[i])))
    return out
