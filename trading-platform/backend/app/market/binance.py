"""Binance spot public market data adapter (REST + WebSocket).

Market data endpoints are public and need no API key. Order placement is NOT
implemented here; trading goes through the execution layer, and live trading is
disabled by default. Binance availability varies by country — verify that your
jurisdiction permits use before enabling it.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import httpx

from app.market.base import MarketDataProvider
from app.market.types import Candle, DataMode, MarketDataUnavailable, OrderBook, SymbolRules, Ticker

log = logging.getLogger(__name__)


def _ts(ms: int | float) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC)


class BinanceProvider(MarketDataProvider):
    name = "binance"
    asset_class = "crypto"
    data_mode = DataMode.LIVE

    def __init__(self, rest_url: str, futures_url: str, client: httpx.AsyncClient | None = None,
                 max_retries: int = 3, usage_hook: Callable[[str, bool], None] | None = None):
        self.rest_url = rest_url.rstrip("/")
        self.futures_url = futures_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0), headers={"User-Agent": "aegis-trading/1.0"})
        self.max_retries = max_retries
        self._rules_cache: dict[str, SymbolRules] = {}
        self._rules_fetched_at = 0.0
        self._banned_until = 0.0
        self.time_offset_ms = 0.0
        self.last_error: str | None = None
        self._usage_hook = usage_hook

    async def _get(self, url: str, params: dict | None = None):
        if time.monotonic() < self._banned_until:
            raise MarketDataUnavailable("Binance rate-limit back-off in effect")
        delay = 0.5
        for attempt in range(self.max_retries):
            try:
                r = await self._client.get(url, params=params)
                if r.status_code in (418, 429):
                    retry_after = float(r.headers.get("Retry-After", "30"))
                    self._banned_until = time.monotonic() + retry_after
                    raise MarketDataUnavailable(f"Binance rate limited (HTTP {r.status_code}), retry after {retry_after}s")
                if r.status_code >= 500:
                    raise httpx.HTTPStatusError("server error", request=r.request, response=r)
                r.raise_for_status()
                if self._usage_hook:
                    self._usage_hook(url.rsplit("/", 1)[-1], True)
                self.last_error = None
                return r.json()
            except MarketDataUnavailable as exc:
                self.last_error = str(exc)
                raise
            except (httpx.HTTPError, ValueError) as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                if attempt == self.max_retries - 1:
                    if self._usage_hook:
                        self._usage_hook(url.rsplit("/", 1)[-1], False)
                    raise MarketDataUnavailable(f"Binance request failed: {self.last_error}") from exc
                await asyncio.sleep(delay)
                delay *= 2
        raise MarketDataUnavailable("unreachable")  # pragma: no cover

    async def ping(self) -> bool:
        try:
            data = await self._get(f"{self.rest_url}/api/v3/time")
            self.time_offset_ms = data["serverTime"] - time.time() * 1000
            return True
        except MarketDataUnavailable:
            return False

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 300) -> list[Candle]:
        raw = await self._get(f"{self.rest_url}/api/v3/klines",
                              {"symbol": symbol, "interval": timeframe, "limit": min(limit, 1000)})
        now_ms = time.time() * 1000 + self.time_offset_ms
        out = []
        seen = set()
        for k in raw:
            ot = int(k[0])
            if ot in seen:  # duplicate prevention
                continue
            seen.add(ot)
            out.append(Candle(open_time=_ts(ot), open=float(k[1]), high=float(k[2]), low=float(k[3]),
                              close=float(k[4]), volume=float(k[5]), closed=int(k[6]) < now_ms))
        return out

    async def get_historical_candles(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> list[Candle]:
        out: list[Candle] = []
        cursor = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        while cursor < end_ms:
            raw = await self._get(f"{self.rest_url}/api/v3/klines", {
                "symbol": symbol, "interval": timeframe, "startTime": cursor, "endTime": end_ms, "limit": 1000})
            if not raw:
                break
            for k in raw:
                out.append(Candle(_ts(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]), True))
            cursor = int(raw[-1][0]) + 1
            if len(raw) < 1000:
                break
        dedup = {c.open_time: c for c in out}
        return [dedup[k] for k in sorted(dedup)]

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        raw = await self._get(f"{self.rest_url}/api/v3/depth", {"symbol": symbol, "limit": depth})
        return OrderBook(bids=[(float(p), float(q)) for p, q in raw["bids"]],
                         asks=[(float(p), float(q)) for p, q in raw["asks"]],
                         timestamp=datetime.now(UTC))

    async def get_ticker(self, symbol: str) -> Ticker:
        raw = await self._get(f"{self.rest_url}/api/v3/ticker/24hr", {"symbol": symbol})
        return self._parse_ticker(raw)

    @staticmethod
    def _parse_ticker(raw: dict) -> Ticker:
        return Ticker(symbol=raw["symbol"], last=float(raw["lastPrice"]),
                      bid=float(raw["bidPrice"]) if raw.get("bidPrice") else None,
                      ask=float(raw["askPrice"]) if raw.get("askPrice") else None,
                      volume_24h=float(raw["volume"]), quote_volume_24h=float(raw["quoteVolume"]),
                      change_pct_24h=float(raw["priceChangePercent"]),
                      timestamp=_ts(raw.get("closeTime", time.time() * 1000)))

    async def get_top_symbols(self, quote: str = "USDT", limit: int = 20) -> list[Ticker]:
        raw = await self._get(f"{self.rest_url}/api/v3/ticker/24hr")
        tickers = [self._parse_ticker(t) for t in raw if t["symbol"].endswith(quote)
                   and not any(x in t["symbol"] for x in ("UPUSDT", "DOWNUSDT", "BULL", "BEAR"))]
        tickers.sort(key=lambda t: t.quote_volume_24h, reverse=True)
        return tickers[:limit]

    async def get_symbol_rules(self, symbol: str) -> SymbolRules:
        if symbol in self._rules_cache and time.monotonic() - self._rules_fetched_at < 3600:
            return self._rules_cache[symbol]
        raw = await self._get(f"{self.rest_url}/api/v3/exchangeInfo", {"symbol": symbol})
        info = raw["symbols"][0]
        filters = {f["filterType"]: f for f in info["filters"]}
        lot = filters.get("LOT_SIZE", {})
        price_f = filters.get("PRICE_FILTER", {})
        notional = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL") or {}
        rules = SymbolRules(symbol=symbol, base_asset=info["baseAsset"], quote_asset=info["quoteAsset"],
                            min_qty=float(lot.get("minQty", 0)), step_size=float(lot.get("stepSize", 0)),
                            min_notional=float(notional.get("minNotional", 0)),
                            tick_size=float(price_f.get("tickSize", 0)), status=info.get("status", "UNKNOWN"))
        self._rules_cache[symbol] = rules
        self._rules_fetched_at = time.monotonic()
        return rules

    async def get_funding_rate(self, symbol: str) -> float | None:
        try:
            raw = await self._get(f"{self.futures_url}/fapi/v1/premiumIndex", {"symbol": symbol})
            return float(raw["lastFundingRate"])
        except (MarketDataUnavailable, KeyError):
            return None

    async def get_open_interest(self, symbol: str) -> float | None:
        try:
            raw = await self._get(f"{self.futures_url}/fapi/v1/openInterest", {"symbol": symbol})
            return float(raw["openInterest"])
        except (MarketDataUnavailable, KeyError):
            return None

    async def close(self) -> None:
        await self._client.aclose()


class BinanceStream:
    """WebSocket price stream with automatic reconnection and duplicate-event suppression."""

    def __init__(self, ws_url: str, symbols: list[str],
                 on_price: Callable[[str, float, float | None, float | None, datetime], Awaitable[None]]):
        self.ws_url = ws_url.rstrip("/")
        self.symbols = [s.lower() for s in symbols]
        self.on_price = on_price
        self.connected = False
        self.last_message_at: datetime | None = None
        self.last_error: str | None = None
        self.reconnects = 0
        self._last_update_id: dict[str, int] = {}
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        if not self._task:
            self._task = asyncio.create_task(self._run(), name="binance-stream")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task

    async def _run(self) -> None:
        import websockets

        streams = "/".join(f"{s}@bookTicker" for s in self.symbols)
        url = f"{self.ws_url}/stream?streams={streams}"
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
                    self.connected = True
                    backoff = 1.0
                    async for msg in ws:
                        await self._handle(msg)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect on any failure
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("binance stream error: %s", self.last_error)
            self.connected = False
            self.reconnects += 1
            await asyncio.sleep(min(backoff, 60))
            backoff *= 2

    async def _handle(self, msg: str | bytes) -> None:
        try:
            data = json.loads(msg).get("data", {})
            sym = data["s"]
            uid = int(data.get("u", 0))
        except (ValueError, KeyError, TypeError):
            return
        if uid and self._last_update_id.get(sym, -1) >= uid:
            return  # duplicate / out-of-order event
        self._last_update_id[sym] = uid
        bid, ask = float(data["b"]), float(data["a"])
        now = datetime.now(UTC)
        self.last_message_at = now
        await self.on_price(sym, (bid + ask) / 2, bid, ask, now)
