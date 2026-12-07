"""Health, identity, live WebSocket, market data and analysis endpoints."""
from __future__ import annotations

import asyncio
import io
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect

from app.api.deps import get_container
from app.core.security import Principal, current_principal, require_admin
from app.core.timeutils import iso, utcnow
from app.domain import TIMEFRAMES
from app.market_hours import session_windows_for_day

router = APIRouter()


@router.get("/api/health")
async def public_health(c=Depends(get_container)):
    """Minimal unauthenticated liveness probe (no internal details)."""
    return {"status": "ok", "time": iso(utcnow())}


@router.get("/api/auth/me")
async def me(p: Principal = Depends(current_principal)):
    return {"subject": p.subject, "email": p.email, "role": p.role, "method": p.method}


@router.websocket("/ws")
async def ws(websocket: WebSocket):
    c = websocket.app.state.container
    await websocket.accept()
    try:
        first = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        token = first.get("token") if isinstance(first, dict) else None
        p = c.auth.authenticate_token(token) if isinstance(token, str) else None
        if p is None:
            await websocket.send_json({"type": "error", "data": "unauthorised"})
            await websocket.close(code=4401)
            return
        await websocket.send_json({"type": "hello", "data": {"role": p.role}})
        c.hub.clients.add(websocket)
        while True:
            await websocket.receive_text()  # keepalive pings from the client
    except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
        pass
    finally:
        c.hub.clients.discard(websocket)


# ------------------------------------------------------------------ market
@router.get("/api/market/status")
async def market_status(c=Depends(get_container), p=Depends(current_principal)):
    now = utcnow()
    st = c.data.status()
    st["market"] = c.hours.status(now)
    st["server_time"] = iso(now)
    st["data_label"] = {
        "live": "LIVE — broker quotes", "delayed": "DELAYED / REFERENCE — not usable for signals",
        "historical": "HISTORICAL", "simulated": "SIMULATED (tests only)", "unavailable": "NO DATA",
    }[c.data.quality.data_class.value]
    return st


@router.get("/api/market/candles")
async def candles(tf: str = Query("M5"), limit: int = Query(300, ge=10, le=2000), c=Depends(get_container),
                  p=Depends(current_principal)):
    if tf not in TIMEFRAMES:
        raise HTTPException(422, "unknown timeframe")
    provider, df = c.data.chart_candles(tf, limit)
    if df is None or df.empty:
        from app.data.resample import resample

        provider, m1 = c.data.chart_candles("M1", min(limit * TIMEFRAMES[tf], 20000))
        df = resample(m1, tf) if m1 is not None and not m1.empty else df
    live = c.data.active is not None and provider == c.data.active.name and c.data.quality.data_class.value == "live"
    bars = [] if df is None or df.empty else [
        {"time": int(ts.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close,
         "volume": r.tick_volume} for ts, r in df.iterrows()]
    return {"timeframe": tf, "provider": provider, "data_class": "live" if live else ("historical" if provider else "unavailable"),
            "volume_kind": "tick volume (broker), not exchange volume", "bars": bars}


@router.get("/api/market/sessions")
async def sessions(day: str | None = None, c=Depends(get_container), p=Depends(current_principal)):
    d = date.fromisoformat(day) if day else utcnow().date()
    return {"date": d.isoformat(), "windows_utc": session_windows_for_day(d), "market": c.hours.status(utcnow()),
            "enabled": c.settings_store.get().sessions.model_dump(), "display_timezone": "Asia/Muscat"}


@router.get("/api/market/providers")
async def providers(c=Depends(get_container), p=Depends(current_principal)):
    return {"active": c.data.active.name if c.data.active else None,
            "providers": [x.describe() for x in c.data.providers], "datasets": c.store.datasets()}


@router.post("/api/market/providers/reconnect")
async def reconnect(request: Request, c=Depends(get_container), p=Depends(require_admin)):
    await c.data.start()
    c.events.audit(p.label, "providers_reconnect", ip=request.client.host if request.client else None)
    return {"active": c.data.active.name if c.data.active else None}


@router.post("/api/market/import")
async def import_csv(file: UploadFile = File(...), timeframe: str = Form("M1"), name: str = Form("history"),
                     server_utc_offset_hours: float = Form(0.0), point: float = Form(0.01),
                     c=Depends(get_container), p=Depends(require_admin)):
    from app.data.importers import read_candles_csv
    from app.data.validation import validate_candles

    if timeframe not in TIMEFRAMES:
        raise HTTPException(422, "unknown timeframe")
    if not name.replace("-", "").replace("_", "").isalnum() or len(name) > 40:
        raise HTTPException(422, "name must be alphanumeric (- and _ allowed)")
    raw = await file.read(200 * 1024 * 1024 + 1)
    if len(raw) > 200 * 1024 * 1024:
        raise HTTPException(413, "file larger than 200 MB")
    try:
        df = read_candles_csv(io.StringIO(raw.decode("utf-8-sig")), server_utc_offset_hours, point)
    except (ValueError, KeyError, UnicodeDecodeError) as e:
        raise HTTPException(422, f"could not parse CSV: {e}")
    clean, rep = validate_candles(df, timeframe, c.hours)
    provider = f"import:{name}"
    n = c.store.upsert_candles(provider, c.data.symbol, timeframe, clean)
    c.events.audit(p.label, "data_import", provider, details={"rows": n, "timeframe": timeframe})
    return {"provider": provider, "rows": n, "validation": rep.to_dict()}


# ---------------------------------------------------------------- analysis
@router.get("/api/analysis/latest")
async def analysis_latest(c=Depends(get_container), p=Depends(current_principal)):
    return {"analysis": c.latest_analysis, "decision": c.latest_decision,
            "quality": c.data.quality.to_dict(), "note": "Setup scores are quality ratings, not win probabilities."}


@router.post("/api/analysis/run")
async def analysis_run(c=Depends(get_container), p=Depends(require_admin)):
    d = await c.run_analysis()
    return {"decision": d, "analysis": c.latest_analysis}


@router.get("/api/analysis/candidates")
async def candidates(limit: int = Query(50, le=200), c=Depends(get_container), p=Depends(current_principal)):
    from app.core.db import loads

    rows = c.db.query("SELECT * FROM candidates ORDER BY id DESC LIMIT ?", (limit,))
    return [{"time": r["time"], "decision": r["decision"], "score": r["score"], "strategy": r["strategy"],
             "reasons": loads(r["reasons"], []), "detail": loads(r["data"], {})} for r in rows]


@router.get("/api/crossmarket")
async def crossmarket(c=Depends(get_container), p=Depends(current_principal)):
    from app.domain import Direction

    return c.cross.status() | {"view_buy": c.cross.view(Direction.BUY).__dict__,
                               "view_sell": c.cross.view(Direction.SELL).__dict__,
                               "note": "Cross-market assets are used only to inform gold analysis; no signals are produced for them."}
