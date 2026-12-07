"""Client for the Windows MT5 bridge (``mt5_bridge/server.py``).

For macOS / Linux: run MT5 + the bridge on a Windows PC (or a Windows VM) on
your LAN; this provider reads ticks/candles from it over HTTP with a shared
secret. The bridge is read-only by construction.
"""
from __future__ import annotations

from datetime import datetime

import httpx
import pandas as pd

from app.core.timeutils import ensure_utc, parse_iso, utcnow
from app.data.providers.base import Capabilities, MarketDataProvider, ProviderError
from app.data.storage import COLUMNS, empty_frame
from app.domain import DataClass, Tick


class MT5BridgeProvider(MarketDataProvider):
    name = "mt5_bridge"
    capabilities = Capabilities(bid_ask=True, candles=True, ticks=True, live_capable=True,
                                notes="MT5 running on a Windows machine, served over LAN by the read-only bridge.")
    data_class = DataClass.LIVE

    def __init__(self, base_url: str, token: str | None, timeout: float = 5.0, client: httpx.AsyncClient | None = None):
        super().__init__()
        self.base_url = base_url.rstrip("/")
        self.token = token or ""
        self._client = client or httpx.AsyncClient(timeout=timeout)

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.token)

    async def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            r = await self._client.get(f"{self.base_url}{path}", params=params,
                                       headers={"Authorization": f"Bearer {self.token}"})
        except httpx.HTTPError as e:
            raise ProviderError(f"bridge unreachable: {e.__class__.__name__}") from e
        if r.status_code == 401:
            raise ProviderError("bridge rejected token")
        if r.status_code >= 400:
            raise ProviderError(f"bridge error {r.status_code}: {r.text[:200]}")
        return r.json()

    async def connect(self) -> bool:
        try:
            info = await self._get("/health")
            self.health.connected = bool(info.get("connected"))
            self.health.symbol = info.get("symbol")
            if not self.health.connected:
                self.mark_error(info.get("error") or "bridge reports MT5 disconnected")
            return self.health.connected
        except ProviderError as e:
            self.health.connected = False
            self.mark_error(e)
            return False

    async def get_tick(self) -> Tick | None:
        d = await self._get("/tick")
        t = parse_iso(d.get("time"))
        if t is None:
            raise ProviderError("bridge tick without timestamp")
        tick = Tick(symbol="XAUUSD", time=t, bid=float(d["bid"]), ask=float(d["ask"]), provider=self.name,
                    data_class=DataClass.LIVE, received_at=utcnow(), last=d.get("last"), volume=d.get("volume"))
        self.health.last_tick_at = t
        return tick

    async def get_candles(self, timeframe: str, count: int = 500, start: datetime | None = None,
                          end: datetime | None = None) -> pd.DataFrame:
        params: dict = {"timeframe": timeframe, "count": count}
        if start:
            params["start"] = ensure_utc(start).isoformat()
            params["end"] = ensure_utc(end or utcnow()).isoformat()
        d = await self._get("/rates", params)
        rows = d.get("bars", [])
        if not rows:
            return empty_frame()
        df = pd.DataFrame(rows)
        df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("time"), utc=True), name="time")
        for c in COLUMNS:
            if c not in df:
                df[c] = float("nan") if c == "spread" else 0.0
        return df[COLUMNS].astype(float)

    async def get_ticks(self, start: datetime, end: datetime) -> pd.DataFrame:
        d = await self._get("/ticks", {"start": ensure_utc(start).isoformat(), "end": ensure_utc(end).isoformat()})
        df = pd.DataFrame(d.get("ticks", []))
        if df.empty:
            return pd.DataFrame(columns=["bid", "ask"])
        df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("time"), utc=True), name="time")
        return df[["bid", "ask"]].astype(float)
