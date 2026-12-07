"""Reference-quality REST providers: Twelve Data, Alpha Vantage, Finnhub.

None of these can drive live scalping signals on their free tiers:
* Twelve Data Basic (free): 8 credits/min, 800/day; commodities such as gold
  are listed under paid plans and the free plan is non-commercial. The price
  endpoint has no bid/ask.
* Alpha Vantage free: 25 requests/day. CURRENCY_EXCHANGE_RATE returns a single
  quote (bid/ask fields when available) — reference only.
* Finnhub free: ~60 calls/min; forex candles may require a paid plan (a 403
  marks the provider plan-restricted).

They are classified DELAYED and are used for: dashboard reference price when
no live feed exists (clearly labelled), cross-checking the primary feed, and
historical candles for research. Verify your key's actual entitlements on the
Data Providers page — the app records every plan restriction it encounters.
"""
from __future__ import annotations

from datetime import datetime

import httpx
import pandas as pd

from app.core.timeutils import UTC, ensure_utc, utcnow
from app.data.providers.base import Capabilities, MarketDataProvider, PlanRestricted, ProviderError
from app.data.storage import COLUMNS, empty_frame
from app.domain import DataClass, Tick


class _HttpProvider(MarketDataProvider):
    def __init__(self, api_key: str | None, client: httpx.AsyncClient | None = None):
        super().__init__()
        self.api_key = api_key or ""
        self._client = client or httpx.AsyncClient(timeout=10)

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def _get_json(self, url: str, params: dict) -> dict | list:
        await self.limiter.acquire()
        try:
            r = await self._client.get(url, params=params)
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name} unreachable: {e.__class__.__name__}") from e
        if r.status_code in (401, 403):
            raise PlanRestricted(f"{self.name}: access denied for this key/plan ({r.status_code})")
        if r.status_code == 429:
            raise ProviderError(f"{self.name}: rate limited")
        if r.status_code >= 400:
            raise ProviderError(f"{self.name}: HTTP {r.status_code}")
        return r.json()

    async def connect(self) -> bool:
        if not self.configured:
            self.mark_error("API key not configured")
            return False
        try:
            await self.get_tick()
            self.health.connected = True
            return True
        except ProviderError as e:
            self.health.connected = False
            self.mark_error(e)
            return False


class TwelveDataProvider(_HttpProvider):
    name = "twelvedata"
    capabilities = Capabilities(bid_ask=False, candles=True, ticks=False, live_capable=False,
                                requests_per_minute=8, requests_per_day=800,
                                notes="Free Basic plan: 8/min, 800/day, non-commercial; gold may require a paid plan.")
    data_class = DataClass.DELAYED
    BASE = "https://api.twelvedata.com"
    INTERVALS = {"M1": "1min", "M5": "5min", "M15": "15min", "M30": "30min", "H1": "1h", "H4": "4h", "D1": "1day"}

    async def get_tick(self) -> Tick | None:
        d = await self._get_json(f"{self.BASE}/price", {"symbol": "XAU/USD", "apikey": self.api_key})
        if isinstance(d, dict) and d.get("status") == "error":
            code = d.get("code")
            if code in (401, 403, 404):
                raise PlanRestricted(f"twelvedata: {d.get('message', '')[:200]}")
            raise ProviderError(f"twelvedata: {d.get('message', '')[:200]}")
        price = float(d["price"])  # type: ignore[index]
        # No bid/ask and no exchange timestamp on /price: receive time is used and
        # the tick is labelled DELAYED; it can never pass the live-signal gate.
        now = utcnow()
        tick = Tick("XAUUSD", now, price, price, self.name, DataClass.DELAYED, received_at=now)
        self.health.last_tick_at = now
        return tick

    async def get_candles(self, timeframe: str, count: int = 500, start: datetime | None = None,
                          end: datetime | None = None) -> pd.DataFrame:
        if timeframe not in self.INTERVALS:
            return empty_frame()
        params = {"symbol": "XAU/USD", "interval": self.INTERVALS[timeframe], "outputsize": min(count, 5000),
                  "timezone": "UTC", "apikey": self.api_key, "order": "ASC"}
        if start:
            params["start_date"] = ensure_utc(start).strftime("%Y-%m-%d %H:%M:%S")
            params["end_date"] = ensure_utc(end or utcnow()).strftime("%Y-%m-%d %H:%M:%S")
        d = await self._get_json(f"{self.BASE}/time_series", params)
        if not isinstance(d, dict) or d.get("status") == "error":
            raise PlanRestricted(f"twelvedata time_series: {str(d)[:200]}")
        rows = d.get("values", [])
        if not rows:
            return empty_frame()
        df = pd.DataFrame(rows)
        df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("datetime"), utc=True), name="time")
        out = pd.DataFrame(index=df.index)
        for k in ("open", "high", "low", "close"):
            out[k] = df[k].astype(float)
        out["tick_volume"] = 0.0
        out["real_volume"] = 0.0
        out["spread"] = float("nan")
        return out[COLUMNS].sort_index()


