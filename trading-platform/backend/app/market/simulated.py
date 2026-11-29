"""Explicit opt-in SIMULATED market data (geometric Brownian motion with regimes).

This provider exists for offline development and demonstrations only. It is
selected solely by MARKET_DATA_PROVIDER=simulated, every snapshot it produces is
labelled DataMode.SIMULATED, and it is NEVER used as a fallback for a failing real
provider. Positions opened on simulated data are labelled SIMULATED in the UI.
"""
from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime, timedelta

import numpy as np

from app.market.base import MarketDataProvider
from app.market.types import TF_SECONDS, Candle, DataMode, OrderBook, SymbolRules, Ticker

_BASE_PRICES = {"BTCUSDT": 60000.0, "ETHUSDT": 3000.0, "SOLUSDT": 150.0, "BNBUSDT": 550.0, "XRPUSDT": 0.6}


class SimulatedProvider(MarketDataProvider):
    name = "simulated"
    asset_class = "crypto"
    data_mode = DataMode.SIMULATED

    def __init__(self, seed: int = 7):
        self.seed = seed

    def _rng(self, symbol: str, tf: str, anchor: int) -> np.random.Generator:
        h = int(hashlib.sha256(f"{symbol}:{tf}:{anchor}:{self.seed}".encode()).hexdigest()[:12], 16)
        return np.random.default_rng(h)

    def _series(self, symbol: str, timeframe: str, limit: int, now: datetime | None = None) -> list[Candle]:
        """Every timeframe is rescaled so its latest close equals one shared reference price."""
        raw = self._raw_series(symbol, timeframe, limit, now)
        if timeframe == "1h":
            return raw
        ref = self._raw_series(symbol, "1h", 300, now)[-1].close
        k = ref / raw[-1].close
        return [Candle(c.open_time, c.open * k, c.high * k, c.low * k, c.close * k, c.volume, c.closed) for c in raw]

    _N = 5000

    def _raw_series(self, symbol: str, timeframe: str, limit: int, now: datetime | None = None) -> list[Candle]:
        now = now or datetime.now(UTC)
        step = TF_SECONDS[timeframe]
        last_open = int(now.timestamp() // step * step)
        anchor = last_open // 86400  # deterministic per (symbol, timeframe, day)
        n = max(self._N, limit)
        key = (symbol, timeframe, anchor, n)
        cache = self.__dict__.setdefault("_cache", {})
        if key not in cache:
            rng = self._rng(symbol, timeframe, anchor)
            base = _BASE_PRICES.get(symbol, 100.0)
            vol = 0.6 * math.sqrt(step / (365 * 86400))
            drift = np.repeat(rng.normal(0, vol * 0.15, size=n // 40 + 1), 40)[:n]
            rets = rng.normal(0, vol, size=n) + drift
            closes = base * np.exp(np.cumsum(rets))
            opens = np.concatenate([[closes[0] * (1 - rets[0])], closes[:-1]])
            highs = np.maximum(opens, closes) * (1 + np.abs(rng.normal(0, vol * 0.6, size=n)))
            lows = np.minimum(opens, closes) * (1 - np.abs(rng.normal(0, vol * 0.6, size=n)))
            vols = np.abs(rng.normal(1000, 300, size=n)) * (1 + np.abs(rets) / vol / 2) * (base ** -0.3) * 100
            cache.clear() if len(cache) > 200 else None
            cache[key] = (opens, highs, lows, closes, vols)
        o, h, lo, c, v = cache[key]
        out = []
        for j in range(n - limit, n):
            ot = datetime.fromtimestamp(last_open - (n - 1 - j) * step, UTC)
            out.append(Candle(ot, float(o[j]), float(h[j]), float(lo[j]), float(c[j]), float(v[j]), closed=j < n - 1))
        return out

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 300) -> list[Candle]:
        return self._series(symbol, timeframe, limit)

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        last = self._series(symbol, "1m", 2)[-1].close
        tick = last * 0.0001
        bids = [(last - tick * (i + 1), 0.5 * (i + 1) * 60000 / max(last, 1)) for i in range(depth)]
        asks = [(last + tick * (i + 1), 0.5 * (i + 1) * 60000 / max(last, 1)) for i in range(depth)]
        return OrderBook(bids=bids, asks=asks, timestamp=datetime.now(UTC))

    async def get_ticker(self, symbol: str) -> Ticker:
        s = self._series(symbol, "1h", 25)
        last = s[-1].close
        vol = sum(c.volume for c in s[-24:])
        return Ticker(symbol, last, last * 0.9999, last * 1.0001, vol, vol * last,
                      (last / s[0].close - 1) * 100, datetime.now(UTC))

    async def get_symbol_rules(self, symbol: str) -> SymbolRules:
        base = symbol.replace("USDT", "")
        price = _BASE_PRICES.get(symbol, 100.0)
        step = 10 ** -max(0, min(8, int(5 - math.log10(price))))
        return SymbolRules(symbol, base, "USDT", min_qty=step, step_size=step, min_notional=5.0, tick_size=price * 1e-6)

    async def get_top_symbols(self, quote: str = "USDT", limit: int = 20) -> list[Ticker]:
        return [await self.get_ticker(s) for s in list(_BASE_PRICES)[:limit]]

    async def ping(self) -> bool:
        return True

    @staticmethod
    def label_now() -> datetime:
        return datetime.now(UTC) - timedelta(seconds=0)


async def _sim_funding(self, symbol: str) -> float | None:
    """Simulated funding rate derived from simulated momentum (labelled SIMULATED via data_mode)."""
    s = self._series(symbol, "1h", 25)
    mom = s[-1].close / s[0].close - 1
    return round(max(-0.0007, min(0.0007, mom * 0.01)), 6)


SimulatedProvider.get_funding_rate = _sim_funding  # type: ignore[method-assign]


async def _sim_hist(self, symbol: str, timeframe: str, start, end):
    from app.market.types import TF_SECONDS as _T

    n = int((end - start).total_seconds() // _T[timeframe])
    return self._series(symbol, timeframe, max(50, min(n, 20000)), now=end)


SimulatedProvider.get_historical_candles = _sim_hist  # type: ignore[attr-defined]
