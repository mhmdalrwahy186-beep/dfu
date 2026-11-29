"""WebSocket event stream (cookie-authenticated)."""
from __future__ import annotations

import asyncio

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.db import SessionLocal
from app.models import User
from app.security.auth import SESSION_COOKIE, decode_session_token
from app.services.events import bus

router = APIRouter()


@router.websocket("/ws")
async def ws_events(ws: WebSocket):
    token = ws.cookies.get(SESSION_COOKIE)
    try:
        payload = decode_session_token(token or "")
    except jwt.PyJWTError:
        await ws.close(code=4401)
        return
    with SessionLocal() as s:
        u = s.get(User, payload.get("sub"))
        if not u or not u.is_active or u.session_version != payload.get("sv"):
            await ws.close(code=4401)
            return
    await ws.accept()
    q = bus.subscribe()
    try:
        await ws.send_text(bus.dumps({"topic": "hello", "data": {"recent": bus.recent[-30:]}}))
        while True:
            try:
                evt = await asyncio.wait_for(q.get(), timeout=25)
                await ws.send_text(bus.dumps(evt))
            except TimeoutError:
                await ws.send_text('{"topic":"ping"}')
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(q)
