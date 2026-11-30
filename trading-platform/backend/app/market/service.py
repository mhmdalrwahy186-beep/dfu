"""Market Data Engine: builds validated MarketContext snapshots, caches them, tracks
live prices from the WebSocket stream and reports honest connectivity status."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime

from app.market.base import MarketDataProvider
from app.market.quality import validate_candles, validate_order_book
from app.market.types import DataMode, MarketContext, MarketDataUnavailable

log = logging.getLogger(__name__)

ANALYSIS_TIMEFRAMES = ["15m", "1h", "4h", "1d"]


class MarketDataService:
    def __init__(self, provider: MarketDataProvider, stale_seconds: int = 120, cache_ttl: float = 20.0):
        self.provider = provider
        self.stale_seconds = stale_seconds
        self.cache_ttl = cache_ttl
        self._cache: dict[tuple, tuple[float, object]] = {}
        self.live_prices: dict[str, dict] = {}
        self.last_success_at: datetime | None = None
        self.last_error: str | None = None
        self.stream = None  # BinanceStream when running

    # -------------------------------------------------------------------- caching
    async def _cached(self, key: tuple, fn, ttl: float | None = None):
        ttl = self.cache_ttl if ttl is None else ttl
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
        value = await fn()
        self._cache[key] = (time.monotonic(), value)
        return value

    async def on_stream_price(self, symbol: str, mid: float, bid: float | None, ask: float | None, ts: datetime):
        self.live_prices[symbol] = {"price": mid, "bid": bid, "ask": ask, "ts": ts}

    def latest_price(self, symbol: str) -> tuple[float | None, datetime | None]:
        lp = self.live_prices.get(symbol)
        if lp:
            return lp["price"], lp["ts"]
        return None, None

    # ------------------------------------------------------------------ snapshots
    async def get_candles(self, symbol: str, timeframe: str, limit: int = 300):
        return await self._cached(("candles", symbol, timeframe, limit),
                                  lambda: self.provider.get_candles(symbol, timeframe, limit))

    async def build_context(self, symbol: str, timeframes: list[str] | None = None) -> MarketContext:
        timeframes = timeframes or ANALYSIS_TIMEFRAMES
        now = datetime.now(UTC)
        asset_class = self.provider.asset_class_for(symbol) if hasattr(self.provider, "asset_class_for") else self.provider.asset_class
        ctx = MarketContext(symbol=symbol, asset_class=asset_class,
                            data_mode=self.provider.data_mode, captured_at=now)
        try:
            results = await asyncio.gather(
                *[self.get_candles(symbol, tf, 300) for tf in timeframes],
                self._cached(("book", symbol), lambda: self.provider.get_order_book(symbol, 100), ttl=5),
                self._cached(("ticker", symbol), lambda: self.provider.get_ticker(symbol), ttl=5),
                self._cached(("rules", symbol), lambda: self.provider.get_symbol_rules(symbol), ttl=3600),
                return_exceptions=True,
            )
        except Exception as exc:  # noqa: BLE001
            results = [exc] * (len(timeframes) + 3)
        for tf, res in zip(timeframes, results[: len(timeframes)], strict=True):
            if isinstance(res, BaseException):
                ctx.errors.append(f"candles {tf}: {res}")
            else:
                ctx.candles[tf] = res
                ctx.quality[f"candles_{tf}"] = validate_candles(res, tf, now)
        book, ticker, rules = results[len(timeframes):]
        if isinstance(book, BaseException):
            ctx.errors.append(f"order book: {book}")
        else:
            ctx.order_book = book
        ctx.quality["order_book"] = validate_order_book(ctx.order_book, now)
        if isinstance(ticker, BaseException):
            ctx.errors.append(f"ticker: {ticker}")
        else:
            ctx.ticker = ticker
        if isinstance(rules, BaseException):
            ctx.errors.append(f"symbol rules: {rules}")
        else:
            ctx.rules = rules
        # live stream price overrides REST last price when fresher
        lp = self.live_prices.get(symbol)
        if lp and ctx.ticker and (now - lp["ts"]).total_seconds() < 10:
            ctx.ticker.last = lp["price"]
        # optional derivatives sentiment inputs
        try:
            ctx.funding_rate, ctx.open_interest = await asyncio.wait_for(asyncio.gather(
                self._cached(("funding", symbol), lambda: self.provider.get_funding_rate(symbol), ttl=300),
                self._cached(("oi", symbol), lambda: self.provider.get_open_interest(symbol), ttl=300),
            ), timeout=8)
        except Exception:  # noqa: BLE001 - optional data
            ctx.funding_rate, ctx.open_interest = None, None

        critical_missing = not ctx.candles or ctx.ticker is None or ctx.order_book is None
        if critical_missing:
            ctx.data_mode = DataMode.UNAVAILABLE
            self.last_error = "; ".join(ctx.errors) or "critical data missing"
        else:
            self.last_success_at = now
            self.last_error = None
        return ctx

    def critical_data_ok(self, ctx: MarketContext, timeframe: str = "1h") -> tuple[bool, list[str]]:
        problems = []
        if ctx.data_mode == DataMode.UNAVAILABLE:
            problems.append("critical market data unavailable")
        q = ctx.quality.get(f"candles_{timeframe}")
        if not q or not q.get("ok"):
            problems.append(f"{timeframe} candles failed validation: {q.get('issues') if q else 'missing'}")
        elif q.get("stale"):
            problems.append(f"{timeframe} candles are stale")
        ob = ctx.quality.get("order_book", {})
        if not ob.get("ok"):
            problems.append(f"order book invalid: {ob.get('issues')}")
        elif ob.get("stale"):
            problems.append("order book stale")
        if ctx.age_seconds() > self.stale_seconds:
            problems.append(f"snapshot older than {self.stale_seconds}s")
        return (not problems), problems

    async def status(self) -> dict:
        stream = self.stream
        return {
            "provider": self.provider.name,
            "data_mode": self.provider.data_mode.value if self.last_error is None or self.last_success_at else DataMode.UNAVAILABLE.value,
            "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
            "last_error": self.last_error,
            "stream": {
                "connected": bool(stream and stream.connected),
                "last_message_at": stream.last_message_at.isoformat() if stream and stream.last_message_at else None,
                "reconnects": stream.reconnects if stream else 0,
                "last_error": stream.last_error if stream else None,
            } if stream else None,
            "live_prices": {k: {"price": v["price"], "ts": v["ts"].isoformat()} for k, v in self.live_prices.items()},
        }


def build_provider(settings, mt5_store=None) -> MarketDataProvider:
    if settings.market_data_provider == "mt5":
        from app.mt5.provider import MT5BridgeProvider
        from app.mt5.store import BridgeStore

        return MT5BridgeProvider(mt5_store or BridgeStore())
    if settings.market_data_provider == "twelvedata":
        from app.market.fxdata import TwelveDataProvider

        return TwelveDataProvider(settings)
    if settings.market_data_provider == "oanda":
        from app.market.fxdata import OandaProvider

        return OandaProvider(settings)
    if settings.market_data_provider == "simulated":
        from app.market.simulated import SimulatedProvider

        log.warning("MARKET DATA PROVIDER = SIMULATED. All prices are synthetic and labelled SIMULATED.")
        return SimulatedProvider()
    from app.market.binance import BinanceProvider

    return BinanceProvider(settings.binance_rest_url, settings.binance_futures_url)


__all__ = ["MarketDataService", "build_provider", "MarketDataUnavailable", "ANALYSIS_TIMEFRAMES"]
