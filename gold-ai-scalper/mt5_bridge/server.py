"""Read-only MetaTrader 5 bridge (run on Windows next to the MT5 terminal).

macOS / Linux machines cannot run the official MetaTrader5 Python package.
Run this small server on a Windows PC or VM in your LAN; the main backend uses
``MT5_BRIDGE_URL`` + ``MT5_BRIDGE_TOKEN`` to read quotes and candles.

Security:
* Bearer token required on every endpoint (``BRIDGE_TOKEN`` env, >= 32 chars).
* Bind to a LAN address or 127.0.0.1 only (``BRIDGE_HOST``); never expose it
  to the internet.
* READ-ONLY: only market data functions are called. There is no endpoint
  (and no code) for orders, positions or account changes.

Usage (PowerShell):
  pip install -r mt5_bridge/requirements.txt
  $env:BRIDGE_TOKEN = "<long random token>"
  $env:MT5_LOGIN="..."; $env:MT5_PASSWORD="..."; $env:MT5_SERVER="..."   # optional if terminal is logged in
  python mt5_bridge/server.py
"""
from __future__ import annotations

import hmac
import os
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import uvicorn  # noqa: E402
from fastapi import Depends, FastAPI, Header, HTTPException, Query  # noqa: E402

from app.data.providers.base import ProviderError  # noqa: E402
from app.data.providers.mt5 import TF_NAMES, MT5Client, load_mt5_module  # noqa: E402

TOKEN = os.environ.get("BRIDGE_TOKEN", "")
SYMBOL_RE = re.compile(r"^[A-Za-z0-9._#+\-]{2,20}$")
app = FastAPI(title="GOLD AI SCALPER — MT5 read-only bridge", docs_url=None, redoc_url=None, openapi_url=None)
client: MT5Client | None = None
last_error: str | None = None


def auth(authorization: str = Header("")) -> None:
    if len(TOKEN) < 32:
        raise HTTPException(500, "bridge misconfigured: BRIDGE_TOKEN must be at least 32 characters")
    supplied = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(supplied, TOKEN):
        raise HTTPException(401, "unauthorised")


def get_client() -> MT5Client:
    global client, last_error
    if client is None or not client.connected:
        try:
            mod = load_mt5_module()
            off = os.environ.get("MT5_SERVER_UTC_OFFSET_HOURS")
            client = MT5Client(mod, int(os.environ["MT5_LOGIN"]) if os.environ.get("MT5_LOGIN") else None,
                               os.environ.get("MT5_PASSWORD"), os.environ.get("MT5_SERVER", ""),
                               os.environ.get("MT5_TERMINAL_PATH", ""), os.environ.get("MT5_SYMBOL_OVERRIDE", ""),
                               float(off) if off else None)
            client.connect()
            last_error = None
        except ProviderError as e:
            last_error = str(e)
            raise HTTPException(503, last_error)
    return client


@app.get("/health", dependencies=[Depends(auth)])
def health():
    try:
        c = get_client()
        return {"connected": True, "symbol": c.symbol, "server_offset_hours": c.offset.total_seconds() / 3600}
    except HTTPException:
        return {"connected": False, "error": last_error}


@app.get("/tick", dependencies=[Depends(auth)])
def tick():
    c = get_client()
    try:
        d = c.tick()
    except ProviderError as e:
        raise HTTPException(503, str(e))
    return d | {"time": d["time"].isoformat(), "symbol": c.symbol}


def _frame_to_bars(df) -> list[dict]:
    return [{"time": ts.isoformat(), "open": r.open, "high": r.high, "low": r.low, "close": r.close,
             "tick_volume": r.tick_volume, "real_volume": r.real_volume,
             "spread": None if r.spread != r.spread else r.spread} for ts, r in df.iterrows()]


@app.get("/rates", dependencies=[Depends(auth)])
def rates(timeframe: str = Query("M1"), count: int = Query(500, ge=1, le=20000), start: str | None = None,
          end: str | None = None, symbol: str | None = None):
    if timeframe not in TF_NAMES:
        raise HTTPException(422, "unknown timeframe")
    c = get_client()
    try:
        if symbol and symbol != c.symbol:  # cross-market reference symbols (read-only)
            if not SYMBOL_RE.match(symbol):
                raise HTTPException(422, "invalid symbol")
            with c._lock:
                if not c.mt5.symbol_select(symbol, True):
                    raise HTTPException(404, "symbol not available at this broker")
                arr = c.mt5.copy_rates_from_pos(symbol, getattr(c.mt5, TF_NAMES[timeframe]), 0, count)
            if arr is None:
                raise HTTPException(503, "no data")
            return {"bars": _frame_to_bars(c._rates_frame(arr))}
        if start:
            df = c.rates_range(timeframe, datetime.fromisoformat(start), datetime.fromisoformat(end) if end else datetime.utcnow())
        else:
            df = c.rates(timeframe, count)
    except ProviderError as e:
        raise HTTPException(503, str(e))
    return {"bars": _frame_to_bars(df)}


@app.get("/ticks", dependencies=[Depends(auth)])
def ticks(start: str, end: str):
    c = get_client()
    try:
        df = c.ticks_range(datetime.fromisoformat(start), datetime.fromisoformat(end))
    except ProviderError as e:
        raise HTTPException(503, str(e))
    return {"ticks": [{"time": ts.isoformat(), "bid": r.bid, "ask": r.ask} for ts, r in df.head(200000).iterrows()]}


if __name__ == "__main__":
    host = os.environ.get("BRIDGE_HOST", "127.0.0.1")
    port = int(os.environ.get("BRIDGE_PORT", "8787"))
    if len(TOKEN) < 32:
        raise SystemExit("Set BRIDGE_TOKEN (>= 32 random characters) before starting the bridge.")
    uvicorn.run(app, host=host, port=port, log_level="info")
