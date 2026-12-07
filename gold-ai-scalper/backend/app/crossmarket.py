"""Cross-market intelligence (used only to improve gold analysis — no signals
are ever generated for these instruments).

Sources:
* FRED daily series (free key): broad dollar index (DTWEXBGS, a DXY proxy),
  10y / 2y Treasury yields (DGS10, DGS2), 10y real yield (DFII10), VIX
  (VIXCLS), S&P 500 (SP500), WTI crude (DCOILWTICO).
* Intraday, when the MT5 broker offers them: DXY/USDX, XAGUSD, EURUSD, USDJPY,
  US500, USOIL (symbol names vary by broker; configurable).
* Weekly CFTC COT gold positioning and gold ETF flows are shown as reference
  context when supplied (no free licensed intraday source).

Correlations are *measured*, never assumed: rolling correlation of returns
between gold and each asset over a short and a long window. A relationship
only contributes to the score when it is currently significant and stable
(same sign in both windows, |rho_short| >= ``min_corr``). Regime labels:
``stable``, ``weakening``, ``flipped``, ``none``.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
import numpy as np
import pandas as pd

from app.core.timeutils import UTC, utcnow
from app.domain import Direction
from app.signals.scoring import CrossView

log = logging.getLogger("gold.cross")

FRED_ASSETS = {
    "DXY_BROAD": ("DTWEXBGS", "Broad US dollar index (FRED, DXY proxy)"),
    "UST10Y": ("DGS10", "US 10-year Treasury yield"),
    "UST2Y": ("DGS2", "US 2-year Treasury yield"),
    "REAL10Y": ("DFII10", "US 10-year real yield (TIPS)"),
    "VIX": ("VIXCLS", "CBOE VIX"),
    "SPX": ("SP500", "S&P 500"),
    "WTI": ("DCOILWTICO", "WTI crude oil"),
}
YIELD_LIKE = {"UST10Y", "UST2Y", "REAL10Y", "VIX"}  # use differences, not % returns
MT5_DEFAULT_SYMBOLS = {"DXY": ["DXY", "USDX", "DX"], "XAGUSD": ["XAGUSD"], "EURUSD": ["EURUSD"],
                       "USDJPY": ["USDJPY"], "US500": ["US500", "SPX500", "US500Cash"], "USOIL": ["USOIL", "WTI", "XTIUSD"]}


@dataclass
class Relationship:
    asset: str
    corr_short: float | None
    corr_long: float | None
    regime: str
    recent_change: float | None  # asset return/diff over the recent window
    implied_gold: int  # +1 supports gold up, -1 down, 0 none
    timeframe: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def returns(s: pd.Series, asset: str) -> pd.Series:
    s = s.astype(float).dropna()
    return s.diff() if asset in YIELD_LIKE else np.log(s).diff()


def relationship(gold: pd.Series, other: pd.Series, asset: str, short: int, long: int, recent: int, tf: str,
                 min_corr: float = 0.3) -> Relationship:
    df = pd.concat([returns(gold, "GOLD"), returns(other, asset)], axis=1, join="inner").dropna()
    df.columns = ["g", "o"]
    if len(df) < max(short, 10):
        return Relationship(asset, None, None, "none", None, 0, tf)
    cs = float(df["g"].iloc[-short:].corr(df["o"].iloc[-short:]))
    cl = float(df["g"].iloc[-long:].corr(df["o"].iloc[-long:])) if len(df) >= long else None
    if np.isnan(cs):
        return Relationship(asset, None, cl, "none", None, 0, tf)
    if cl is None or np.isnan(cl) or abs(cl) < min_corr / 2:
        regime = "stable" if abs(cs) >= min_corr else "none"
    elif np.sign(cs) != np.sign(cl) and abs(cs) >= min_corr:
        regime = "flipped"
    elif abs(cs) < min_corr <= abs(cl):
        regime = "weakening"
    else:
        regime = "stable" if abs(cs) >= min_corr else "none"
    chg = float(df["o"].iloc[-recent:].sum())
    implied = 0
    if regime == "stable" and abs(chg) > 0:
        implied = int(np.sign(cs) * np.sign(chg))
    return Relationship(asset, round(cs, 3), None if cl is None else round(cl, 3), regime, round(chg, 6), implied, tf)


class CrossMarketEngine:
    def __init__(self, fred_key: str | None = None, client: httpx.AsyncClient | None = None,
                 mt5_fetch=None, mt5_symbols: dict | None = None):
        self.fred_key = fred_key or ""
        self.client = client or httpx.AsyncClient(timeout=15)
        self.mt5_fetch = mt5_fetch  # async (symbol, timeframe, count) -> DataFrame | None
        self.mt5_symbols = mt5_symbols or MT5_DEFAULT_SYMBOLS
        self.daily: dict[str, pd.Series] = {}
        self.intraday: dict[str, pd.Series] = {}
        self.relationships: list[Relationship] = []
        self.updated_at: datetime | None = None
        self.errors: dict[str, str] = {}

    async def refresh_fred(self) -> None:
        if not self.fred_key:
            self.errors["fred"] = "FRED_API_KEY not configured"
            return
        start = (utcnow() - timedelta(days=400)).date().isoformat()
        for name, (sid, _) in FRED_ASSETS.items():
            try:
                r = await self.client.get("https://api.stlouisfed.org/fred/series/observations",
                                          params={"series_id": sid, "api_key": self.fred_key, "file_type": "json",
                                                  "observation_start": start})
                r.raise_for_status()
                obs = [(o["date"], float(o["value"])) for o in r.json().get("observations", []) if o["value"] != "."]
                if obs:
                    s = pd.Series([v for _, v in obs], index=pd.DatetimeIndex([d for d, _ in obs]).tz_localize(UTC))
                    self.daily[name] = s
                self.errors.pop(f"fred:{name}", None)
            except Exception as e:
                self.errors[f"fred:{name}"] = f"{e.__class__.__name__}"
            await asyncio.sleep(0.6)

    async def refresh_mt5(self) -> None:
        if self.mt5_fetch is None:
            return
        for name, candidates in self.mt5_symbols.items():
            for sym in candidates:
                try:
                    df = await self.mt5_fetch(sym, "H1", 400)
                except Exception:
                    df = None
                if df is not None and not df.empty:
                    self.intraday[name] = df["close"]
                    break

    def compute(self, gold_h1: pd.DataFrame | None, gold_daily: pd.Series | None) -> list[Relationship]:
        rels: list[Relationship] = []
        if gold_h1 is not None and not gold_h1.empty:
            for name, s in self.intraday.items():
                rels.append(relationship(gold_h1["close"], s, name, short=48, long=240, recent=4, tf="H1"))
        if gold_daily is not None and not gold_daily.empty:
            g = gold_daily.copy()
            g.index = g.index.normalize()
            for name, s in self.daily.items():
                rels.append(relationship(g, s, name, short=20, long=120, recent=2, tf="D1"))
        self.relationships = rels
        self.updated_at = utcnow()
        return rels

    def view(self, direction: Direction) -> CrossView:
        usable = [r for r in self.relationships if r.regime == "stable" and r.implied_gold != 0]
        if not usable:
            return CrossView(0.5, "no stable cross-market relationships", available=bool(self.relationships))
        weights = {"H1": 1.0, "D1": 0.5}
        sgn = 1 if direction is Direction.BUY else -1
        num = sum(weights[r.timeframe] * abs(r.corr_short or 0) * (1 if r.implied_gold == sgn else -1) for r in usable)
        den = sum(weights[r.timeframe] * abs(r.corr_short or 0) for r in usable)
        agree = num / den if den else 0.0  # -1..1
        frac = 0.5 + 0.5 * agree
        summary = ", ".join(f"{r.asset}({r.timeframe}) rho {r.corr_short:+.2f} -> gold {'up' if r.implied_gold > 0 else 'down'}"
                            for r in usable[:5])
        return CrossView(round(frac, 3), summary, True)

    def status(self) -> dict:
        return {"updated_at": self.updated_at.isoformat() if self.updated_at else None,
                "relationships": [r.to_dict() for r in self.relationships], "errors": self.errors,
                "assets_daily": {k: {"last": float(v.iloc[-1]), "date": v.index[-1].date().isoformat()}
                                 for k, v in self.daily.items() if len(v)},
                "assets_intraday": sorted(self.intraday)}
