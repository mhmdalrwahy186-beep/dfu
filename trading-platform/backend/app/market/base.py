"""Provider adapter interface. Each market (crypto, forex, stocks, metals...) plugs in here."""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.market.types import Candle, DataMode, OrderBook, SymbolRules, Ticker


class MarketDataProvider(ABC):
    name: str = "base"
    asset_class: str = "crypto"
    data_mode: DataMode = DataMode.LIVE

    @abstractmethod
    async def get_candles(self, symbol: str, timeframe: str, limit: int = 300) -> list[Candle]: ...

    @abstractmethod
    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook: ...

    @abstractmethod
    async def get_ticker(self, symbol: str) -> Ticker: ...

    @abstractmethod
    async def get_symbol_rules(self, symbol: str) -> SymbolRules: ...

    async def get_funding_rate(self, symbol: str) -> float | None:
        return None

    async def get_open_interest(self, symbol: str) -> float | None:
        return None

    async def get_top_symbols(self, quote: str = "USDT", limit: int = 20) -> list[Ticker]:
        return []

    async def ping(self) -> bool:
        return False

    async def close(self) -> None:  # pragma: no cover - default no-op
        return None

    def is_market_open(self) -> bool:
        """Crypto trades 24/7. Session-based markets override this."""
        return True
