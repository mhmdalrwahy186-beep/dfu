"""OANDA v20 REST provider (practice or live account, read-only endpoints).

Endpoints used (docs: developer.oanda.com/rest-live-v20):
  GET /v3/accounts/{id}/pricing?instruments=XAU_USD     (bid/ask)
  GET /v3/instruments/XAU_USD/candles?price=BA&granularity=M1

Notes:
* Practice host: https://api-fxpractice.oanda.com ; live: https://api-fxtrade.oanda.com
* XAU_USD availability depends on the account's legal entity/region — verify
  via the pricing endpoint with your token; a 400/403 marks the provider as
  plan-restricted.
* OANDA quotes are OANDA's own prices; they differ from your MT5 broker's.
  The data manager never mixes the two series.
"""
from __future__ import annotations

from datetime import datetime

import httpx
import pandas as pd

from app.core.timeutils import ensure_utc, parse_iso, utcnow
from app.data.providers.base import Capabilities, MarketDataProvider, PlanRestricted, ProviderError
from app.data.storage import COLUMNS, empty_frame
from app.domain import DataClass, Tick

HOSTS = {"practice": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}
GRAN = {"M1": "M1", "M5": "M5", "M15": "M15", "M30": "M30", "H1": "H1", "H4": "H4", "D1": "D"}


class OandaProvider(MarketDataProvider):
    name = "oanda"
    capabilities = Capabilities(bid_ask=True, candles=True, ticks=False, live_capable=True,
                                requests_per_minute=120, notes="OANDA v20 REST. Free practice account; XAU_USD regional availability varies.")
    data_class = DataClass.LIVE

    def __init__(self, token: str | None, account_id: str, environment: str = "practice",
                 client: httpx.AsyncClient | None = None):
        super().__init__()
        self.token = token or ""
        self.account_id = account_id
        self.base = HOSTS.get(environment, HOSTS["practice"])
        self._client = client or httpx.AsyncClient(timeout=10)

    @property
    def configured(self) -> bool:
        return bool(self.token and self.account_id)

    async def _get(self, path: str, params: dict) -> dict:
        await self.limiter.acquire()
        try:
            r = await self._client.get(self.base + path, params=params,
                                       headers={"Authorization": f"Bearer {self.token}",
                                                "Accept-Datetime-Format": "RFC3339"})
        except httpx.HTTPError as e:
            raise ProviderError(f"OANDA unreachable: {e.__class__.__name__}") from e
        if r.status_code in (400, 403, 404):
            raise PlanRestricted(f"OANDA {r.status_code}: {r.text[:200]}")
        if r.status_code == 429:
            raise ProviderError("OANDA rate limited")
        if r.status_code >= 400:
            raise ProviderError(f"OANDA error {r.status_code}")
        return r.json()

    async def connect(self) -> bool:
        try:
            await self.get_tick()
            self.health.connected = True
            self.health.symbol = "XAU_USD"
            return True
        except ProviderError as e:
            self.health.connected = False
            self.mark_error(e)
            return False

    async def get_tick(self) -> Tick | None:
        d = await self._get(f"/v3/accounts/{self.account_id}/pricing", {"instruments": "XAU_USD"})
        prices = d.get("prices") or []
        if not prices:
            raise ProviderError("OANDA returned no price for XAU_USD")
        p = prices[0]
        if not p.get("tradeable", True):
            raise ProviderError("OANDA reports XAU_USD not tradeable (market closed?)")
        t = parse_iso(p.get("time"))
        bid = float(p["bids"][0]["price"])
        ask = float(p["asks"][0]["price"])
        tick = Tick("XAUUSD", t or utcnow(), bid, ask, self.name, DataClass.LIVE, received_at=utcnow())
        self.health.last_tick_at = tick.time
        return tick

    async def get_candles(self, timeframe: str, count: int = 500, start: datetime | None = None,
                          end: datetime | None = None) -> pd.DataFrame:
        if timeframe not in GRAN:
            return empty_frame()
        params = {"price": "BA", "granularity": GRAN[timeframe]}
        if start:
            params["from"] = ensure_utc(start).isoformat()
            params["to"] = ensure_utc(end or utcnow()).isoformat()
        else:
            params["count"] = min(int(count), 5000)
        d = await self._get("/v3/instruments/XAU_USD/candles", params)
        rows = []
        for c in d.get("candles", []):
            if not c.get("complete", False) and start is None:
                pass  # keep; closed_bars() removes the forming bar
            b, a = c.get("bid"), c.get("ask")
            if not b or not a:
                continue
            mid = {k: (float(b[k]) + float(a[k])) / 2 for k in ("o", "h", "l", "c")}
            rows.append({"time": c["time"], "open": mid["o"], "high": mid["h"], "low": mid["l"], "close": mid["c"],
                         "tick_volume": float(c.get("volume", 0)), "real_volume": 0.0,
                         "spread": float(a["c"]) - float(b["c"])})
        if not rows:
            return empty_frame()
        df = pd.DataFrame(rows)
        df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("time"), utc=True), name="time")
        return df[COLUMNS]
