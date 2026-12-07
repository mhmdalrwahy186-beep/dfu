"""MetaTrader 5 provider (native, Windows only).

Uses only these read-only functions of the official ``MetaTrader5`` package:
``initialize``, ``shutdown``, ``last_error``, ``terminal_info``, ``symbols_get``,
``symbol_select``, ``symbol_info``, ``symbol_info_tick``, ``copy_rates_from_pos``,
``copy_rates_range``, ``copy_ticks_range``.

Timestamps returned by MT5 are in the broker's *trade server* time encoded as
if they were UTC epoch seconds. We estimate the server UTC offset from fresh
ticks (rounded to 30 minutes) or use ``MT5_SERVER_UTC_OFFSET_HOURS``.

The same logic is reused by the Windows bridge (``mt5_bridge/server.py``)
so macOS / Linux machines can consume MT5 data over the LAN.
"""
from __future__ import annotations

import asyncio
import platform
import threading
from datetime import datetime, timedelta

import pandas as pd

from app.core.timeutils import UTC, ensure_utc, utcnow
from app.data.providers.base import Capabilities, MarketDataProvider, ProviderError
from app.data.storage import COLUMNS, empty_frame
from app.data.symbols import detect_mt5_symbol
from app.domain import DataClass, Tick

TF_NAMES = {"M1": "TIMEFRAME_M1", "M3": "TIMEFRAME_M3", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15",
            "M30": "TIMEFRAME_M30", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4", "D1": "TIMEFRAME_D1"}


def load_mt5_module():
    if platform.system() != "Windows":
        raise ProviderError(
            "The MetaTrader5 Python package only runs on Windows. On macOS/Linux use the "
            "Windows MT5 bridge (MT5_BRIDGE_URL) or another provider."
        )
    try:
        import MetaTrader5 as mt5  # type: ignore
    except ImportError as e:  # pragma: no cover - windows only
        raise ProviderError("MetaTrader5 package not installed: pip install -r requirements-windows.txt") from e
    return mt5


class MT5Client:
    """Thread-safe synchronous wrapper around the MetaTrader5 module (read-only)."""

    def __init__(self, mt5_module, login: int | None, password: str | None, server: str, path: str,
                 symbol_override: str = "", server_offset_hours: float | None = None):
        self.mt5 = mt5_module
        self.login, self.password, self.server, self.path = login, password, server, path
        self.symbol_override = symbol_override
        self.symbol: str | None = None
        self.point: float = 0.01
        self.fixed_offset = server_offset_hours
        self.offset = timedelta(hours=server_offset_hours or 0)
        self._lock = threading.Lock()
        self.connected = False

    def connect(self) -> str:
        with self._lock:
            kwargs = {}
            if self.path:
                kwargs["path"] = self.path
            if self.login:
                kwargs.update(login=int(self.login), password=self.password or "", server=self.server)
            if not self.mt5.initialize(**kwargs):
                err = self.mt5.last_error()
                self.connected = False
                raise ProviderError(f"MT5 initialize failed: {err}")
            symbols = [s.name for s in (self.mt5.symbols_get() or [])]
            sym = detect_mt5_symbol(symbols, self.symbol_override)
            if not sym:
                raise ProviderError("No XAUUSD symbol found in MT5 terminal (set MT5_SYMBOL_OVERRIDE)")
            if not self.mt5.symbol_select(sym, True):
                raise ProviderError(f"symbol_select({sym}) failed: {self.mt5.last_error()}")
            info = self.mt5.symbol_info(sym)
            if info is not None:
                self.point = float(info.point) or 0.01
            self.symbol = sym
            self.connected = True
            return sym

    def shutdown(self) -> None:
        with self._lock:
            try:
                self.mt5.shutdown()
            finally:
                self.connected = False

    def _server_to_utc(self, epoch: float) -> datetime:
        return datetime.fromtimestamp(epoch, UTC) - self.offset

    def calibrate_offset(self, server_epoch: float) -> None:
        if self.fixed_offset is not None:
            return
        diff_h = (server_epoch - utcnow().timestamp()) / 3600.0
        rounded = round(diff_h * 2) / 2  # brokers use whole or half hours
        if abs(diff_h - rounded) < 0.1:  # only trust when the tick is fresh
            self.offset = timedelta(hours=rounded)

    def tick(self) -> dict | None:
        with self._lock:
            if not self.connected or not self.symbol:
                raise ProviderError("MT5 not connected")
            t = self.mt5.symbol_info_tick(self.symbol)
            if t is None:
                raise ProviderError(f"symbol_info_tick failed: {self.mt5.last_error()}")
            server_epoch = (t.time_msc / 1000.0) if getattr(t, "time_msc", 0) else float(t.time)
            self.calibrate_offset(server_epoch)
            return {"time": self._server_to_utc(server_epoch), "bid": float(t.bid), "ask": float(t.ask),
                    "last": float(getattr(t, "last", 0) or 0) or None, "volume": float(getattr(t, "volume", 0) or 0)}

    def rates(self, timeframe: str, count: int) -> pd.DataFrame:
        with self._lock:
            if not self.connected or not self.symbol:
                raise ProviderError("MT5 not connected")
            tf = getattr(self.mt5, TF_NAMES[timeframe])
            arr = self.mt5.copy_rates_from_pos(self.symbol, tf, 0, int(count))
            if arr is None:
                raise ProviderError(f"copy_rates_from_pos failed: {self.mt5.last_error()}")
            return self._rates_frame(arr)

    def rates_range(self, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
        with self._lock:
            tf = getattr(self.mt5, TF_NAMES[timeframe])
            # request in server time so the window lines up with stored bars
            s = (ensure_utc(start) + self.offset).replace(tzinfo=None)
            e = (ensure_utc(end) + self.offset).replace(tzinfo=None)
            arr = self.mt5.copy_rates_range(self.symbol, tf, s, e)
            if arr is None:
                raise ProviderError(f"copy_rates_range failed: {self.mt5.last_error()}")
            return self._rates_frame(arr)

    def ticks_range(self, start: datetime, end: datetime) -> pd.DataFrame:
        with self._lock:
            s = (ensure_utc(start) + self.offset).replace(tzinfo=None)
            e = (ensure_utc(end) + self.offset).replace(tzinfo=None)
            arr = self.mt5.copy_ticks_range(self.symbol, s, e, self.mt5.COPY_TICKS_INFO)
            if arr is None:
                raise ProviderError(f"copy_ticks_range failed: {self.mt5.last_error()}")
            df = pd.DataFrame(arr)
            if df.empty:
                return pd.DataFrame(columns=["bid", "ask"], index=pd.DatetimeIndex([], tz=UTC))
            idx = pd.to_datetime(df["time_msc"], unit="ms", utc=True) - self.offset
            return pd.DataFrame({"bid": df["bid"].astype(float).values, "ask": df["ask"].astype(float).values},
                                index=pd.DatetimeIndex(idx, name="time"))

    def _rates_frame(self, arr) -> pd.DataFrame:
        df = pd.DataFrame(arr)
        if df.empty:
            return empty_frame()
        idx = pd.to_datetime(df["time"], unit="s", utc=True) - self.offset
        out = pd.DataFrame(index=pd.DatetimeIndex(idx, name="time"))
        for k in ("open", "high", "low", "close", "tick_volume", "real_volume"):
            out[k] = df[k].astype(float).values if k in df else 0.0
        # MT5 'spread' is in points; convert to price units
        out["spread"] = (df["spread"].astype(float) * self.point).values if "spread" in df else float("nan")
        return out[COLUMNS]


class MT5Provider(MarketDataProvider):
    name = "mt5"
    capabilities = Capabilities(bid_ask=True, candles=True, ticks=True, live_capable=True,
                                notes="Native MetaTrader 5 terminal on Windows. Prices are your broker's quotes.")
    data_class = DataClass.LIVE

    def __init__(self, login: int | None, password: str | None, server: str, path: str,
                 symbol_override: str = "", server_offset_hours: float | None = None, mt5_module=None):
        super().__init__()
        self._args = (login, password, server, path, symbol_override, server_offset_hours)
        self._module = mt5_module
        self.client: MT5Client | None = None

    @property
    def configured(self) -> bool:
        return platform.system() == "Windows" or self._module is not None

    async def connect(self) -> bool:
        try:
            module = self._module or load_mt5_module()
            self.client = MT5Client(module, *self._args)
            sym = await asyncio.to_thread(self.client.connect)
            self.health.connected, self.health.symbol = True, sym
            return True
        except ProviderError as e:
            self.health.connected = False
            self.mark_error(e)
            return False

    async def disconnect(self) -> None:
        if self.client:
            await asyncio.to_thread(self.client.shutdown)
        self.health.connected = False

    async def get_tick(self) -> Tick | None:
        if not self.client or not self.client.connected:
            raise ProviderError("MT5 not connected")
        d = await asyncio.to_thread(self.client.tick)
        if not d:
            return None
        tick = Tick(symbol="XAUUSD", time=d["time"], bid=d["bid"], ask=d["ask"], provider=self.name,
                    data_class=DataClass.LIVE, received_at=utcnow(), last=d["last"], volume=d["volume"])
        self.health.last_tick_at = tick.time
        return tick

    async def get_candles(self, timeframe: str, count: int = 500, start: datetime | None = None,
                          end: datetime | None = None) -> pd.DataFrame:
        if not self.client or not self.client.connected:
            raise ProviderError("MT5 not connected")
        if start is not None:
            return await asyncio.to_thread(self.client.rates_range, timeframe, start, end or utcnow())
        return await asyncio.to_thread(self.client.rates, timeframe, count)

    async def get_ticks(self, start: datetime, end: datetime) -> pd.DataFrame:
        if not self.client or not self.client.connected:
            raise ProviderError("MT5 not connected")
        return await asyncio.to_thread(self.client.ticks_range, start, end)