class AlphaVantageProvider(_HttpProvider):
    name = "alphavantage"
    capabilities = Capabilities(bid_ask=True, candles=False, ticks=False, live_capable=False,
                                requests_per_minute=5, requests_per_day=25,
                                notes="Free key: 25 requests/day. Single reference quote only.")
    data_class = DataClass.DELAYED
    BASE = "https://www.alphavantage.co/query"

    async def get_tick(self) -> Tick | None:
        d = await self._get_json(self.BASE, {"function": "CURRENCY_EXCHANGE_RATE", "from_currency": "XAU",
                                             "to_currency": "USD", "apikey": self.api_key})
        if not isinstance(d, dict):
            raise ProviderError("alphavantage: unexpected payload")
        if "Note" in d or "Information" in d:
            raise PlanRestricted(f"alphavantage: {(d.get('Note') or d.get('Information'))[:200]}")
        q = d.get("Realtime Currency Exchange Rate")
        if not q:
            raise ProviderError("alphavantage: no quote")
        rate = float(q["5. Exchange Rate"])
        bid = float(q.get("8. Bid Price") or rate)
        ask = float(q.get("9. Ask Price") or rate)
        ts = q.get("6. Last Refreshed")
        t = pd.Timestamp(ts, tz=q.get("7. Time Zone", "UTC")).tz_convert(UTC).to_pydatetime() if ts else utcnow()
        tick = Tick("XAUUSD", t, bid, ask, self.name, DataClass.DELAYED, received_at=utcnow())
        self.health.last_tick_at = t
        return tick

    async def get_candles(self, timeframe: str, count: int = 500, start: datetime | None = None,
                          end: datetime | None = None) -> pd.DataFrame:
        return empty_frame()  # FX intraday series are not assumed to be on the free tier


class FinnhubProvider(_HttpProvider):
    name = "finnhub"
    capabilities = Capabilities(bid_ask=False, candles=True, ticks=False, live_capable=False,
                                requests_per_minute=50,
                                notes="Free tier ~60 calls/min; forex candles may be premium (403 => restricted).")
    data_class = DataClass.DELAYED
    BASE = "https://finnhub.io/api/v1"
    RES = {"M1": "1", "M5": "5", "M15": "15", "M30": "30", "H1": "60", "D1": "D"}

    async def get_tick(self) -> Tick | None:
        df = await self.get_candles("M1", count=5)
        if df.empty:
            raise ProviderError("finnhub: no recent candle")
        last_t = df.index[-1].to_pydatetime()
        px = float(df["close"].iloc[-1])
        tick = Tick("XAUUSD", last_t, px, px, self.name, DataClass.DELAYED, received_at=utcnow())
        self.health.last_tick_at = last_t
        return tick

    async def get_candles(self, timeframe: str, count: int = 500, start: datetime | None = None,
                          end: datetime | None = None) -> pd.DataFrame:
        if timeframe not in self.RES:
            return empty_frame()
        end_dt = ensure_utc(end or utcnow())
        minutes = {"1": 1, "5": 5, "15": 15, "30": 30, "60": 60, "D": 1440}[self.RES[timeframe]]
        start_dt = ensure_utc(start) if start else end_dt - pd.Timedelta(minutes=minutes * count * 2)
        d = await self._get_json(f"{self.BASE}/forex/candle", {
            "symbol": "OANDA:XAU_USD", "resolution": self.RES[timeframe], "from": int(start_dt.timestamp()),
            "to": int(end_dt.timestamp()), "token": self.api_key})
        if not isinstance(d, dict) or d.get("s") != "ok":
            if isinstance(d, dict) and d.get("error"):
                raise PlanRestricted(f"finnhub: {d['error'][:200]}")
            return empty_frame()
        df = pd.DataFrame({"open": d["o"], "high": d["h"], "low": d["l"], "close": d["c"],
                           "tick_volume": d.get("v", [0] * len(d["c"]))},
                          index=pd.DatetimeIndex(pd.to_datetime(d["t"], unit="s", utc=True), name="time"))
        df["real_volume"] = 0.0
        df["spread"] = float("nan")
        return df[COLUMNS].astype(float).tail(count)
