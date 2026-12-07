"""Economic event catalogue, surprise analysis and news blackout windows.

``gold_on_positive_surprise``: the *typical* first reaction of gold when the
actual print is ABOVE forecast (e.g. hotter CPI -> higher yields/dollar ->
gold down = -1). It is a prior, not a certainty; the historical news impact
analysis measures how it actually behaved.

Missing previous/forecast/actual values stay ``None`` — never estimated.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.core.timeutils import ensure_utc
from app.core.trading_settings import NewsSettings
from app.news.models import EconomicEvent


@dataclass(frozen=True)
class EventSpec:
    key: str
    label: str
    patterns: tuple[str, ...]
    tier: int  # 1 = top tier (FOMC / NFP / CPI), 2 = high, 3 = medium
    gold_on_positive_surprise: int  # +1 bullish, -1 bearish, 0 ambiguous
    category: str = "us_economy"


CATALOG: list[EventSpec] = [
    EventSpec("fomc_decision", "FOMC rate decision", (r"fomc|fed(eral funds)? (interest )?rate decision|federal funds rate",), 1, -1, "central_bank"),
    EventSpec("fomc_minutes", "FOMC minutes", (r"fomc (meeting )?minutes",), 2, 0, "central_bank"),
    EventSpec("fed_speech", "Fed speech / testimony", (r"powell|fed chair|fed (governor|member)|fomc member|testif",), 2, 0, "central_bank"),
    EventSpec("nfp", "Non-Farm Payrolls", (r"non-?farm (employment|payrolls)|employment situation",), 1, -1),
    EventSpec("unemployment", "Unemployment rate", (r"unemployment rate",), 2, 1),
    EventSpec("cpi_core", "Core CPI", (r"core cpi",), 1, -1),
    EventSpec("cpi", "CPI", (r"\bcpi\b|consumer price index",), 1, -1),
    EventSpec("ppi", "PPI", (r"\bppi\b|producer price",), 2, -1),
    EventSpec("pce_core", "Core PCE", (r"core pce",), 1, -1),
    EventSpec("pce", "PCE", (r"\bpce\b|personal (income|consumption|spending)",), 2, -1),
    EventSpec("jobless_claims", "Initial jobless claims", (r"(initial )?jobless claims|unemployment claims",), 3, 1),
    EventSpec("gdp", "GDP", (r"\bgdp\b|gross domestic product",), 2, -1),
    EventSpec("retail_sales", "Retail sales", (r"retail sales",), 2, -1),
    EventSpec("ism_manufacturing", "ISM Manufacturing PMI", (r"ism manufacturing",), 2, -1),
    EventSpec("ism_services", "ISM Services PMI", (r"ism (services|non-?manufacturing)",), 2, -1),
    EventSpec("consumer_confidence", "Consumer confidence", (r"consumer confidence|consumer sentiment",), 3, -1),
    EventSpec("jolts", "JOLTS job openings", (r"jolts|job openings",), 2, -1),
    EventSpec("treasury_auction", "Treasury auction", (r"(note|bond|bill) auction|treasury auction",), 3, 0),
    EventSpec("ecb_decision", "ECB rate decision", (r"ecb .*rate|main refinancing|ecb press conference",), 2, 1, "central_bank"),
    EventSpec("boe_decision", "BoE rate decision", (r"official bank rate|boe .*rate|bank of england .*rate",), 3, 1, "central_bank"),
    EventSpec("boj_decision", "BoJ rate decision", (r"boj .*rate|bank of japan .*policy",), 3, 1, "central_bank"),
]
_COMPILED = [(spec, [re.compile(p, re.I) for p in spec.patterns]) for spec in CATALOG]
BY_KEY = {s.key: s for s in CATALOG}


def match_event(name: str) -> EventSpec | None:
    for spec, rxs in _COMPILED:
        if any(rx.search(name) for rx in rxs):
            return spec
    return None


_NUM = re.compile(r"^\s*([-+]?\d+(?:[.,]\d+)?)\s*([%KMBTkmbt]?)\s*$")
_MULT = {"": 1, "%": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}


def parse_value(v: str | None) -> float | None:
    if v is None:
        return None
    m = _NUM.match(str(v).replace("<", "").replace(">", ""))
    if not m:
        return None
    return float(m.group(1).replace(",", ".")) * _MULT[m.group(2).upper()]


def enrich_event(ev: EconomicEvent, surprise_std: dict[str, float] | None = None) -> EconomicEvent:
    spec = match_event(ev.name)
    if spec:
        ev.event_key = spec.key
        ev.category = spec.category
        if spec.tier == 1 and ev.impact != "holiday":
            ev.impact = "high"
    a, f = parse_value(ev.actual), parse_value(ev.forecast)
    if a is not None and f is not None:
        ev.surprise = round(a - f, 6)
        std = (surprise_std or {}).get(ev.event_key or "", None)
        if std:
            ev.surprise_z = round(ev.surprise / std, 3)
        if spec and spec.gold_on_positive_surprise != 0 and ev.surprise != 0:
            sgn = np.sign(ev.surprise) * spec.gold_on_positive_surprise
            ev.gold_impact = "bullish" if sgn > 0 else "bearish"
        elif spec:
            ev.gold_impact = "mixed" if ev.surprise != 0 else "neutral"
    elif spec and spec.gold_on_positive_surprise == 0:
        ev.gold_impact = "mixed"
    return ev


def event_tier(ev: EconomicEvent) -> int:
    spec = BY_KEY.get(ev.event_key or "")
    if spec:
        return spec.tier
    return 2 if ev.impact == "high" else 3


def blackout_status(events: list[EconomicEvent], now: datetime, ns: NewsSettings,
                    m1_atr: pd.Series | None = None) -> tuple[bool, str, EconomicEvent | None]:
    """Is ``now`` inside a news blackout window?

    Windows depend on event severity; after a release the blackout is extended
    while ATR(M1) remains above ``volatility_extension_atr_mult`` x its median
    of the previous 60 bars (bounded by ``max_volatility_extension_minutes``)."""
    now = ensure_utc(now)
    for ev in events:
        if ev.scheduled_at is None or ev.country not in ("US", "USD", "EU", "EUR", "GB", "UK", "GBP", "JP", "JPY", "CN", "CNY", "ALL"):
            continue
        if ev.impact not in ("high", "medium"):
            continue
        tier = event_tier(ev)
        if tier == 1:
            before, after = ns.blackout_tier1_before, ns.blackout_tier1_after
        elif ev.impact == "high":
            before, after = ns.blackout_high_before, ns.blackout_high_after
        else:
            if ev.country not in ("US", "USD"):
                continue  # medium non-US events don't blackout gold
            before, after = ns.blackout_medium_before, ns.blackout_medium_after
        t = ensure_utc(ev.scheduled_at)
        start, end = t - timedelta(minutes=before), t + timedelta(minutes=after)
        if start <= now < end:
            return True, f"{ev.name} ({ev.country}) at {t.strftime('%H:%M')} UTC", ev
        if end <= now < end + timedelta(minutes=ns.max_volatility_extension_minutes) and m1_atr is not None and len(m1_atr) > 70:
            cur = float(m1_atr.iloc[-1])
            base = float(m1_atr.iloc[-70:-10].median())
            if base > 0 and cur > ns.volatility_extension_atr_mult * base:
                return True, f"post-{ev.name} volatility still elevated (ATR x{cur / base:.1f})", ev
    return False, "", None


def upcoming(events: list[EconomicEvent], now: datetime, hours: float = 24, min_impact: str = "medium") -> list[EconomicEvent]:
    order = {"low": 0, "medium": 1, "high": 2}
    now = ensure_utc(now)
    out = [e for e in events if e.scheduled_at and now <= ensure_utc(e.scheduled_at) <= now + timedelta(hours=hours)
           and order.get(e.impact, 0) >= order[min_impact]]
    return sorted(out, key=lambda e: e.scheduled_at)
