"""MetaTrader 5 market data provider, fed by the Windows-side bridge (see mt5-bridge/)."""
from __future__ import annotations

from datetime import UTC, datetime

from app.market.base import MarketDataProvider
from app.market.types import Candle, DataMode, MarketDataUnavailable, OrderBook, SymbolRules, Ticker
from app.mt5.store import BridgeStore

FX = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK", "SGD", "HKD", "ZAR", "MXN", "TRY"}


class MT5BridgeProvider(MarketDataProvider):
    name = "mt5"
    asset_class = "metals"
    data_mode = DataMode.LIVE

    def __init__(self, store: BridgeStore, max_tick_age_s: int = 180):
        self.store = store
        self.max_tick_age_s = max_tick_age_s

    @staticmethod
    def asset_class_for(symbol: str) -> str:
        s = symbol.upper()
        if s[:3] in ("XAU", "XAG", "XPT", "XPD"):
            return "metals"
        if len(s) == 6 and s[:3] in FX and s[3:] in FX:
            return "forex"
        return "indices"

    def _require(self, symbol: str | None = None) -> None:
        if not self.store.online():
            raise MarketDataUnavailable("MT5 bridge offline (no snapshot within the last "
                                        f"{self.store.stale_seconds}s) - start aegis_mt5_bridge.py on the MT5 machine")
        if symbol and symbol not in self.store.symbols:
            raise MarketDataUnavailable(f"MT5 bridge is not streaming {symbol} (add it to SYMBOLS in the bridge config)")

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 300) -> list[Candle]:
        self._require(symbol)
        cs = self.store.candles.get((symbol, timeframe))
        if not cs:
            raise MarketDataUnavailable(f"MT5 bridge has not sent {timeframe} candles for {symbol}")
        return cs[-limit:]

    async def get_historical_candles(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> list[Candle]:
        cs = BridgeStore.load_history(symbol, timeframe, start, end)
        if not cs:
            raise MarketDataUnavailable(f"no MT5 history stored for {symbol} {timeframe}; the bridge uploads it on start-up")
        return cs

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        self._require(symbol)
        t = self.store.ticks.get(symbol)
        if not t or not t.get("bid") or not t.get("ask"):
            raise MarketDataUnavailable(f"no MT5 quote for {symbol}")
        info = self.store.symbols[symbol]
        units = float(info.get("volume_max", 0)) * float(info.get("trade_contract_size", 1))
        ts = datetime.fromtimestamp(float(t["time"]), UTC)
        return OrderBook(bids=[(float(t["bid"]), units)], asks=[(float(t["ask"]), units)], timestamp=ts, depth_available=False)

    async def get_ticker(self, symbol: str) -> Ticker:
        self._require(symbol)
        t = self.store.ticks.get(symbol)
        if not t:
            raise MarketDataUnavailable(f"no MT5 quote for {symbol}")
        bid, ask = float(t["bid"]), float(t["ask"])
        last = float(t.get("last") or 0) or (bid + ask) / 2
        h1 = self.store.candles.get((symbol, "1h"), [])
        day = h1[-24:]
        change = (last / day[0].open - 1) * 100 if day else 0.0
        return Ticker(symbol, last, bid, ask, sum(c.volume for c in day), None, change,
                      datetime.fromtimestamp(float(t["time"]), UTC))

    async def get_symbol_rules(self, symbol: str) -> SymbolRules:
        self._require(symbol)
        i = self.store.symbols[symbol]
        cs = float(i.get("trade_contract_size", 1))
        return SymbolRules(symbol=symbol, base_asset=symbol[:3], quote_asset=i.get("currency_profit", symbol[3:]),
                           min_qty=float(i["volume_min"]) * cs, step_size=float(i["volume_step"]) * cs, min_notional=0.0,
                           tick_size=float(i.get("trade_tick_size") or i.get("point", 0.01)),
                           status="TRADING" if int(i.get("trade_mode", 4)) == 4 else "RESTRICTED", contract_size=cs,
                           max_qty=float(i["volume_max"]) * cs,
                           min_stop_distance=float(i.get("trade_stops_level", 0)) * float(i.get("point", 0)))

    async def ping(self) -> bool:
        return self.store.online()

    def is_market_open(self) -> bool:
        """Open when the bridge is online and at least one streamed symbol ticked recently."""
        if not self.store.online():
            return True  # let the scan run so the data problem is reported as UNAVAILABLE, not 'closed'
        ages = [a for a in (self.store.tick_age(s) for s in self.store.symbols) if a is not None]
        return bool(ages) and min(ages) <= self.max_tick_age_s
