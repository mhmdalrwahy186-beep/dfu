"""Deterministic test doubles (test-only)."""
from __future__ import annotations

from app.market.base import MarketDataProvider
from app.market.types import DataMode
from tests.conftest import make_context


class StubProvider(MarketDataProvider):
    """Serves a fixed, synthetic snapshot. Labelled LIVE only to exercise the live-data code path in tests."""

    name = "stub"
    asset_class = "crypto"
    data_mode = DataMode.LIVE

    def __init__(self, price=100.0, fail=False):
        self.ctx = make_context(price=price)
        self.fail = fail

    def _chk(self):
        if self.fail:
            from app.market.types import MarketDataUnavailable

            raise MarketDataUnavailable("stub provider offline")

    async def get_candles(self, symbol, timeframe, limit=300):
        self._chk()
        return self.ctx.candles["1h"][-limit:]

    async def get_order_book(self, symbol, depth=50):
        self._chk()
        return self.ctx.order_book

    async def get_ticker(self, symbol):
        self._chk()
        return self.ctx.ticker

    async def get_symbol_rules(self, symbol):
        self._chk()
        return self.ctx.rules

    async def ping(self):
        return not self.fail
