"""Forex & gold market data from REST data APIs, for running without MetaTrader 5 / Windows.

* TwelveDataProvider - https://twelvedata.com (free key by e-mail; 8 credits/min, 800/day on the free plan).
  It returns prices without bid/ask, so the spread is a declared assumption (``ASSUMED_SPREAD_PCT``)
  and the order book is flagged ``depth_available=False``.
* OandaProvider     - OANDA v20 REST API (practice or live account token). Real bid/ask quotes.

Both are DATA ONLY: this platform never sends orders to these services. If a request fails, a
``MarketDataUnavailable`` error is raised; nothing is ever substituted or invented.
Prices from a data API can differ slightly from your own broker's quotes.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import UTC, datetime, timedelta

import httpx

from app.market.base import MarketDataProvider
from app.market.types import TF_SECONDS, Candle, DataMode, MarketDataUnavailable, OrderBook, SymbolRules, Ticker

log = logging.getLogger(__name__)

FX = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK", "SGD", "HKD", "ZAR", "MXN", "TRY"}
METALS = {"XAU", "XAG", "XPT", "XPD"}


def base_pair(symbol: str) -> str:
    """Strip broker suffixes: XAUUSDm / XAUUSD.pro / XAUUSDc -> XAUUSD (data APIs use the plain pair)."""
    s = "".join(ch for ch in symbol.upper() if ch.isalpha())
    if len(s) > 6 and (s[:3] in METALS or s[:3] in FX) and s[3:6] in FX:
        return s[:6]
    return s


def asset_class_for(symbol: str) -> str:
    s = symbol.upper()
    if s[:3] in METALS:
        return "metals"
    if len(s) == 6 and s[:3] in FX and s[3:] in FX:
        return "forex"
    return "indices"


def _bar_ttl(timeframe: str, now: float | None = None) -> float:
    """Seconds until the next bar of this timeframe opens (+15 s for the provider to publish it)."""
    step = TF_SECONDS[timeframe]
    now = now if now is not None else time.time()
    return max(30.0, step - (now % step) + 15)


class _FxBase(MarketDataProvider):
    asset_class = "metals"
    data_mode = DataMode.LIVE
    label = "data API"

    def __init__(self, settings, client: httpx.AsyncClient | None = None):
        self.s = settings
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(15.0), headers={"User-Agent": "vx-trading/1.0"})
        self._cache: dict[tuple, tuple[float, float, object]] = {}  # key -> (stored_at, ttl, value)
        self._locks: dict[tuple, asyncio.Lock] = {}
        self.last_error: str | None = None

    asset_class_for = staticmethod(asset_class_for)

    async def _cached(self, key: tuple, ttl: float, fn):
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:  # concurrent callers share one request (saves API credits)
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < hit[1]:
                return hit[2]
            value = await fn()
            self._cache[key] = (time.monotonic(), ttl, value)
            return value

    def lot_info(self, symbol: str) -> dict:
        cls = asset_class_for(symbol)
        cs = self.s.signal_contract_size_metals if cls == "metals" else self.s.signal_contract_size_forex
        return {"trade_contract_size": cs, "volume_step": self.s.signal_lot_step, "volume_min": self.s.signal_lot_step}

    async def get_symbol_rules(self, symbol: str) -> SymbolRules:
        info = self.lot_info(symbol)
        cs, step = info["trade_contract_size"], info["volume_step"]
        s = symbol.upper()
        tick = 0.01 if s[:3] in METALS else (0.001 if s.endswith("JPY") else 0.00001)
        return SymbolRules(symbol=s, base_asset=s[:3], quote_asset=s[3:6] or "USD", min_qty=step * cs, step_size=step * cs,
                           min_notional=0.0, tick_size=tick, contract_size=cs)

    def is_market_open(self) -> bool:
        """Data-driven: open when the latest cached quote is recent. Unknown -> True so a scan can report problems."""
        q = self._cache.get(("quote_time",))
        if not q or time.monotonic() - q[0] > 600:
            return True  # unknown or stale: let the next scan refresh the quote
        ts = q[2]
        return (datetime.now(UTC) - ts).total_seconds() < 30 * 60

    def _mark_quote_time(self, ts: datetime) -> None:
        self._cache[("quote_time",)] = (time.monotonic(), 1e9, ts)

    async def close(self) -> None:
        await self._client.aclose()


# ============================================================================== Twelve Data
TD_INTERVAL = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "4h": "4h", "1d": "1day", "1w": "1week"}


class CreditLimiter:
    """Keeps Twelve Data usage inside the plan (per-minute and per-day credits). Never exceeds: raises instead."""

    def __init__(self, per_minute: int, per_day: int):
        self.per_minute, self.per_day = per_minute, per_day
        self.minute: deque[float] = deque()
        self.day_key = datetime.now(UTC).date()
        self.day_used = 0
        self._lock = asyncio.Lock()

    async def acquire(self, wait_max: float = 65.0) -> None:
        async with self._lock:
            today = datetime.now(UTC).date()
            if today != self.day_key:
                self.day_key, self.day_used = today, 0
            if self.day_used >= self.per_day:
                raise MarketDataUnavailable(f"Twelve Data daily credit limit reached ({self.per_day}); resumes at 00:00 UTC")
            waited = 0.0
            while True:
                now = time.monotonic()
                while self.minute and now - self.minute[0] >= 60:
                    self.minute.popleft()
                if len(self.minute) < self.per_minute:
                    break
                pause = 60 - (now - self.minute[0]) + 0.2
                if waited + pause > wait_max:
                    raise MarketDataUnavailable("Twelve Data per-minute credit limit reached; try again shortly")
                await asyncio.sleep(pause)
                waited += pause
            self.minute.append(time.monotonic())
            self.day_used += 1

    def usage(self) -> dict:
        return {"day_used": self.day_used, "day_limit": self.per_day, "minute_used": len(self.minute), "minute_limit": self.per_minute}


class TwelveDataProvider(_FxBase):
    name = "twelvedata"
    label = "Twelve Data"
    base_url = "https://api.twelvedata.com"

    def __init__(self, settings, client: httpx.AsyncClient | None = None):
        super().__init__(settings, client)
        if not settings.twelvedata_api_key:
            log.error("TWELVEDATA_API_KEY is not set - market data will be UNAVAILABLE")
        self.credits = CreditLimiter(settings.twelvedata_minute_credits, settings.twelvedata_daily_credits)

    @staticmethod
    def td_symbol(symbol: str) -> str:
        s = base_pair(symbol)
        return f"{s[:3]}/{s[3:]}" if len(s) == 6 else s

    async def _get(self, path: str, params: dict) -> dict:
        if not self.s.twelvedata_api_key:
            raise MarketDataUnavailable("TWELVEDATA_API_KEY is not set")
        await self.credits.acquire()
        try:
            r = await self._client.get(f"{self.base_url}{path}", params={**params, "apikey": self.s.twelvedata_api_key})
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            raise MarketDataUnavailable(f"Twelve Data request failed: {self.last_error}") from exc
        if r.status_code >= 400 or (isinstance(data, dict) and data.get("status") == "error"):
            msg = data.get("message") if isinstance(data, dict) else r.text[:200]
            self.last_error = f"HTTP {data.get('code', r.status_code) if isinstance(data, dict) else r.status_code}: {msg}"
            raise MarketDataUnavailable(f"Twelve Data error: {self.last_error}")
        self.last_error = None
        return data

    @staticmethod
    def _parse_dt(v: str) -> datetime:
        fmt = "%Y-%m-%d %H:%M:%S" if " " in v else "%Y-%m-%d"
        return datetime.strptime(v, fmt).replace(tzinfo=UTC)

    def _parse(self, data: dict, timeframe: str) -> list[Candle]:
        now = datetime.now(UTC)
        step = timedelta(seconds=TF_SECONDS[timeframe])
        out: dict[datetime, Candle] = {}
        for v in data.get("values") or []:
            ot = self._parse_dt(v["datetime"])
            o, h, lo, c = float(v["open"]), float(v["high"]), float(v["low"]), float(v["close"])
            if min(o, h, lo, c) <= 0 or h < max(o, c) or lo > min(o, c):
                continue  # malformed bar: dropped (data-quality validation reports gaps)
            out[ot] = Candle(ot, o, h, lo, c, float(v.get("volume") or 0), closed=ot + step <= now)
        return [out[k] for k in sorted(out)]

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 300) -> list[Candle]:
        if timeframe not in TD_INTERVAL:
            raise MarketDataUnavailable(f"timeframe {timeframe} not supported by Twelve Data")
        size = 300 if limit <= 300 else min(5000, limit)  # one cached request serves every caller up to 300 bars

        async def fetch():
            data = await self._get("/time_series", {"symbol": self.td_symbol(symbol), "interval": TD_INTERVAL[timeframe],
                                                    "outputsize": size, "timezone": "UTC", "order": "asc"})
            return self._parse(data, timeframe)

        cs = await self._cached(("candles", symbol, timeframe, size), _bar_ttl(timeframe), fetch)
        if not cs:
            raise MarketDataUnavailable(f"Twelve Data returned no {timeframe} candles for {symbol}")
        return cs[-limit:]

    async def get_historical_candles(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> list[Candle]:
        """Pages through the range 5000 bars at a time (one credit per page; waits for the per-minute limit)."""
        out: dict[datetime, Candle] = {}
        step = timedelta(seconds=TF_SECONDS[timeframe])
        lo, hi = start, end
        for _ in range(60):
            data = await self._get("/time_series", {
                "symbol": self.td_symbol(symbol), "interval": TD_INTERVAL[timeframe], "outputsize": 5000, "timezone": "UTC",
                "order": "asc", "start_date": lo.strftime("%Y-%m-%d %H:%M:%S"), "end_date": hi.strftime("%Y-%m-%d %H:%M:%S")})
            page = self._parse(data, timeframe)
            for c in page:
                out[c.open_time] = c
            if len(page) < 5000:
                break
            if page[0].open_time > lo + step:  # the API returned the newest bars of the window: continue backwards
                hi = page[0].open_time - timedelta(seconds=1)
            else:                              # it returned the oldest bars: continue forwards
                lo = page[-1].open_time + timedelta(seconds=1)
            if lo >= hi:
                break
        if not out:
            raise MarketDataUnavailable(f"Twelve Data has no {timeframe} history for {symbol} in that range")
        return [out[k] for k in sorted(out) if start <= k <= end]

    async def _quote(self, symbol: str) -> dict:
        async def fetch():
            q = await self._get("/quote", {"symbol": self.td_symbol(symbol), "timezone": "UTC"})
            if not q.get("close"):
                raise MarketDataUnavailable(f"Twelve Data returned no quote for {symbol}")
            if q.get("last_quote_at"):
                self._mark_quote_time(datetime.fromtimestamp(int(q["last_quote_at"]), UTC))
            # time we received the quote (Twelve Data's quote has no tick timestamp; staleness of the market
            # itself is detected through is_market_open and the candle freshness checks)
            return {**q, "_ts": datetime.now(UTC)}

        return await self._cached(("quote", symbol), 55, fetch)

    async def get_ticker(self, symbol: str) -> Ticker:
        q = await self._quote(symbol)
        last = float(q["close"])
        half = last * self.s.assumed_spread_pct / 100 / 2
        return Ticker(symbol.upper(), last, last - half, last + half, float(q.get("volume") or 0), None,
                      float(q.get("percent_change") or 0), q["_ts"])

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        q = await self._quote(symbol)
        last = float(q["close"])
        half = last * self.s.assumed_spread_pct / 100 / 2  # declared assumption, not a market quote
        big = 1e12  # no depth information: size is not a constraint
        return OrderBook(bids=[(last - half, big)], asks=[(last + half, big)], timestamp=q["_ts"], depth_available=False)

    def is_market_open(self) -> bool:
        for (kind, *_), (stored, _, q) in list(self._cache.items()):
            if kind == "quote" and isinstance(q, dict) and "is_market_open" in q:
                if time.monotonic() - stored > 600:
                    return True  # stale answer: let the next scan refresh the quote (never stay 'closed' forever)
                return bool(q["is_market_open"])
        return super().is_market_open()

    async def ping(self) -> bool:
        sym = (self.s.watchlist or ["XAUUSD"])[0]
        try:
            await self._quote(sym)
            return True
        except MarketDataUnavailable:
            return False

    def usage(self) -> dict:
        return self.credits.usage()


# ============================================================================== OANDA
OANDA_GRAN = {"1m": "M1", "5m": "M5", "15m": "M15", "30m": "M30", "1h": "H1", "4h": "H4", "1d": "D", "1w": "W"}


class OandaProvider(_FxBase):
    name = "oanda"
    label = "OANDA"

    def __init__(self, settings, client: httpx.AsyncClient | None = None):
        super().__init__(settings, client)
        self.base_url = ("https://api-fxtrade.oanda.com" if settings.oanda_environment == "live"
                         else "https://api-fxpractice.oanda.com")
        if not settings.oanda_api_token:
            log.error("OANDA_API_TOKEN is not set - market data will be UNAVAILABLE")

    @staticmethod
    def instrument(symbol: str) -> str:
        s = base_pair(symbol)
        return f"{s[:3]}_{s[3:]}" if len(s) == 6 else s

    async def _get(self, path: str, params: dict) -> dict:
        if not self.s.oanda_api_token:
            raise MarketDataUnavailable("OANDA_API_TOKEN is not set")
        try:
            r = await self._client.get(f"{self.base_url}{path}", params=params,
                                       headers={"Authorization": f"Bearer {self.s.oanda_api_token}",
                                                "Accept-Datetime-Format": "UNIX"})
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            raise MarketDataUnavailable(f"OANDA request failed: {self.last_error}") from exc
        if r.status_code >= 400:
            self.last_error = f"HTTP {r.status_code}: {data.get('errorMessage', '') if isinstance(data, dict) else ''}"
            raise MarketDataUnavailable(f"OANDA error: {self.last_error}")
        self.last_error = None
        return data

    @staticmethod
    def _parse(data: dict, price: str = "mid") -> list[Candle]:
        out = {}
        for c in data.get("candles") or []:
            p = c.get(price)
            if not p:
                continue
            ot = datetime.fromtimestamp(float(c["time"]), UTC)
            out[ot] = Candle(ot, float(p["o"]), float(p["h"]), float(p["l"]), float(p["c"]), float(c.get("volume", 0)),
                             closed=bool(c.get("complete")))
        return [out[k] for k in sorted(out)]

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 300) -> list[Candle]:
        if timeframe not in OANDA_GRAN:
            raise MarketDataUnavailable(f"timeframe {timeframe} not supported by OANDA")
        size = 300 if limit <= 300 else min(5000, limit)

        async def fetch():
            data = await self._get(f"/v3/instruments/{self.instrument(symbol)}/candles",
                                   {"granularity": OANDA_GRAN[timeframe], "count": size, "price": "M"})
            return self._parse(data)

        cs = await self._cached(("candles", symbol, timeframe, size), min(_bar_ttl(timeframe), 60), fetch)
        if not cs:
            raise MarketDataUnavailable(f"OANDA returned no {timeframe} candles for {symbol}")
        return cs[-limit:]

    async def get_historical_candles(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> list[Candle]:
        out: dict[datetime, Candle] = {}
        cursor = start
        for _ in range(200):
            data = await self._get(f"/v3/instruments/{self.instrument(symbol)}/candles",
                                   {"granularity": OANDA_GRAN[timeframe], "from": f"{cursor.timestamp():.0f}",
                                    "count": 5000, "price": "M"})
            page = [c for c in self._parse(data) if c.closed]
            for c in page:
                out[c.open_time] = c
            if len(page) < 4999 or page[-1].open_time >= end:
                break
            cursor = page[-1].open_time + timedelta(seconds=1)
        if not out:
            raise MarketDataUnavailable(f"OANDA has no {timeframe} history for {symbol} in that range")
        return [out[k] for k in sorted(out) if start <= k <= end]

    async def _quote(self, symbol: str) -> dict:
        async def fetch():
            data = await self._get(f"/v3/instruments/{self.instrument(symbol)}/candles",
                                   {"granularity": "S5", "count": 1, "price": "BA"})
            cs = data.get("candles") or []
            if not cs or "bid" not in cs[-1] or "ask" not in cs[-1]:
                raise MarketDataUnavailable(f"OANDA returned no quote for {symbol}")
            c = cs[-1]
            ts = datetime.fromtimestamp(float(c["time"]), UTC) + timedelta(seconds=5)
            self._mark_quote_time(ts)
            return {"bid": float(c["bid"]["c"]), "ask": float(c["ask"]["c"]), "ts": ts}

        return await self._cached(("quote", symbol), 5, fetch)

    async def get_ticker(self, symbol: str) -> Ticker:
        q = await self._quote(symbol)
        mid = (q["bid"] + q["ask"]) / 2
        change = 0.0
        try:
            d = await self.get_candles(symbol, "1h", 25)
            change = (mid / d[-24].open - 1) * 100 if len(d) >= 24 else 0.0
        except MarketDataUnavailable:
            pass
        return Ticker(symbol.upper(), mid, q["bid"], q["ask"], 0.0, None, change, q["ts"])

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        q = await self._quote(symbol)
        big = 1e12
        return OrderBook(bids=[(q["bid"], big)], asks=[(q["ask"], big)], timestamp=q["ts"], depth_available=False)

    async def ping(self) -> bool:
        try:
            await self._quote((self.s.watchlist or ["XAUUSD"])[0])
            return True
        except MarketDataUnavailable:
            return False
