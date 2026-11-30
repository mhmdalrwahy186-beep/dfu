"""Agent 21 - Smart Money Concepts (SMC) analysis.

Deterministic detection on closed candles of the entry timeframe (1h) with 4h context:
swing structure, Break of Structure (BOS), Change of Character (CHoCH), Fair Value Gaps (FVG),
Order Blocks (OB), liquidity sweeps and premium / discount zones.

These concepts are treated as TESTABLE HYPOTHESES, not guaranteed market behaviour. The agent rejects
only on clear contrary structure (a fresh CHoCH or liquidity sweep against the trade, or entering
at an extreme of the dealing range); everything else is reported as evidence or risk.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.agents.base import BaseAgent, abstain, approve, reject
from app.agents.market_agents import closed, freshness


@dataclass
class SMCState:
    trend: str = "neutral"                      # bullish | bearish | neutral (from the last BOS)
    events: list[tuple[int, str]] = field(default_factory=list)   # (bar index, "BOS_up" | "BOS_down" | "CHoCH_up" | "CHoCH_down")
    fvgs: list[dict] = field(default_factory=list)                # unfilled gaps {"type", "low", "high", "index"}
    order_blocks: list[dict] = field(default_factory=list)        # {"type", "low", "high", "index"}
    sweeps: list[tuple[int, str]] = field(default_factory=list)   # (index, "sweep_high" | "sweep_low")
    range_low: float | None = None
    range_high: float | None = None
    position: float | None = None               # 0 = range low (discount), 1 = range high (premium)


def swings(h, low, n: int = 3) -> tuple[list[int], list[int]]:
    """Fractal swing points confirmed by n bars on each side (no look-ahead beyond the confirmed bar)."""
    highs, lows = [], []
    for i in range(n, len(h) - n):
        if h[i] == max(h[i - n:i + n + 1]):
            highs.append(i)
        if low[i] == min(low[i - n:i + n + 1]):
            lows.append(i)
    return highs, lows


def analyze_smc(candles, lookback: int = 150) -> SMCState:
    cs = candles[-lookback:]
    o = [c.open for c in cs]
    h = [c.high for c in cs]
    low = [c.low for c in cs]
    c = [c.close for c in cs]
    st = SMCState()
    if len(cs) < 30:
        return st
    sh, sl = swings(h, low)
    # structure breaks: a close beyond the most recent confirmed swing
    last_hi = last_lo = None
    hi_i = lo_i = 0
    for i in range(len(cs)):
        while hi_i < len(sh) and sh[hi_i] + 3 < i:  # swing confirmed 3 bars after it formed
            last_hi = sh[hi_i]
            hi_i += 1
        while lo_i < len(sl) and sl[lo_i] + 3 < i:
            last_lo = sl[lo_i]
            lo_i += 1
        if last_hi is not None and c[i] > h[last_hi] and (i == 0 or c[i - 1] <= h[last_hi]):
            kind = "CHoCH_up" if st.trend == "bearish" else "BOS_up"
            st.events.append((i, kind))
            st.trend = "bullish"
            # order block: last down candle before the break
            for j in range(i - 1, max(i - 15, 0), -1):
                if c[j] < o[j]:
                    st.order_blocks.append({"type": "bullish", "low": low[j], "high": h[j], "index": j})
                    break
        if last_lo is not None and c[i] < low[last_lo] and (i == 0 or c[i - 1] >= low[last_lo]):
            kind = "CHoCH_down" if st.trend == "bullish" else "BOS_down"
            st.events.append((i, kind))
            st.trend = "bearish"
            for j in range(i - 1, max(i - 15, 0), -1):
                if c[j] > o[j]:
                    st.order_blocks.append({"type": "bearish", "low": low[j], "high": h[j], "index": j})
                    break
        # liquidity sweep: wick beyond the last swing, close back inside
        if last_hi is not None and h[i] > h[last_hi] and c[i] < h[last_hi]:
            st.sweeps.append((i, "sweep_high"))
        if last_lo is not None and low[i] < low[last_lo] and c[i] > low[last_lo]:
            st.sweeps.append((i, "sweep_low"))
    # fair value gaps (3-candle imbalance), kept only while unfilled
    for i in range(2, len(cs)):
        if low[i] > h[i - 2]:
            gap = {"type": "bullish", "low": h[i - 2], "high": low[i], "index": i}
            if min(low[i + 1:], default=float("inf")) > gap["low"]:
                st.fvgs.append(gap)
        if h[i] < low[i - 2]:
            gap = {"type": "bearish", "low": h[i], "high": low[i - 2], "index": i}
            if max(h[i + 1:], default=float("-inf")) < gap["high"]:
                st.fvgs.append(gap)
    # dealing range: last 100 bars
    rng = cs[-100:]
    st.range_low, st.range_high = min(x.low for x in rng), max(x.high for x in rng)
    if st.range_high > st.range_low:
        st.position = (c[-1] - st.range_low) / (st.range_high - st.range_low)
    st.order_blocks = st.order_blocks[-4:]
    st.fvgs = st.fvgs[-4:]
    return st


class SmartMoneyAgent(BaseAgent):
    agent_id, name = "21", "Smart Money Concepts"
    specialization = "Market structure (BOS/CHoCH), order blocks, fair value gaps, liquidity sweeps, premium/discount"
    directional = "optional"
    data_sources = ["OHLCV 1h (entry) and 4h (context)"]
    default_params = {"recent_bars": 8, "sweep_bars": 3, "extreme_zone": 0.92}

    async def analyze(self, ctx):
        prm = self.params(ctx)
        h1 = closed(ctx.market.candles.get("1h", []))
        h4 = closed(ctx.market.candles.get("4h", []))
        fr = freshness(ctx, ("1h", "4h"))
        if len(h1) < 60:
            return abstain("insufficient 1h history for structure analysis", [f"1h bars: {len(h1)}"], fr)
        s1, s4 = analyze_smc(h1), analyze_smc(h4) if len(h4) >= 60 else SMCState()
        n = len(h1[-150:])
        want = ctx.proposal.direction
        bull = want == "long"
        ev = [f"1h structure: {s1.trend}; 4h structure: {s4.trend}"]
        recent = [(i, k) for i, k in s1.events if i >= n - prm["recent_bars"]]
        if s1.events:
            i, k = s1.events[-1]
            ev.append(f"last 1h structure event: {k} {n - 1 - i} bars ago")
        if s1.position is not None:
            zone = "premium" if s1.position > 0.5 else "discount"
            ev.append(f"price at {s1.position:.0%} of the 100-bar dealing range ({zone})")
        ob = [b for b in s1.order_blocks if b["type"] == ("bullish" if bull else "bearish")]
        if ob:
            ev.append(f"{ob[-1]['type']} order block {ob[-1]['low']:.5g}-{ob[-1]['high']:.5g}")
        fv = [g for g in s1.fvgs if g["type"] == ("bullish" if bull else "bearish")]
        if fv:
            ev.append(f"unfilled {fv[-1]['type']} FVG {fv[-1]['low']:.5g}-{fv[-1]['high']:.5g}")
        reasons, risks = [], []
        against_choch = "CHoCH_down" if bull else "CHoCH_up"
        if any(k == against_choch for _, k in recent):
            reasons.append(f"fresh {against_choch} on 1h: structure turned against the {want}")
        against_sweep = "sweep_high" if bull else "sweep_low"
        if any(k == against_sweep and i >= n - prm["sweep_bars"] for i, k in s1.sweeps):
            reasons.append(f"liquidity sweep of {'highs' if bull else 'lows'} in the last {prm['sweep_bars']} bars (reversal risk)")
        if s1.position is not None:
            if bull and s1.position > prm["extreme_zone"]:
                reasons.append(f"buying at the extreme premium of the range ({s1.position:.0%})")
            if not bull and s1.position < 1 - prm["extreme_zone"]:
                reasons.append(f"selling at the extreme discount of the range ({s1.position:.0%})")
        if s4.trend in ("bullish", "bearish") and s4.trend != ("bullish" if bull else "bearish"):
            risks.append(f"4h structure is {s4.trend} (against the trade)")
        aligned = s1.trend == ("bullish" if bull else "bearish")
        conf = 0.55 + (0.15 if aligned else 0) + (0.1 if ob or fv else 0) + (0.1 if s4.trend == s1.trend == ("bullish" if bull else "bearish") else 0)
        ev.append("hypothesis-based analysis; not a guarantee of market behaviour")
        if reasons:
            return reject(reasons, want, min(conf, 0.9), ev, risks, fr)
        return approve(want if aligned else None, min(conf, 0.9), ev, risks, fr)
